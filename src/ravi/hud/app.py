"""Python pywebview backend for the RAVI JARVIS HUD."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from ravi.actions.desktop import (
    control_volume,
    get_system_telemetry,
    open_application,
    speak_text,
    take_screenshot,
)
from ravi.core.jarvis import (
    DEFAULT_MODEL,
    LocalOllamaClient,
    ensure_ollama_running,
    run_jarvis_turn,
)
from ravi.memory.rag import MemoryRAGStore

UI_INDEX = Path(__file__).resolve().parent / "ui" / "index.html"


class JarvisHUDAPI:
    """Exposed to the JARVIS HTML/CSS/JS HUD as `window.pywebview.api`."""

    def __init__(self, memory: MemoryRAGStore | None = None) -> None:
        self.ollama = LocalOllamaClient()
        self.memory = memory or MemoryRAGStore()
        self.model = DEFAULT_MODEL
        self.voice_enabled = False
        self.chat_history: list[dict[str, str]] = []
        self._cancel_event = threading.Event()
        self._window: Any = None

    def attach_window(self, window: Any) -> None:
        """Bind active pywebview window for native folder dialogs."""
        self._window = window

    def get_telemetry(self) -> dict[str, Any]:
        """Return live CPU/RAM/RTX 4050/Battery/Net + Ollama + RAG stats."""
        stats = get_system_telemetry()
        oll = self.ollama.status()
        return {
            "system": stats,
            "ollama": {"running": oll.running, "models": oll.models},
            "selected_model": self.model,
            "voice_enabled": self.voice_enabled,
            "rag": self.memory.stats(),
            "recent_qa": self.memory.list_qa(limit=6),
        }

    def set_model(self, model_name: str) -> dict[str, str]:
        """Switch active local Ollama model."""
        self.model = model_name.strip() or DEFAULT_MODEL
        return {"selected_model": self.model}

    def set_voice(self, enabled: bool) -> dict[str, bool]:
        """Enable or disable spoken JARVIS responses."""
        self.voice_enabled = bool(enabled)
        return {"voice_enabled": self.voice_enabled}

    def quick_action(self, action: str, arg: str = "") -> dict[str, str]:
        """Run a 1-click desktop action from the HUD."""
        if action == "open":
            return {"message": open_application(arg)}
        if action == "volume":
            return {"message": control_volume(arg)}
        if action == "screenshot":
            return {"message": take_screenshot()}
        return {"message": f"Unknown quick action: {action}"}

    def index_folder_dialog(self) -> dict[str, Any]:
        """Pick a folder via native dialog and index it for local RAG."""
        if self._window is None:
            return {"ok": False, "error": "Window not ready."}
        import webview

        dialog_type = getattr(getattr(webview, "FileDialog", None), "FOLDER", None)
        if dialog_type is None:
            dialog_type = webview.FOLDER_DIALOG
        picked = self._window.create_file_dialog(dialog_type)
        if not picked:
            return {"ok": False, "cancelled": True}
        summary = self.memory.index_folder(Path(picked[0]))
        return {"ok": True, "folder": picked[0], **summary}

    def teach(self, question: str, answer: str) -> dict[str, Any]:
        """Teach JARVIS a custom Q&A pair in SQLite memory.db."""
        try:
            self.memory.teach(question, answer)
            return {"ok": True}
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

    def stop_prompt(self) -> dict[str, bool]:
        """Cancel the currently running JARVIS turn."""
        self._cancel_event.set()
        return {"ok": True}

    def ask(self, prompt: str, model: str | None = None) -> dict[str, Any]:
        """Run one JARVIS turn with RAG + desktop actions."""
        self._cancel_event.clear()
        chosen = (model or self.model).strip() or DEFAULT_MODEL
        self.model = chosen

        if not self.ollama.status().running:
            return {
                "events": [],
                "reply": "Local Ollama is offline. Ensure runtime/ollama/ollama.exe is available.",
            }

        events: list[dict[str, str]] = []

        def _collect(kind: str, msg: str) -> None:
            events.append({"kind": kind, "message": msg})

        reply = run_jarvis_turn(
            client=self.ollama,
            memory=self.memory,
            prompt=prompt,
            model=chosen,
            history=self.chat_history,
            on_event=_collect,
            cancel_event=self._cancel_event,
        )
        self.chat_history.append({"role": "user", "content": prompt})
        self.chat_history.append({"role": "assistant", "content": reply})
        if self.voice_enabled and reply and reply != "Stopped by user.":
            speak_text(reply)
        return {"events": events, "reply": reply}


def launch_hud() -> None:
    """Start the RAVI JARVIS HUD desktop window."""
    import webview

    ensure_ollama_running(LocalOllamaClient())
    api = JarvisHUDAPI()
    window = webview.create_window(
        title="R A V I — Personal System Intelligence",
        url=UI_INDEX.as_uri(),
        js_api=api,
        width=1320,
        height=840,
        min_size=(980, 640),
    )
    api.attach_window(window)
    webview.start(debug=False)
