"""Connector registry and beginner-friendly authorization for GitHub, Firebase MCP, and Hugging Face."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ravi.config import DEFAULT_CONFIG_DIR, RaviConfig

SUPPORTED_CONNECTORS: dict[str, str] = {
    "github": "GitHub repositories, commits, push, and Actions",
    "firebase-mcp": "Firebase Hosting (Spark free tier) & Firebase MCP tools",
    "huggingface": "Hugging Face models (public GGUFs work free; sign in for gated/private repos)",
}

CONNECTOR_BINARIES: dict[str, tuple[str, ...]] = {
    "github": ("gh", "git"),
    "firebase-mcp": ("firebase", "npx"),
    "huggingface": ("python",),
}

HF_TOKEN_PATH = Path.home() / ".cache" / "huggingface" / "token"
FIREBASE_CONFIG_PATH = Path.home() / ".config" / "configstore" / "firebase-tools.json"
RAVI_TOKENS_PATH = DEFAULT_CONFIG_DIR / "tokens.json"


@dataclass(frozen=True)
class ConnectorInfo:
    """Metadata, CLI availability, and real auth state for a connector."""

    name: str
    enabled: bool
    authenticated: bool
    account: str
    description: str
    cli_available: bool = True


def _check_cli_available(name: str) -> bool:
    candidates = CONNECTOR_BINARIES.get(name, ())
    if not candidates:
        return True
    return any(shutil.which(cmd) is not None for cmd in candidates)


def _read_saved_token(name: str) -> str:
    if not RAVI_TOKENS_PATH.is_file():
        return ""
    try:
        data = json.loads(RAVI_TOKENS_PATH.read_text(encoding="utf-8"))
        return str(data.get(name, "")).strip()
    except (OSError, json.JSONDecodeError):
        return ""


def _write_saved_token(name: str, token: str) -> None:
    RAVI_TOKENS_PATH.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, str] = {}
    if RAVI_TOKENS_PATH.is_file():
        try:
            data = json.loads(RAVI_TOKENS_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
    if token:
        data[name] = token
    else:
        data.pop(name, None)
    RAVI_TOKENS_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def get_github_token() -> str:
    """Return a GitHub token from saved RAVI tokens, `gh`, or Git Credential Manager."""
    saved = _read_saved_token("github")
    if saved:
        return saved
    if shutil.which("gh"):
        res = subprocess.run(
            ["gh", "auth", "token"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    if shutil.which("git"):
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
        try:
            res = subprocess.run(
                ["git", "credential", "fill"],
                input="protocol=https\nhost=github.com\n\n",
                env=env,
                check=False,
                capture_output=True,
                text=True,
                timeout=3,
            )
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    if line.startswith("password="):
                        pw = line.split("=", 1)[1].strip()
                        if pw:
                            return pw
        except (subprocess.TimeoutExpired, OSError):
            pass
    return ""


def list_github_repos(limit: int = 30, query: str = "") -> str:
    """List or search repositories for the authenticated GitHub user."""
    token = get_github_token()
    if not token:
        return "GitHub is not connected. Click Authorize on GitHub in MCP & Connectors."
    req = urllib.request.Request(
        f"https://api.github.com/user/repos?sort=updated&per_page={limit}&affiliation=owner,collaborator,organization_member",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "ravi-ai",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            repos = json.loads(resp.read().decode("utf-8"))
        if query.strip():
            needle = query.strip().lower()
            repos = [
                r
                for r in repos
                if needle in str(r.get("full_name", "")).lower()
                or needle in str(r.get("name", "")).lower()
            ]
        if not repos:
            return f"No repositories found matching '{query}'." if query else "No repositories found."
        return "\n".join(
            f"- {r.get('full_name')} ({'private' if r.get('private') else 'public'}) — {r.get('html_url')}"
            for r in repos
        )
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return f"GitHub API error: {exc}"


def _check_github_auth(config: RaviConfig) -> tuple[bool, str]:
    token = get_github_token()
    if token:
        req = urllib.request.Request(
            "https://api.github.com/user",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "ravi-ai",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=4) as resp:
                user = json.loads(resp.read().decode("utf-8"))
                login = user.get("login", "authenticated")
                return True, f"Signed in as @{login}"
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            return True, "GitHub token saved (offline)"
    return False, ""


def list_firebase_projects() -> str:
    """List Firebase projects using the local Firebase CLI if available."""
    cmd = None
    if shutil.which("firebase"):
        cmd = ["firebase", "projects:list", "--json"]
    elif shutil.which("npx"):
        cmd = ["npx", "-y", "firebase-tools", "projects:list", "--json"]
    if cmd is None:
        return "Firebase CLI not installed. Install Node.js / firebase-tools first."
    res = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=20)
    if res.returncode != 0:
        return f"Firebase CLI error: {(res.stderr or res.stdout).strip()[:500]}"
    try:
        data = json.loads(res.stdout)
        results = data.get("result", []) if isinstance(data, dict) else []
        if not results:
            return "No Firebase projects found."
        return "\n".join(
            f"- {p.get('projectId')} ({p.get('displayName', '')})" for p in results
        )
    except json.JSONDecodeError:
        return res.stdout.strip()[:1000]


def _check_firebase_auth() -> tuple[bool, str]:
    if FIREBASE_CONFIG_PATH.is_file():
        try:
            data = json.loads(FIREBASE_CONFIG_PATH.read_text(encoding="utf-8"))
            user = data.get("user") or {}
            email = user.get("email")
            if email:
                return True, f"Signed in as {email}"
            if data.get("tokens"):
                return True, "Firebase CLI authenticated"
        except (OSError, json.JSONDecodeError):
            pass
    return False, ""


def _check_huggingface_auth() -> tuple[bool, str]:
    if HF_TOKEN_PATH.is_file():
        token = HF_TOKEN_PATH.read_text(encoding="utf-8").strip()
        if token:
            return True, "Hugging Face token saved"
    return False, ""


def get_connector_auth(name: str, config: RaviConfig) -> tuple[bool, str]:
    """Return real (authenticated, account_summary) for a connector."""
    if name == "github":
        return _check_github_auth(config)
    if name == "firebase-mcp":
        return _check_firebase_auth()
    if name == "huggingface":
        return _check_huggingface_auth()
    return False, ""


def list_connectors(config: RaviConfig) -> list[ConnectorInfo]:
    """Return status info and RAVI-authorized state for all connectors."""
    items: list[ConnectorInfo] = []
    for name, desc in SUPPORTED_CONNECTORS.items():
        has_creds, account = get_connector_auth(name, config)
        connected = bool(config.connectors.get(name, False)) and has_creds
        items.append(
            ConnectorInfo(
                name=name,
                enabled=connected,
                authenticated=connected,
                account=account if connected else "",
                description=desc,
                cli_available=_check_cli_available(name),
            )
        )
    return items


def set_connector(config: RaviConfig, name: str, enabled: bool) -> None:
    """Enable or disable a supported connector in-place."""
    normalized = name.strip().lower()
    if normalized not in SUPPORTED_CONNECTORS:
        supported = ", ".join(SUPPORTED_CONNECTORS)
        raise ValueError(f"Unknown connector '{name}'. Choose from: {supported}")
    config.connectors[normalized] = enabled


def start_connector_auth(name: str, config: RaviConfig | None = None) -> dict[str, Any]:
    """Launch a beginner-friendly interactive authorization flow for a connector."""
    normalized = name.strip().lower()
    if config is not None:
        has_creds, account = get_connector_auth(normalized, config)
        if has_creds:
            config.connectors[normalized] = True
            return {
                "ok": True,
                "mode": "connected",
                "message": f"Connected ({account}).",
            }

    if normalized == "github":
        if shutil.which("gh"):
            subprocess.Popen(
                ["cmd", "/c", "start", "cmd", "/k", "gh auth login --web -p https"],
                shell=False,
            )
            return {
                "ok": True,
                "mode": "terminal_browser",
                "message": "Opened GitHub login window. Complete browser sign-in, then click Refresh (↻).",
            }
        webbrowser.open("https://github.com/settings/tokens/new?scopes=repo,workflow")
        return {
            "ok": True,
            "mode": "token_prompt",
            "message": "GitHub CLI (gh) not found. Opened GitHub token page in your browser — paste the token below or install gh.",
        }

    if normalized == "firebase-mcp":
        if shutil.which("firebase"):
            subprocess.Popen(
                ["cmd", "/c", "start", "cmd", "/k", "firebase login"],
                shell=False,
            )
            return {
                "ok": True,
                "mode": "terminal_browser",
                "message": "Opened Firebase login window. Sign in with Google, then click Refresh (↻).",
            }
        if shutil.which("npx"):
            subprocess.Popen(
                ["cmd", "/c", "start", "cmd", "/k", "npx -y firebase-tools login"],
                shell=False,
            )
            return {
                "ok": True,
                "mode": "terminal_browser",
                "message": "Running Firebase login via npx. Sign in with Google, then click Refresh (↻).",
            }
        webbrowser.open("https://firebase.google.com/docs/cli")
        return {
            "ok": False,
            "mode": "install_needed",
            "message": "Firebase CLI / Node.js (npx) not installed. Opened Firebase CLI setup page.",
        }

    if normalized == "huggingface":
        webbrowser.open("https://huggingface.co/settings/tokens")
        return {
            "ok": True,
            "mode": "token_prompt",
            "message": "Opened Hugging Face tokens page. Paste your Read/Write token below to connect.",
        }

    return {"ok": False, "mode": "error", "message": f"Unknown connector: {name}"}


def save_connector_token(config: RaviConfig, name: str, token: str) -> dict[str, Any]:
    """Save a user-provided token for Hugging Face or GitHub."""
    clean = token.strip()
    if not clean:
        return {"ok": False, "error": "Token cannot be empty."}

    normalized = name.strip().lower()
    if normalized == "huggingface":
        HF_TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
        HF_TOKEN_PATH.write_text(clean, encoding="utf-8")
        config.connectors["huggingface"] = True
        return {"ok": True}

    if normalized == "github":
        _write_saved_token("github", clean)
        if shutil.which("gh"):
            subprocess.run(
                ["gh", "auth", "login", "--with-token"],
                input=clean + "\n",
                check=False,
                capture_output=True,
                text=True,
                timeout=15,
            )
        config.connectors["github"] = True
        config.connectors["github_token"] = True
        return {"ok": True}

    return {"ok": False, "error": f"Token login not supported for {name}."}


def disconnect_connector(config: RaviConfig, name: str) -> dict[str, Any]:
    """Sign out / clear saved local token for a connector."""
    normalized = name.strip().lower()
    if normalized == "huggingface" and HF_TOKEN_PATH.is_file():
        HF_TOKEN_PATH.unlink()
    if normalized == "github":
        _write_saved_token("github", "")
        config.connectors.pop("github_token", None)
        if shutil.which("gh"):
            subprocess.run(["gh", "auth", "logout", "-h", "github.com"], check=False, input="Y\n", text=True, capture_output=True, timeout=10)
    if normalized == "firebase-mcp" and shutil.which("firebase"):
        subprocess.run(["firebase", "logout"], check=False, capture_output=True, text=True, timeout=10)
    config.connectors[normalized] = False
    return {"ok": True}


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
