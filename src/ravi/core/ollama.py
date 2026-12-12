"""Local Ollama client and Qwen coding agent loop (zero API keys)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ravi.code.tools import list_project_files, read_file_snippet, search_text
from ravi.shell.runner import run_shell_command

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"

CODING_SYSTEM_PROMPT = """You are RAVI (Reasoning Assistant for Virtual Intelligence), a local-first coding assistant powered by Qwen via Ollama.
You have tools to inspect, edit, and test the user's project.

When you need to use a tool, respond ONLY with a single JSON object inside ```tool``` fences:
```tool
{"tool": "<tool_name>", "args": { ... }}
```

Available tools:
1. list_files: {"max_files": 100}
2. read_file: {"path": "relative/path.py", "start_line": 1, "end_line": 120}
3. search_code: {"query": "symbol_or_text"}
4. edit_file: {"path": "relative/path.py", "target": "exact old text", "replacement": "new text"}
5. write_file: {"path": "relative/path.py", "content": "full file content"}
6. run_command: {"command": "pytest -v"}

Rules:
- Always read a file before editing it.
- Keep edits minimal, surgical, and accurate.
- After editing code, run tests or a check with run_command to verify.
- Once done (or if you need no tools), reply directly to the user in clear markdown without ```tool``` fences.
"""

TOOL_FENCE_RE = re.compile(r"```tool\s*(\{.*?\})\s*```", re.DOTALL)


@dataclass(frozen=True)
class OllamaStatus:
    """Health and available models from local Ollama server."""

    running: bool
    url: str
    models: list[str]
    error: str = ""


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
        data = self._request(
            "/api/chat",
            payload={
                "model": model,
                "messages": messages,
                "stream": False,
                "options": {"temperature": 0.1},
            },
        )
        return data.get("message", {}).get("content", "").strip()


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


def execute_coding_tool(workspace: Path, tool_name: str, args: dict[str, Any]) -> str:
    """Execute one local coding tool inside workspace and return text output."""
    try:
        return _execute_coding_tool_inner(workspace, tool_name, args)
    except (KeyError, ValueError, OSError) as exc:
        return f"Tool error ({tool_name}): {exc}"


def _execute_coding_tool_inner(workspace: Path, tool_name: str, args: dict[str, Any]) -> str:
    if tool_name == "list_files":
        max_files = int(args.get("max_files", 100))
        files = list_project_files(workspace, max_files=max_files)
        return "\n".join(files) if files else "(workspace is empty)"

    if tool_name == "read_file":
        rel = _pick_arg(args, "path", "file", "filepath", "filename")
        target = _safe_resolve(workspace, rel)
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
        target = _safe_resolve(workspace, rel)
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
        target = _safe_resolve(workspace, rel)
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

    return f"Error: unknown tool '{tool_name}'"


def parse_tool_call(reply: str) -> tuple[str, dict[str, Any]] | None:
    """Extract a ```tool { ... } ``` JSON call from model output if present."""
    match = TOOL_FENCE_RE.search(reply)
    if not match:
        return None
    try:
        payload = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    tool_name = payload.get("tool")
    args = payload.get("args", {})
    if not isinstance(tool_name, str) or not isinstance(args, dict):
        return None
    return tool_name, args


def run_coding_agent(
    client: OllamaClient,
    model: str,
    workspace: Path,
    prompt: str,
    max_steps: int = 6,
    on_event: Callable[[str, str], None] | None = None,
) -> str:
    """Run an iterative Qwen + Ollama coding loop with local file & test tools."""
    files_preview = list_project_files(workspace, max_files=60)
    workspace_summary = "\n".join(f"- {f}" for f in files_preview) or "(empty)"
    messages: list[dict[str, str]] = [
        {"role": "system", "content": CODING_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"Workspace: {workspace}\n"
                f"Files:\n{workspace_summary}\n\n"
                f"Task: {prompt}"
            ),
        },
    ]

    for step in range(1, max_steps + 1):
        if on_event:
            on_event("thinking", f"Step {step}/{max_steps}: asking {model}...")
        reply = client.chat(model=model, messages=messages)
        tool_call = parse_tool_call(reply)
        if not tool_call:
            return reply

        tool_name, args = tool_call
        if on_event:
            on_event("tool", f"{tool_name}({json.dumps(args)})")

        tool_output = execute_coding_tool(workspace, tool_name, args)
        if on_event:
            on_event("tool_result", tool_output[:800])

        messages.append({"role": "assistant", "content": reply})
        messages.append(
            {
                "role": "user",
                "content": f"Tool `{tool_name}` output:\n```\n{tool_output}\n```",
            }
        )

    return "Reached max coding steps. Ask me to continue if more edits are needed."
