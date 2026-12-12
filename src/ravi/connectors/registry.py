"""Connector registry for GitHub, Firebase MCP, and Hugging Face."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from typing import Any

from ravi.config import RaviConfig

SUPPORTED_CONNECTORS: dict[str, str] = {
    "huggingface": "Local GGUF weight downloads from Hugging Face (no API key needed)",
    "github": "GitHub repository, issues, and Actions integration",
    "firebase-mcp": "Firebase Hosting (Spark free tier) & Firebase MCP integration",
}

CONNECTOR_BINARIES: dict[str, tuple[str, ...]] = {
    "github": ("git", "gh"),
    "firebase-mcp": ("firebase", "npx"),
    "huggingface": ("python",),
}


@dataclass(frozen=True)
class ConnectorInfo:
    """Metadata and enabled state for a connector."""

    name: str
    enabled: bool
    description: str
    cli_available: bool = True


def _check_cli_available(name: str) -> bool:
    candidates = CONNECTOR_BINARIES.get(name, ())
    if not candidates:
        return True
    return any(shutil.which(cmd) is not None for cmd in candidates)


def list_connectors(config: RaviConfig) -> list[ConnectorInfo]:
    """Return status info for all supported connectors."""
    return [
        ConnectorInfo(
            name=name,
            enabled=bool(config.connectors.get(name, False)),
            description=desc,
            cli_available=_check_cli_available(name),
        )
        for name, desc in SUPPORTED_CONNECTORS.items()
    ]


def set_connector(config: RaviConfig, name: str, enabled: bool) -> None:
    """Enable or disable a supported connector in-place."""
    normalized = name.strip().lower()
    if normalized not in SUPPORTED_CONNECTORS:
        supported = ", ".join(SUPPORTED_CONNECTORS)
        raise ValueError(f"Unknown connector '{name}'. Choose from: {supported}")
    config.connectors[normalized] = enabled


def add_mcp_server(
    config: RaviConfig,
    name: str,
    target: str,
    transport: str = "stdio",
    args: list[str] | None = None,
) -> dict[str, Any]:
    """Add or update a custom MCP server entry in config."""
    clean_name = name.strip()
    clean_target = target.strip()
    if not clean_name or not clean_target:
        raise ValueError("MCP server name and command/URL are required.")

    entry: dict[str, Any] = {
        "name": clean_name,
        "transport": transport.strip().lower() or "stdio",
        "target": clean_target,
        "args": args or [],
        "enabled": True,
    }
    config.mcp_servers = [s for s in config.mcp_servers if s.get("name") != clean_name]
    config.mcp_servers.append(entry)
    return entry


def remove_mcp_server(config: RaviConfig, name: str) -> bool:
    """Remove a custom MCP server by name; return True if removed."""
    before = len(config.mcp_servers)
    config.mcp_servers = [s for s in config.mcp_servers if s.get("name") != name]
    return len(config.mcp_servers) < before


def toggle_mcp_server(config: RaviConfig, name: str, enabled: bool) -> bool:
    """Enable or disable a custom MCP server by name."""
    for srv in config.mcp_servers:
        if srv.get("name") == name:
            srv["enabled"] = enabled
            return True
    return False
