"""Command-line interface for RAVI."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ravi import __version__
from ravi.config import PRESET_MODELS, RaviConfig, load_config, save_config
from ravi.connectors.registry import list_connectors, set_connector
from ravi.core.engine import LocalEngine, runtime_capabilities
from ravi.core.ollama import OllamaClient, ensure_ollama_running, run_coding_agent

SUBCOMMANDS = {"status", "model", "connect", "app"}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ravi",
        description="RAVI — Local-first Personal Intelligence System (zero API keys)",
    )
    parser.add_argument("--version", action="version", version=f"ravi {__version__}")

    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser("status", help="Show local runtime, model, and connector status")
    subparsers.add_parser("app", help="Launch the RAVI Desktop App (HTML/CSS/JS + pywebview)")

    model_parser = subparsers.add_parser("model", help="Manage offline Hugging Face GGUF models")
    model_sub = model_parser.add_subparsers(dest="model_action", required=True)
    model_sub.add_parser("list", help="List recommended zero-cost GGUF presets")
    select_p = model_sub.add_parser("select", help="Select a preset or Hugging Face GGUF repo")
    select_p.add_argument("target", help="Preset name or Hugging Face repo ID")
    select_p.add_argument("--file", dest="filename", help="GGUF filename for custom repo IDs")
    model_sub.add_parser("pull", help="Download the selected GGUF model from Hugging Face")

    connect_parser = subparsers.add_parser(
        "connect", help="Enable or disable optional connectors (github, firebase-mcp, huggingface)"
    )
    connect_parser.add_argument("name", help="Connector name")
    connect_parser.add_argument(
        "--disable", action="store_true", help="Disable instead of enabling"
    )

    return parser


def _cmd_status(config: RaviConfig) -> int:
    engine = LocalEngine(config)
    caps = runtime_capabilities()

    print(f"RAVI v{__version__} — Personal Intelligence System (Local-First)")
    print(f"Model Repo   : {config.model_repo}")
    print(f"Model File   : {config.model_file}")
    print(f"Downloaded   : {'yes' if engine.is_model_downloaded() else 'no (run: ravi model pull)'}")
    missing_local = 'missing (pip install -e ".[local]")'
    print(f"HF Hub       : {'installed' if caps['huggingface_hub'] else missing_local}")
    print(f"llama.cpp    : {'installed' if caps['llama_cpp'] else missing_local}")
    print("\nConnectors:")
    for item in list_connectors(config):
        state = "enabled" if item.enabled else "disabled"
        print(f"  - {item.name:<13} [{state}] {item.description}")
    return 0


def _cmd_model(args: argparse.Namespace, config: RaviConfig) -> int:
    if args.model_action == "list":
        print("Recommended Offline Coding Models (Zero API Keys):")
        for name, info in PRESET_MODELS.items():
            active = " (active)" if info["repo"] == config.model_repo else ""
            print(f"  - {name}{active}")
            print(f"    repo: {info['repo']} | file: {info['file']}")
            print(f"    note: {info['vram']}")
        return 0

    if args.model_action == "select":
        if args.target in PRESET_MODELS:
            preset = PRESET_MODELS[args.target]
            config.model_repo = preset["repo"]
            config.model_file = preset["file"]
        else:
            if not args.filename:
                print("Error: --file <gguf_filename> is required for custom Hugging Face repos.")
                return 2
            config.model_repo = args.target
            config.model_file = args.filename
        saved = save_config(config)
        print(f"Selected {config.model_repo} ({config.model_file}) -> saved to {saved}")
        return 0

    if args.model_action == "pull":
        engine = LocalEngine(config)
        try:
            path = engine.pull_model()
        except RuntimeError as exc:
            print(f"Error: {exc}")
            return 1
        print(f"Downloaded model to {path}")
        return 0

    return 2


def _cmd_connect(args: argparse.Namespace, config: RaviConfig) -> int:
    try:
        set_connector(config, args.name, enabled=not args.disable)
    except ValueError as exc:
        print(f"Error: {exc}")
        return 2
    saved = save_config(config)
    state = "disabled" if args.disable else "enabled"
    print(f"Connector '{args.name.lower()}' {state} -> saved to {saved}")
    return 0


def _cmd_prompt(prompt_words: list[str], config: RaviConfig) -> int:
    prompt = " ".join(prompt_words).strip()
    if not prompt:
        _build_parser().print_help()
        return 0

    ollama = OllamaClient(base_url=config.ollama_url)
    ensure_ollama_running(ollama, project_root=Path.cwd())
    ollama_status = ollama.status()
    if ollama_status.running:
        def _log(kind: str, msg: str) -> None:
            print(f"[{kind}] {msg}")

        reply = run_coding_agent(
            client=ollama,
            model=config.ollama_model,
            workspace=Path.cwd(),
            prompt=prompt,
            on_event=_log,
        )
        print(f"\n{reply}")
        return 0

    engine = LocalEngine(config)
    try:
        reply = engine.generate(prompt=prompt)
    except (RuntimeError, FileNotFoundError) as exc:
        print(
            "[RAVI Offline Setup Required]\n"
            f"1. Start Ollama with Qwen: ollama run {config.ollama_model}\n"
            f"   (or install local llama.cpp: {exc})"
        )
        return 1

    print(reply)
    return 0


def _cmd_app(config: RaviConfig) -> int:
    try:
        from ravi.desktop.app import launch_desktop
    except ImportError as exc:
        print(f'Desktop dependencies missing ({exc}). Run: pip install -e ".[desktop]"')
        return 1
    launch_desktop(workspace=Path.cwd(), config=config)
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for the `ravi` command."""
    args_list = list(sys.argv[1:] if argv is None else argv)
    config = load_config()

    if not args_list:
        _build_parser().print_help()
        return 0

    if args_list[0] in SUBCOMMANDS or args_list[0].startswith("-"):
        parser = _build_parser()
        parsed = parser.parse_args(args_list)
        if parsed.command == "status":
            return _cmd_status(config)
        if parsed.command == "app":
            return _cmd_app(config)
        if parsed.command == "model":
            return _cmd_model(parsed, config)
        if parsed.command == "connect":
            return _cmd_connect(parsed, config)
        parser.print_help()
        return 0

    return _cmd_prompt(args_list, config)


if __name__ == "__main__":
    raise SystemExit(main())
