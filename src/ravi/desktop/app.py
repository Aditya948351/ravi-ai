"""Python desktop bridge for RAVI's HTML/CSS/JS IDE UI using pywebview."""

from __future__ import annotations

import shlex
import threading
from pathlib import Path
from typing import Any

from ravi.code.tools import (
    list_project_dirs,
    list_project_files,
    read_file_snippet,
    search_text,
)
from ravi.config import RaviConfig, load_config, save_config
from ravi.connectors.registry import (
    add_mcp_server as reg_add_mcp,
)
from ravi.connectors.registry import (
    disconnect_connector as reg_disconnect,
)
from ravi.connectors.registry import (
    list_connectors,
    set_connector,
    start_connector_auth,
)
from ravi.connectors.registry import (
    remove_mcp_server as reg_remove_mcp,
)
from ravi.connectors.registry import (
    save_connector_token as reg_save_token,
)
from ravi.connectors.registry import (
    toggle_mcp_server as reg_toggle_mcp,
)
from ravi.core.cloud import (
    CLOUD_PRESETS,
    CloudLLMClient,
    load_cloud_api_key,
    save_cloud_api_key,
)
from ravi.core.ollama import (
    OllamaClient,
    check_internet_online,
    ensure_ollama_running,
    run_coding_agent,
)
from ravi.shell.runner import run_shell_command

UI_INDEX = Path(__file__).resolve().parent / "ui" / "index.html"


