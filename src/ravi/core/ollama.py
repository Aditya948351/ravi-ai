"""Local Ollama client and Qwen coding agent loop (zero API keys)."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ravi.code.tools import list_project_files, read_file_snippet, search_text
from ravi.connectors.registry import list_firebase_projects, list_github_repos
from ravi.core.cloud import (
    CloudCreditExhaustedError,
    CloudLLMClient,
    race_chat_turns,
    resolve_user_path,
)
from ravi.shell.runner import run_shell_command

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"

CODING_SYSTEM_PROMPT = """You are RAVI (Reasoning Assistant for Virtual Intelligence), a local-first coding and desktop assistant.

Rules:
- For general questions that do not need tools, reply directly in clear markdown without calling any tools.
- NEVER run `git init` or `git clone` unless the user explicitly asks you to initialize or clone a repo.
- When asked about GitHub repositories (e.g. "is there a repo named X", "list my repos"), ALWAYS call `github_list_repos` (with optional `query`).
- For workspace files, use `write_file`, `read_file`, `edit_file`, `list_files`, `search_code`.
- For shell/system operations, use `run_command`.
- After making code changes, summarize clearly and concisely.
"""

OLLAMA_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files in the current workspace.",
            "parameters": {
                "type": "object",
                "properties": {"max_files": {"type": "integer"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read lines from a file in the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "start_line": {"type": "integer"},
                    "end_line": {"type": "integer"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_code",
            "description": "Search for a substring across workspace files.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a file in the workspace (creates parent folders automatically).",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Replace exact target text in an existing file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "target": {"type": "string"},
                    "replacement": {"type": "string"},
                },
                "required": ["path", "target", "replacement"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Run a shell command in the workspace (e.g., git clone, pytest, npm).",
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
            "name": "github_list_repos",
            "description": "List or search the authenticated user's GitHub repositories.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer"},
                    "query": {"type": "string", "description": "Optional repo name filter"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "firebase_list_projects",
            "description": "List Firebase projects for the signed-in account (requires Firebase MCP connector).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

TOOL_FENCE_RE = re.compile(r"```(?:tool|json)?\s*(\{.*\})\s*```", re.DOTALL)


@dataclass(frozen=True)
class OllamaStatus:
    """Health and available models from local Ollama server."""

    running: bool
    url: str
    models: list[str]
    error: str = ""


def check_internet_online(timeout: float = 1.5) -> bool:
    """Return True if internet connectivity is reachable, False when offline."""
    for host in ("1.1.1.1", "8.8.8.8"):
        try:
            with socket.create_connection((host, 443), timeout=timeout):
                return True
        except OSError:
            continue
    return False


class OllamaClient:
    """Lightweight stdlib HTTP client for local Ollama."""

    def __init__(self, base_url: str = DEFAULT_OLLAMA_URL, timeout: int = 180) -> None:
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
            return OllamaStatus(running=True, url=self.base_url, models=names)
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            return OllamaStatus(running=False, url=self.base_url, models=[], error=str(exc))

    def chat(self, model: str, messages: list[dict[str, str]]) -> str:
        """Send a non-streaming chat completion request to Ollama."""
        content, _ = self.chat_turn(model=model, messages=messages)
        return content

    def chat_turn(
        self,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> tuple[str, list[tuple[str, dict[str, Any]]]]:
        """Send a chat request and return (text_content, native_tool_calls)."""
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "keep_alive": "15m",
            "options": {"temperature": 0.1, "num_ctx": 2048, "num_predict": 768},
        }
        if tools:
            payload["tools"] = tools
        data = self._request("/api/chat", payload=payload)
        msg = data.get("message", {})
        content = str(msg.get("content", "")).strip()
        calls: list[tuple[str, dict[str, Any]]] = []
        for raw_call in msg.get("tool_calls") or []:
            fn = raw_call.get("function", {}) if isinstance(raw_call, dict) else {}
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


PACKAGE_REPO_ROOT = Path(__file__).resolve().parents[3]


def find_local_ollama_exe(project_root: Path | None = None) -> Path | None:
    """Locate project-local portable ollama.exe or fallback to PATH."""
    roots = [project_root, Path.cwd(), PACKAGE_REPO_ROOT]
    for root in roots:
        if root is None:
            continue
        candidate = root / "runtime" / "ollama" / "ollama.exe"
        if candidate.is_file():
            return candidate
    system_exe = shutil.which("ollama")
    return Path(system_exe) if system_exe else None


def ensure_ollama_running(
    client: OllamaClient, project_root: Path | None = None, wait_seconds: float = 5.0
) -> bool:
    """Start project-local Ollama in the background if not already reachable."""
    if client.status().running:
        return True

    exe = find_local_ollama_exe(project_root)
    if exe is None:
        return False

    env = os.environ.copy()
    runtime_root = exe.parent.parent.parent
    models_dir = (runtime_root / "models").resolve()
    if models_dir.is_dir() or project_root is not None:
        models_dir.mkdir(parents=True, exist_ok=True)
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


def _safe_resolve(workspace: Path, rel_path: str) -> Path:
    root = workspace.resolve()
    target = (root / rel_path).resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"Path '{rel_path}' escapes workspace root.")
    return target


def _pick_arg(args: dict[str, Any], *keys: str) -> str:
    """Return the first non-empty string argument among alias keys."""
    for key in keys:
        if key in args and args[key] is not None:
            return str(args[key])
    raise KeyError(keys[0])


def execute_coding_tool(
    workspace: Path,
    tool_name: str,
    args: dict[str, Any],
    full_pc_access: bool = False,
) -> str:
    """Execute one local coding tool inside workspace (or full PC) and return text output."""
    try:
        return _execute_coding_tool_inner(
            workspace, tool_name, args, full_pc_access=full_pc_access
        )
    except (KeyError, ValueError, OSError) as exc:
        return f"Tool error ({tool_name}): {exc}"


def _execute_coding_tool_inner(
    workspace: Path,
    tool_name: str,
    args: dict[str, Any],
    full_pc_access: bool = False,
) -> str:
    if tool_name == "list_files":
        max_files = int(args.get("max_files", 100))
        files = list_project_files(workspace, max_files=max_files)
        return "\n".join(files) if files else "(workspace is empty)"

    if tool_name == "read_file":
        rel = _pick_arg(args, "path", "file", "filepath", "filename")
        target = resolve_user_path(workspace, rel, full_pc_access=full_pc_access)
        if not target.is_file():
            return f"Error: file not found: {rel}"
        start = int(args.get("start_line", 1))
        end = int(args.get("end_line", start + 119))
        return read_file_snippet(target, start_line=start, end_line=end)

    if tool_name == "search_code":
        matches = search_text(workspace, str(args.get("query", "")))
        if not matches:
            return "(no matches found)"
        return "\n".join(f"{p}:{ln}: {txt}" for p, ln, txt in matches)

    if tool_name == "edit_file":
        rel = _pick_arg(args, "path", "file", "filepath", "filename")
        target = resolve_user_path(workspace, rel, full_pc_access=full_pc_access)
        if not target.is_file():
            return f"Error: file not found: {rel}"
        old = _pick_arg(args, "target", "old_text", "old")
        new = _pick_arg(args, "replacement", "new_text", "new")
        content = target.read_text(encoding="utf-8")
        if old not in content:
            return f"Error: target text not found in {rel}"
        target.write_text(content.replace(old, new, 1), encoding="utf-8")
        return f"Updated {rel}"

    if tool_name == "write_file":
        rel = _pick_arg(args, "path", "file", "filepath", "filename")
        content = _pick_arg(args, "content", "text", "code")
        target = resolve_user_path(workspace, rel, full_pc_access=full_pc_access)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"Wrote {rel}"

    if tool_name == "run_command":
        cmd = _pick_arg(args, "command", "cmd")
        res = run_shell_command(cmd, cwd=workspace, timeout=60)
        out = res.stdout.strip()
        err = res.stderr.strip()
        parts = [f"exit_code={res.returncode}"]
        if out:
            parts.append(f"stdout:\n{out[:3000]}")
        if err:
            parts.append(f"stderr:\n{err[:3000]}")
        return "\n".join(parts)

    if tool_name == "github_list_repos":
        limit = int(args.get("limit", 30))
        query = str(args.get("query", ""))
        return list_github_repos(limit=limit, query=query)

    if tool_name == "firebase_list_projects":
        return list_firebase_projects()

    return f"Error: unknown tool '{tool_name}'"


def _extract_json_object(text: str) -> dict[str, Any] | None:
    """Parse a JSON tool-call object from fenced or raw model output."""
    match = TOOL_FENCE_RE.search(text)
    candidates = [match.group(1)] if match else []
    stripped = text.strip()
    if stripped.startswith("{"):
        candidates.append(stripped)

    decoder = json.JSONDecoder()
    for candidate in candidates:
        try:
            obj, _ = decoder.raw_decode(candidate.lstrip())
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            continue
    return None


def parse_tool_call(reply: str) -> tuple[str, dict[str, Any]] | None:
    """Extract a tool call (tool/args, name/arguments, or flat JSON) from model output."""
    payload = _extract_json_object(reply)
    if payload is None:
        return None

    tool_name = payload.get("tool") or payload.get("name")
    if not isinstance(tool_name, str):
        return None

    if "args" in payload:
        args = payload["args"]
    elif "arguments" in payload:
        args = payload["arguments"]
    else:
        args = {k: v for k, v in payload.items() if k not in {"tool", "name"}}

    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            return None

    if not isinstance(args, dict):
        return None
    return tool_name, args


def run_coding_agent(
    client: OllamaClient,
    model: str,
    workspace: Path,
    prompt: str,
    max_steps: int = 12,
    on_event: Callable[[str, str], None] | None = None,
    history: list[dict[str, Any]] | None = None,
    cancel_event: threading.Event | None = None,
    cloud_client: CloudLLMClient | None = None,
    cloud_model: str = "",
    routing_mode: str = "local",
    full_pc_access: bool = False,
) -> str:
    """Run an iterative Qwen/Cloud coding loop with automatic local fallback."""
    files_preview = list_project_files(workspace, max_files=40)
    workspace_summary = "\n".join(f"- {f}" for f in files_preview) or "(empty)"
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": CODING_SYSTEM_PROMPT},
    ]
    if history:
        messages.extend(history[-4:])
    messages.append(
        {
            "role": "user",
            "content": (
                f"Workspace: {workspace}\n"
                f"Files:\n{workspace_summary}\n\n"
                f"Task: {prompt}"
            ),
        }
    )

    last_call: tuple[str, str] | None = None
    use_cloud = cloud_client is not None and bool(cloud_model) and routing_mode != "local"
    for step in range(1, max_steps + 1):
        if cancel_event and cancel_event.is_set():
            return "Stopped by user."
        if on_event:
            label = cloud_model if (use_cloud and routing_mode == "cloud_fallback") else model
            if use_cloud and routing_mode == "race":
                label = f"{model} vs {cloud_model}"
            on_event("thinking", f"Step {step}/{max_steps}: asking {label}...")

        reply = ""
        native_calls: list[tuple[str, dict[str, Any]]] = []

        if use_cloud and routing_mode == "race" and hasattr(client, "chat_turn"):
            winner, reply, native_calls = race_chat_turns(
                lambda: client.chat_turn(model=model, messages=messages, tools=OLLAMA_TOOLS),
                lambda: cloud_client.chat_turn(  # type: ignore[union-attr]
                    model=cloud_model, messages=messages, tools=OLLAMA_TOOLS
                ),
            )
            if on_event:
                on_event("thinking", f"Fastest response from: {winner}")
        elif use_cloud and routing_mode == "cloud_fallback":
            try:
                reply, native_calls = cloud_client.chat_turn(  # type: ignore[union-attr]
                    model=cloud_model, messages=messages, tools=OLLAMA_TOOLS
                )
            except (
                CloudCreditExhaustedError,
                urllib.error.URLError,
                TimeoutError,
                OSError,
                RuntimeError,
            ) as exc:
                if on_event:
                    on_event("thinking", f"Cloud fallback to local {model} ({exc})")
                use_cloud = False
                reply, native_calls = client.chat_turn(
                    model=model, messages=messages, tools=OLLAMA_TOOLS
                )
        elif hasattr(client, "chat_turn"):
            reply, native_calls = client.chat_turn(
                model=model, messages=messages, tools=OLLAMA_TOOLS
            )
        else:
            reply = client.chat(model=model, messages=messages)
            native_calls = []

        if cancel_event and cancel_event.is_set():
            return "Stopped by user."

        tool_calls = native_calls
        if not tool_calls:
            parsed = parse_tool_call(reply)
            if parsed:
                tool_calls = [parsed]

        if not tool_calls:
            return reply

        messages.append({"role": "assistant", "content": reply})
        for tool_name, args in tool_calls:
            if cancel_event and cancel_event.is_set():
                return "Stopped by user."
            call_sig = (tool_name, json.dumps(args, sort_keys=True))
            if call_sig == last_call:
                return f"Stopped repeated tool call `{tool_name}`."
            last_call = call_sig

            if on_event:
                on_event("tool", f"{tool_name}({json.dumps(args)})")

            tool_output = execute_coding_tool(
                workspace, tool_name, args, full_pc_access=full_pc_access
            )
            if on_event:
                on_event("tool_result", tool_output[:800])

            messages.append(
                {
                    "role": "user",
                    "content": f"Tool `{tool_name}` output:\n```\n{tool_output}\n```",
                }
            )

    return "Reached max coding steps. Ask me to continue if more edits are needed."
