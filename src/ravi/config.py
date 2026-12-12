"""Local configuration management for RAVI."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_DIR = Path.home() / ".ravi"
DEFAULT_CONFIG_PATH = DEFAULT_CONFIG_DIR / "config.json"

PRESET_MODELS: dict[str, dict[str, str]] = {
    "qwen2.5-coder-7b": {
        "repo": "Qwen/Qwen2.5-Coder-7B-Instruct-GGUF",
        "file": "qwen2.5-coder-7b-instruct-q4_k_m.gguf",
        "vram": "~4.7 GB (Q4_K_M) — Best accuracy for 6 GB VRAM",
    },
    "qwen2.5-coder-3b": {
        "repo": "Qwen/Qwen2.5-Coder-3B-Instruct-GGUF",
        "file": "qwen2.5-coder-3b-instruct-q4_k_m.gguf",
        "vram": "~2.1 GB (Q4_K_M) — Fast with larger context",
    },
}


def default_connectors() -> dict[str, bool]:
    """Return default connector states (all disconnected until authorized)."""
    return {
        "huggingface": False,
        "github": False,
        "firebase-mcp": False,
    }


@dataclass
class RaviConfig:
    """Persisted local configuration for RAVI."""

    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5-coder:7b"
    model_repo: str = PRESET_MODELS["qwen2.5-coder-7b"]["repo"]
    model_file: str = PRESET_MODELS["qwen2.5-coder-7b"]["file"]
    models_dir: str = str(DEFAULT_CONFIG_DIR / "models")
    n_gpu_layers: int = -1
    n_ctx: int = 8192
    last_workspace: str = ""
    recent_workspaces: list[str] = field(default_factory=list)
    workspace_models: dict[str, str] = field(default_factory=dict)
    routing_mode: str = "local"
    cloud_provider: str = "remote_gpu"
    cloud_base_url: str = "http://127.0.0.1:11434/v1"
    cloud_model: str = "qwen2.5-coder:7b"
    full_pc_access: bool = False
    connectors: dict[str, bool] = field(default_factory=default_connectors)
    mcp_servers: list[dict[str, Any]] = field(default_factory=list)


def load_config(config_path: Path | None = None) -> RaviConfig:
    """Load configuration from disk, returning defaults if none exists."""
    path = config_path or DEFAULT_CONFIG_PATH
    if not path.exists():
        return RaviConfig()

    raw = json.loads(path.read_text(encoding="utf-8"))
    connectors = default_connectors()
    connectors.update(raw.get("connectors", {}))
    mcp_servers = raw.get("mcp_servers", [])
    if not isinstance(mcp_servers, list):
        mcp_servers = []
    recent = raw.get("recent_workspaces", [])
    if not isinstance(recent, list):
        recent = []
    ws_models = raw.get("workspace_models", {})
    if not isinstance(ws_models, dict):
        ws_models = {}
    return RaviConfig(
        ollama_url=raw.get("ollama_url", RaviConfig.ollama_url),
        ollama_model=raw.get("ollama_model", RaviConfig.ollama_model),
        model_repo=raw.get("model_repo", RaviConfig.model_repo),
        model_file=raw.get("model_file", RaviConfig.model_file),
        models_dir=raw.get("models_dir", RaviConfig().models_dir),
        n_gpu_layers=int(raw.get("n_gpu_layers", -1)),
        n_ctx=int(raw.get("n_ctx", 8192)),
        last_workspace=str(raw.get("last_workspace", "")),
        recent_workspaces=[str(p) for p in recent],
        workspace_models={str(k): str(v) for k, v in ws_models.items()},
        routing_mode=str(raw.get("routing_mode", "local")),
        cloud_provider=str(raw.get("cloud_provider", "remote_gpu")),
        cloud_base_url=str(raw.get("cloud_base_url", "http://127.0.0.1:11434/v1")),
        cloud_model=str(raw.get("cloud_model", "qwen2.5-coder:7b")),
        full_pc_access=bool(raw.get("full_pc_access", False)),
        connectors=connectors,
        mcp_servers=mcp_servers,
    )


def save_config(config: RaviConfig, config_path: Path | None = None) -> Path:
    """Persist configuration to disk and return the written path."""
    path = config_path or DEFAULT_CONFIG_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(config), indent=2) + "\n", encoding="utf-8")
    return path