class DesktopAPI:
    """Exposed to JavaScript as `window.pywebview.api`."""

    def __init__(self, workspace: Path, config: RaviConfig) -> None:
        self.workspace = workspace.resolve()
        self.config = config
        self.ollama = OllamaClient(base_url=config.ollama_url)
        self._window: Any = None
        self.chat_history: list[dict[str, str]] = []
        self._cancel_event = threading.Event()

    def attach_window(self, window: Any) -> None:
        """Bind the active pywebview window for native dialogs."""
        self._window = window

    def _safe_path(self, rel_path: str) -> Path | None:
        target = (self.workspace / rel_path).resolve()
        if target != self.workspace and self.workspace not in target.parents:
            return None
        return target

    def get_live_status(self) -> dict[str, Any]:
        """Fast live check for internet connectivity and local Ollama engine."""
        status = self.ollama.status()
        return {
            "internet_online": check_internet_online(),
            "ollama": {
                "running": status.running,
                "url": status.url,
                "models": status.models,
                "error": status.error,
            },
        }

    def _record_workspace(self, path: Path) -> None:
        resolved = str(path.resolve())
        self.config.last_workspace = resolved
        recent = [p for p in self.config.recent_workspaces if p != resolved]
        self.config.recent_workspaces = [resolved, *recent][:8]
        save_config(self.config)

    def _active_model(self) -> str:
        return self.config.workspace_models.get(
            str(self.workspace), self.config.ollama_model
        )

    def get_state(self) -> dict[str, Any]:
        """Return workspace files, folders, recent projects, live status, and MCPs."""
        live = self.get_live_status()
        return {
            "workspace": str(self.workspace),
            "recent_workspaces": self.config.recent_workspaces,
            "files": list_project_files(self.workspace, max_files=250),
            "folders": list_project_dirs(self.workspace, max_dirs=100),
            "selected_model": self._active_model(),
            "routing_mode": self.config.routing_mode,
            "cloud_provider": self.config.cloud_provider,
            "cloud_base_url": self.config.cloud_base_url,
            "cloud_model": self.config.cloud_model,
            "cloud_key_saved": bool(load_cloud_api_key()),
            "cloud_presets": CLOUD_PRESETS,
            "full_pc_access": self.config.full_pc_access,
            "internet_online": live["internet_online"],
            "ollama": live["ollama"],
            "connectors": [
                {
                    "name": c.name,
                    "enabled": c.enabled,
                    "authenticated": c.authenticated,
                    "account": c.account,
                    "description": c.description,
                    "cli_available": c.cli_available,
                }
                for c in list_connectors(self.config)
            ],
            "mcp_servers": self.config.mcp_servers,
        }

    def set_model(self, model_name: str) -> dict[str, str]:
        """Persist the selected Ollama Qwen model for the active workspace."""
        clean = model_name.strip()
        self.config.workspace_models[str(self.workspace)] = clean
        save_config(self.config)
        return {"selected_model": clean}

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
                self.chat_history.clear()
                self._record_workspace(self.workspace)
        return {"workspace": str(self.workspace)}

    def switch_workspace(self, folder_path: str) -> dict[str, Any]:
        """Switch active workspace to a remembered recent folder."""
        target = Path(folder_path).resolve()
        if not target.is_dir():
            return {"ok": False, "error": f"Folder not found: {folder_path}"}
        self.workspace = target
        self.chat_history.clear()
        self._record_workspace(self.workspace)
        return {"ok": True, "workspace": str(self.workspace)}

    def create_folder(self, rel_path: str) -> dict[str, Any]:
        """Create a new folder inside the active workspace."""
        target = self._safe_path(rel_path.strip())
        if target is None:
            return {"ok": False, "error": "Access denied: path outside workspace."}
        target.mkdir(parents=True, exist_ok=True)
        return {"ok": True, "path": rel_path.strip()}

    def read_file(self, rel_path: str) -> dict[str, str]:
        """Read a workspace file snippet (numbered) for quick inspection."""
        target = self._safe_path(rel_path)
        if target is None:
            return {"content": "Access denied: path outside workspace."}
        if not target.is_file():
            return {"content": f"File not found: {rel_path}"}
        return {"content": read_file_snippet(target, start_line=1, end_line=250)}

    def read_raw_file(self, rel_path: str) -> dict[str, Any]:
        """Read raw UTF-8 text of a workspace file for editing in the code editor."""
        target = self._safe_path(rel_path)
        if target is None:
            return {"ok": False, "error": "Access denied: path outside workspace."}
        if not target.is_file():
            return {"ok": False, "error": f"File not found: {rel_path}"}
        return {
            "ok": True,
            "path": rel_path,
            "content": target.read_text(encoding="utf-8", errors="replace"),
        }

    def save_file(self, rel_path: str, content: str) -> dict[str, Any]:
        """Save edited content from the code editor to disk."""
        target = self._safe_path(rel_path)
        if target is None:
            return {"ok": False, "error": "Access denied: path outside workspace."}
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return {"ok": True, "path": rel_path}

    def search_files(self, query: str) -> dict[str, Any]:
        """Search workspace files for a substring."""
        matches = search_text(self.workspace, query.strip(), max_results=50)
        return {
            "matches": [
                {"path": p, "line": ln, "text": txt} for p, ln, txt in matches
            ]
        }

    def toggle_connector(self, name: str, enabled: bool) -> dict[str, Any]:
        """Enable or disable a built-in connector (github, firebase-mcp, huggingface)."""
        try:
            set_connector(self.config, name, enabled)
            save_config(self.config)
            return {"ok": True}
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

    def authorize_connector(self, name: str) -> dict[str, Any]:
        """Start the interactive browser/CLI authorization flow for a connector."""
        res = start_connector_auth(name, config=self.config)
        if res.get("mode") == "connected":
            save_config(self.config)
        return res

    def save_connector_token(self, name: str, token: str) -> dict[str, Any]:
        """Save a token for Hugging Face or GitHub and persist config."""
        res = reg_save_token(self.config, name, token)
        if res.get("ok"):
            save_config(self.config)
        return res

    def disconnect_connector(self, name: str) -> dict[str, Any]:
        """Disconnect/logout a connector and persist config."""
        res = reg_disconnect(self.config, name)
        save_config(self.config)
        return res

    def add_mcp_server(
        self, name: str, transport: str, target: str, args_text: str = ""
    ) -> dict[str, Any]:
        """Add or update a custom MCP server in local config."""
        try:
            args = shlex.split(args_text) if args_text.strip() else []
            entry = reg_add_mcp(
                self.config, name=name, target=target, transport=transport, args=args
            )
            save_config(self.config)
            return {"ok": True, "server": entry}
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}

    def toggle_mcp_server(self, name: str, enabled: bool) -> dict[str, Any]:
        """Enable or disable a custom MCP server."""
        ok = reg_toggle_mcp(self.config, name, enabled)
        if ok:
            save_config(self.config)
        return {"ok": ok}

    def remove_mcp_server(self, name: str) -> dict[str, Any]:
        """Delete a custom MCP server from local config."""
        ok = reg_remove_mcp(self.config, name)
        if ok:
            save_config(self.config)
        return {"ok": ok}

    def run_command(self, command: str) -> dict[str, Any]:
        """Run a shell command in the active workspace."""
        res = run_shell_command(command, cwd=self.workspace, timeout=60)
        return {
            "returncode": res.returncode,
            "stdout": res.stdout,
            "stderr": res.stderr,
        }

    def save_cloud_settings(
        self,
        routing_mode: str,
        provider: str,
        base_url: str,
        cloud_model: str,
        api_key: str = "",
    ) -> dict[str, Any]:
        """Save hybrid routing mode, remote GPU / free cloud provider settings, and optional key."""
        self.config.routing_mode = routing_mode.strip() or "local"
        self.config.cloud_provider = provider.strip() or "remote_gpu"
        self.config.cloud_base_url = base_url.strip() or "http://127.0.0.1:11434/v1"
        self.config.cloud_model = cloud_model.strip() or "qwen2.5-coder:7b"
        if api_key.strip():
            save_cloud_api_key(api_key.strip())
        save_config(self.config)
        return {"ok": True, "cloud_key_saved": bool(load_cloud_api_key())}

    def clear_cloud_key(self) -> dict[str, Any]:
        """Remove saved cloud API key and reset routing to local."""
        save_cloud_api_key("")
        self.config.routing_mode = "local"
        save_config(self.config)
        return {"ok": True}

    def set_full_pc_access(self, enabled: bool) -> dict[str, bool]:
        """Toggle full PC path access for desktop assistant tasks."""
        self.config.full_pc_access = bool(enabled)
        save_config(self.config)
        return {"full_pc_access": self.config.full_pc_access}

    def stop_prompt(self) -> dict[str, bool]:
        """Request cancellation of the currently running prompt."""
        self._cancel_event.set()
        return {"ok": True}

    def run_prompt(self, prompt: str, model: str | None = None) -> dict[str, Any]:
        """Run the Qwen + Ollama coding loop and return events + reply."""
        self._cancel_event.clear()
        chosen_model = (model or self._active_model()).strip()
        if chosen_model != self._active_model():
            self.config.workspace_models[str(self.workspace)] = chosen_model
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

        api_key = load_cloud_api_key()
        use_remote = self.config.routing_mode != "local" and bool(
            api_key or (self.config.cloud_provider == "remote_gpu" and self.config.cloud_base_url)
        )
        cloud_client = (
            CloudLLMClient(base_url=self.config.cloud_base_url, api_key=api_key)
            if use_remote
            else None
        )

        reply = run_coding_agent(
            client=self.ollama,
            model=chosen_model,
            workspace=self.workspace,
            prompt=prompt,
            on_event=_collect,
            history=self.chat_history,
            cancel_event=self._cancel_event,
            cloud_client=cloud_client,
            cloud_model=self.config.cloud_model,
            routing_mode=self.config.routing_mode,
            full_pc_access=self.config.full_pc_access,
        )
        self.chat_history.append({"role": "user", "content": prompt})
        self.chat_history.append({"role": "assistant", "content": reply})
        return {"events": events, "reply": reply}


def launch_desktop(workspace: Path | None = None, config: RaviConfig | None = None) -> None:
    """Start the RAVI HTML/CSS/JS desktop window via pywebview."""
    import webview

    cfg = config or load_config()
    if workspace is not None:
        root = workspace.resolve()
    elif cfg.last_workspace and Path(cfg.last_workspace).is_dir():
        root = Path(cfg.last_workspace).resolve()
    else:
        root = Path.cwd().resolve()
    ensure_ollama_running(OllamaClient(base_url=cfg.ollama_url), project_root=root)
    api = DesktopAPI(workspace=root, config=cfg)
    api._record_workspace(root)
    window = webview.create_window(
        title="RAVI — Local Code Editor (Qwen + Ollama)",
        url=UI_INDEX.as_uri(),
        js_api=api,
        width=1400,
        height=880,
        min_size=(1040, 680),
    )
    api.attach_window(window)
    webview.start(debug=False)
