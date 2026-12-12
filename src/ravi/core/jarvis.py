"""JARVIS Brain — Fast local Ollama + RAG + Windows Desktop Actions."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ravi.actions.desktop import (
    control_volume,
    open_application,
    run_powershell,
    take_screenshot,
)
from ravi.memory.rag import MemoryRAGStore

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen2.5-coder:3b"
PACKAGE_REPO_ROOT = Path(__file__).resolve().parents[3]

JARVIS_SYSTEM_PROMPT = """You are RAVI (JARVIS-style Personal System Assistant) running locally on the user's Windows PC (RTX 4050).
Be concise, sharp, and helpful.

Use the provided tools when the user asks you to perform a desktop/system action or remember something:
- `open_app`: open Chrome (with optional `profile` like "Profile 1" or "Default"), VS Code, Terminal, Explorer, Notepad, Calculator, or any URL.
- `volume_control`: adjust Windows volume (`up`, `down`, `mute`).
- `screenshot`: take a screenshot of the user's screen.
- `run_powershell`: run a PowerShell command for system tasks.
- `remember_fact`: save a Q&A or personal preference to SQLite memory.

If retrieved RAG / Memory context is provided, use it accurately. For normal questions, reply directly without calling tools.
"""

JARVIS_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Open a Windows application (chrome, vscode, terminal, explorer, notepad, calc) or URL.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string"},
                    "profile": {"type": "string", "description": "Optional Chrome profile name"},
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "volume_control",
            "description": "Change Windows system volume: up, down, or mute.",
            "parameters": {
                "type": "object",
                "properties": {"action": {"type": "string", "enum": ["up", "down", "mute"]}},
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "screenshot",
            "description": "Capture a screenshot of the screen.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_powershell",
            "description": "Execute a PowerShell command on Windows.",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remember_fact",
            "description": "Save a question/fact and answer into persistent SQLite memory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "answer": {"type": "string"},
                },
                "required": ["question", "answer"],
            },
        },
    },
]

TOOL_FENCE_RE = re.compile(r"```(?:tool|json)?\s*(\{.*\})\s*```", re.DOTALL)


@dataclass(frozen=True)
class OllamaStatus:
    """Status of the local Ollama engine."""

    running: bool
    models: list[str]
    error: str = ""


class LocalOllamaClient:
    """Fast stdlib HTTP client for local Ollama."""

    def __init__(self, base_url: str = DEFAULT_OLLAMA_URL, timeout: int = 90) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _request(self, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json"} if data else {},
            method="POST" if data is not None else "GET",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def status(self) -> OllamaStatus:
        """Check whether Ollama is reachable and list installed models."""
        try:
            data = self._request("/api/tags")
            names = [m["name"] for m in data.get("models", []) if "name" in m]
            return OllamaStatus(running=True, models=names)
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            return OllamaStatus(running=False, models=[], error=str(exc))

    def chat_turn(
        self,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> tuple[str, list[tuple[str, dict[str, Any]]]]:
        """Send one chat turn to Ollama and return (text, tool_calls)."""
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "keep_alive": "15m",
            "options": {"temperature": 0.2, "num_ctx": 2048, "num_predict": 512},
        }
        if tools:
            payload["tools"] = tools
        data = self._request("/api/chat", payload=payload)
        msg = data.get("message", {})
        content = str(msg.get("content", "")).strip()
        calls: list[tuple[str, dict[str, Any]]] = []
        for raw in msg.get("tool_calls") or []:
            fn = raw.get("function", {}) if isinstance(raw, dict) else {}
            name = fn.get("name")
            args = fn.get("arguments", {})
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            if isinstance(name, str) and isinstance(args, dict):
                calls.append((name, args))
        return content, calls


def find_ollama_exe() -> Path | None:
    """Locate portable runtime/ollama/ollama.exe or system PATH ollama."""
    candidate = PACKAGE_REPO_ROOT / "runtime" / "ollama" / "ollama.exe"
    if candidate.is_file():
        return candidate
    sys_exe = shutil.which("ollama")
    return Path(sys_exe) if sys_exe else None


def ensure_ollama_running(client: LocalOllamaClient, wait_seconds: float = 5.0) -> bool:
    """Auto-start portable Ollama with project-local models/ if not already running."""
    if client.status().running:
        return True
    exe = find_ollama_exe()
    if exe is None:
        return False

    env = os.environ.copy()
    models_dir = (PACKAGE_REPO_ROOT / "models").resolve()
    if models_dir.is_dir():
        env["OLLAMA_MODELS"] = str(models_dir)

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(
        [str(exe), "serve"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=creationflags,
    )
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if client.status().running:
            return True
        time.sleep(0.25)
    return client.status().running


def parse_tool_call(reply: str) -> tuple[str, dict[str, Any]] | None:
    """Fallback JSON tool parser for models that emit JSON in message content."""
    match = TOOL_FENCE_RE.search(reply)
    candidates = [match.group(1)] if match else []
    if reply.strip().startswith("{"):
        candidates.append(reply.strip())
    decoder = json.JSONDecoder()
    for raw in candidates:
        try:
            obj, _ = decoder.raw_decode(raw.lstrip())
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        name = obj.get("tool") or obj.get("name")
        if not isinstance(name, str):
            continue
        args = obj.get("args", obj.get("arguments", {}))
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                continue
        if isinstance(args, dict):
            return name, args
    return None


def execute_jarvis_tool(
    tool_name: str, args: dict[str, Any], memory: MemoryRAGStore
) -> str:
    """Execute one JARVIS desktop/memory tool and return text result."""
    try:
        if tool_name == "open_app":
            return open_application(
                target=str(args.get("target", "")),
                profile=str(args.get("profile", "")),
            )
        if tool_name == "volume_control":
            return control_volume(str(args.get("action", "")))
        if tool_name == "screenshot":
            return take_screenshot()
        if tool_name == "run_powershell":
            return run_powershell(str(args.get("command", "")))
        if tool_name == "remember_fact":
            memory.teach(str(args.get("question", "")), str(args.get("answer", "")))
            return "Saved to memory.db."
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        return f"Action error ({tool_name}): {exc}"
    return f"Unknown action: {tool_name}"


def run_jarvis_turn(
    client: LocalOllamaClient,
    memory: MemoryRAGStore,
    prompt: str,
    model: str = DEFAULT_MODEL,
    history: list[dict[str, str]] | None = None,
    max_steps: int = 6,
    on_event: Callable[[str, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> str:
    """Run one JARVIS turn with RAG retrieval, desktop actions, and cancellation."""
    rag_hits = memory.search(prompt, top_k=3)
    rag_context = ""
    if rag_hits:
        formatted = "\n".join(f"[{h.source}] {h.snippet}" for h in rag_hits)
        rag_context = f"Relevant Local Memory / RAG:\n{formatted}\n\n"
        if on_event:
            on_event("rag", f"Retrieved {len(rag_hits)} local memory/RAG match(es)")

    messages: list[dict[str, Any]] = [{"role": "system", "content": JARVIS_SYSTEM_PROMPT}]
    if history:
        messages.extend(history[-4:])
    messages.append({"role": "user", "content": f"{rag_context}{prompt}"})

    last_call: tuple[str, str] | None = None
    for step in range(1, max_steps + 1):
        if cancel_event and cancel_event.is_set():
            return "Stopped by user."
        if on_event:
            on_event("thinking", f"Step {step}/{max_steps} ({model})...")

        reply, calls = client.chat_turn(model=model, messages=messages, tools=JARVIS_TOOLS)
        if cancel_event and cancel_event.is_set():
            return "Stopped by user."

        if not calls:
            parsed = parse_tool_call(reply)
            if parsed:
                calls = [parsed]
        if not calls:
            return reply

        messages.append({"role": "assistant", "content": reply})
        for name, args in calls:
            sig = (name, json.dumps(args, sort_keys=True))
            if sig == last_call:
                return f"Stopped repeated action `{name}`."
            last_call = sig
            if on_event:
                on_event("action", f"{name}({json.dumps(args)})")
            out = execute_jarvis_tool(name, args, memory=memory)
            if on_event:
                on_event("result", out[:500])
            messages.append({"role": "user", "content": f"Action `{name}` result:\n{out}"})

    return "Completed action steps."
