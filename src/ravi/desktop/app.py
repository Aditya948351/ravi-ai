"""Python desktop bridge for RAVI's HTML/CSS/JS UI using pywebview."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ravi.code.tools import list_project_files, read_file_snippet
from ravi.config import RaviConfig, load_config, save_config
from ravi.core.ollama import OllamaClient, ensure_ollama_running, run_coding_agent
from ravi.shell.runner import run_shell_command

UI_INDEX = Path(__file__).resolve().parent / "ui" / "index.html"


class DesktopAPI:
    """Exposed to JavaScript as `window.pywebview.api`."""

    def __init__(self, workspace: Path, config: RaviConfig) -> None:
        self.workspace = workspace.resolve()
        self.config = config
        self.ollama = OllamaClient(base_url=config.ollama_url)
        self._window: Any = None

    def attach_window(self, window: Any) -> None:
        """Bind the active pywebview window for native dialogs."""
        self._window = window

    def get_state(self) -> dict[str, Any]:
        """Return workspace files, Ollama status, and selected Qwen model."""
        status = self.ollama.status()
        return {
            "workspace": str(self.workspace),
            "files": list_project_files(self.workspace, max_files=150),
            "selected_model": self.config.ollama_model,
            "ollama": {
                "running": status.running,
                "url": status.url,
                "models": status.models,
                "error": status.error,
            },
        }

    def set_model(self, model_name: str) -> dict[str, str]:
        """Persist the selected Ollama Qwen model."""
        self.config.ollama_model = model_name.strip()
        save_config(self.config)
        return {"selected_model": self.config.ollama_model}

    def choose_workspace(self) -> dict[str, str]:
        """Open a native folder picker dialog to switch workspace."""
        if self._window is not None:
            import webview

            dialog_type = getattr(getattr(webview, "FileDialog", None), "FOLDER", None)
            if dialog_type is None:
                dialog_type = webview.FOLDER_DIALOG
            picked = self._window.create_file_dialog(dialog_type)
            if picked:
                self.workspace = Path(picked[0]).resolve()
        return {"workspace": str(self.workspace)}

    def read_file(self, rel_path: str) -> dict[str, str]:
        """Read a workspace file safely for the preview panel."""
        target = (self.workspace / rel_path).resolve()
        if target != self.workspace and self.workspace not in target.parents:
            return {"content": "Access denied: path outside workspace."}
        if not target.is_file():
            return {"content": f"File not found: {rel_path}"}
        return {"content": read_file_snippet(target, start_line=1, end_line=250)}

    def run_command(self, command: str) -> dict[str, Any]:
        """Run a shell command in the active workspace."""
        res = run_shell_command(command, cwd=self.workspace, timeout=60)
        return {
            "returncode": res.returncode,
            "stdout": res.stdout,
            "stderr": res.stderr,
        }

    def run_prompt(self, prompt: str, model: str | None = None) -> dict[str, Any]:
        """Run the Qwen + Ollama coding loop and return events + reply."""
        chosen_model = (model or self.config.ollama_model).strip()
        if chosen_model != self.config.ollama_model:
            self.config.ollama_model = chosen_model
            save_config(self.config)

        status = self.ollama.status()
        if not status.running:
            return {
                "events": [],
                "reply": (
                    "Ollama is not running on 127.0.0.1:11434.\n"
                    f"Start Ollama and pull Qwen:\n  ollama pull {chosen_model}"
                ),
            }

        events: list[dict[str, str]] = []

        def _collect(kind: str, message: str) -> None:
            events.append({"kind": kind, "message": message})

        reply = run_coding_agent(
            client=self.ollama,
            model=chosen_model,
            workspace=self.workspace,
            prompt=prompt,
            on_event=_collect,
        )
        return {"events": events, "reply": reply}


def launch_desktop(workspace: Path | None = None, config: RaviConfig | None = None) -> None:
    """Start the RAVI HTML/CSS/JS desktop window via pywebview."""
    import webview

    cfg = config or load_config()
    root = (workspace or Path.cwd()).resolve()
    ensure_ollama_running(OllamaClient(base_url=cfg.ollama_url), project_root=root)
    api = DesktopAPI(workspace=root, config=cfg)
    window = webview.create_window(
        title="RAVI — Local Coding Desktop (Qwen + Ollama)",
        url=UI_INDEX.as_uri(),
        js_api=api,
        width=1280,
        height=820,
        min_size=(960, 640),
    )
    api.attach_window(window)
    webview.start(debug=False)
