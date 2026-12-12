"""Optional OpenAI-compatible cloud LLM client (Sarvam AI, etc.) with local fallback."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any

from ravi.config import DEFAULT_CONFIG_DIR

RAVI_TOKENS_PATH = DEFAULT_CONFIG_DIR / "tokens.json"

CLOUD_PRESETS: dict[str, dict[str, str]] = {
    "remote_gpu": {
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5-coder:7b",
        "label": "Remote GPU / T4 Ollama (/v1, no key needed)",
    },
    "groq": {
        "base_url": "https://api.groq.com/openai/v1",
        "model": "llama-3.3-70b-versatile",
        "label": "Groq Free Tier",
    },
    "openrouter": {
        "base_url": "https://openrouter.ai/api/v1",
        "model": "qwen/qwen-2.5-coder-32b-instruct:free",
        "label": "OpenRouter (:free models)",
    },
    "custom": {
        "base_url": "",
        "model": "",
        "label": "Custom Endpoint",
    },
}


def load_cloud_api_key() -> str:
    """Load saved cloud API key from ~/.ravi/tokens.json."""
    if not RAVI_TOKENS_PATH.is_file():
        return ""
    try:
        data = json.loads(RAVI_TOKENS_PATH.read_text(encoding="utf-8"))
        return str(data.get("cloud_api_key", "")).strip()
    except (OSError, json.JSONDecodeError):
        return ""


def save_cloud_api_key(api_key: str) -> None:
    """Persist or clear the cloud API key in ~/.ravi/tokens.json."""
    RAVI_TOKENS_PATH.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, str] = {}
    if RAVI_TOKENS_PATH.is_file():
        try:
            data = json.loads(RAVI_TOKENS_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    clean = api_key.strip()
    if clean:
        data["cloud_api_key"] = clean
    else:
        data.pop("cloud_api_key", None)
    RAVI_TOKENS_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


class CloudCreditExhaustedError(RuntimeError):
    """Raised when cloud API credits/quota are exhausted (402/429)."""


class CloudLLMClient:
    """OpenAI-compatible /chat/completions client for Sarvam AI and custom providers."""

    def __init__(self, base_url: str, api_key: str, timeout: int = 45) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key.strip()
        self.timeout = timeout

    def chat_turn(
        self,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> tuple[str, list[tuple[str, dict[str, Any]]]]:
        """Send a chat completion request; falls back cleanly if tools unsupported."""
        url = f"{self.base_url}/chat/completions"
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0.1,
        }
        if tools:
            payload["tools"] = tools

        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "User-Agent": "ravi-ai",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (402, 429):
                raise CloudCreditExhaustedError(
                    f"Cloud API credits/rate limit reached (HTTP {exc.code})."
                ) from exc
            if exc.code == 400 and tools:
                # Retry without tools if provider rejects tool schema
                return self.chat_turn(model=model, messages=messages, tools=None)
            raise RuntimeError(f"Cloud API error (HTTP {exc.code}).") from exc

        choices = data.get("choices") or []
        if not choices:
            return "", []
        msg = choices[0].get("message", {})
        content = str(msg.get("content") or "").strip()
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


def race_chat_turns(
    local_fn: Any,
    cloud_fn: Any,
) -> tuple[str, str, list[tuple[str, dict[str, Any]]]]:
    """Run local and cloud calls in parallel and return (winner_label, content, calls)."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_local = pool.submit(local_fn)
        f_cloud = pool.submit(cloud_fn)
        done, _ = wait({f_local, f_cloud}, return_when=FIRST_COMPLETED)
        first = next(iter(done))
        label = "local" if first is f_local else "cloud"
        try:
            content, calls = first.result()
            return label, content, calls
        except (CloudCreditExhaustedError, urllib.error.URLError, TimeoutError, OSError, RuntimeError):
            other = f_cloud if first is f_local else f_local
            other_label = "cloud" if label == "local" else "local"
            content, calls = other.result()
            return other_label, content, calls


def resolve_user_path(workspace: Path, rel_or_abs: str, full_pc_access: bool = False) -> Path:
    """Resolve a path inside workspace, or anywhere on PC when full_pc_access is enabled."""
    candidate = Path(rel_or_abs).expanduser()
    if full_pc_access:
        return candidate.resolve() if candidate.is_absolute() else (workspace.resolve() / candidate).resolve()
    root = workspace.resolve()
    target = (root / candidate).resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"Path '{rel_or_abs}' escapes workspace (enable Full PC Access to allow).")
    return target
