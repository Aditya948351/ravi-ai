"""Connector registry for GitHub, Firebase MCP, and Hugging Face."""

from __future__ import annotations

from dataclasses import dataclass

from ravi.config import RaviConfig

SUPPORTED_CONNECTORS: dict[str, str] = {
    "huggingface": "Local GGUF weight downloads from Hugging Face (no API key needed)",
    "github": "GitHub repository, issues, and Actions integration",
    "firebase-mcp": "Firebase Hosting (Spark free tier) & Firebase MCP integration",
}


@dataclass(frozen=True)
class ConnectorInfo:
    """Metadata and enabled state for a connector."""

    name: str
    enabled: bool
    description: str


def list_connectors(config: RaviConfig) -> list[ConnectorInfo]:
    """Return status info for all supported connectors."""
    return [
        ConnectorInfo(
            name=name,
            enabled=bool(config.connectors.get(name, False)),
            description=desc,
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
