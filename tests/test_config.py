"""Tests for RAVI local configuration and connector registry."""

from pathlib import Path

import pytest

from ravi.config import PRESET_MODELS, RaviConfig, load_config, save_config
from ravi.connectors.registry import (
    disconnect_connector,
    list_connectors,
    save_connector_token,
    set_connector,
)


def test_load_config_defaults_when_missing(tmp_path: Path) -> None:
    cfg = load_config(tmp_path / "missing.json")
    assert cfg.model_repo == PRESET_MODELS["qwen2.5-coder-7b"]["repo"]
    assert cfg.connectors["huggingface"] is False
    assert cfg.connectors["github"] is False
    assert cfg.connectors["firebase-mcp"] is False


def test_save_and_reload_config(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    cfg = RaviConfig(model_repo="custom/repo", model_file="model.gguf", n_ctx=4096)
    set_connector(cfg, "github", True)
    save_config(cfg, path)

    reloaded = load_config(path)
    assert reloaded.model_repo == "custom/repo"
    assert reloaded.model_file == "model.gguf"
    assert reloaded.n_ctx == 4096
    assert reloaded.connectors["github"] is True


def test_unknown_connector_raises() -> None:
    cfg = RaviConfig()
    with pytest.raises(ValueError, match="Unknown connector"):
        set_connector(cfg, "unknown-service", True)


def test_list_connectors_reflects_real_auth_state(tmp_path: Path, monkeypatch) -> None:
    hf_token = tmp_path / "hf_token"
    fb_cfg = tmp_path / "firebase.json"
    monkeypatch.setattr("ravi.connectors.registry.HF_TOKEN_PATH", hf_token)
    monkeypatch.setattr("ravi.connectors.registry.FIREBASE_CONFIG_PATH", fb_cfg)
    monkeypatch.setattr("ravi.connectors.registry.shutil.which", lambda cmd: None)

    cfg = RaviConfig()
    states = {c.name: c.authenticated for c in list_connectors(cfg)}
    assert states["huggingface"] is False
    assert states["firebase-mcp"] is False
    assert states["github"] is False

    assert save_connector_token(cfg, "huggingface", "hf_test_123")["ok"] is True
    assert {c.name: c.authenticated for c in list_connectors(cfg)}["huggingface"] is True

    disconnect_connector(cfg, "huggingface")
    assert {c.name: c.authenticated for c in list_connectors(cfg)}["huggingface"] is False
