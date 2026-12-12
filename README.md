# RAVI — Personal Intelligence System

> **R A V I** — *Reasoning Assistant for Virtual Intelligence*
>
> **Your AI. Your Machine. Your Rules.**
> `LOCAL-FIRST · PRIVATE · INTELLIGENT`

RAVI is a local-first, zero-API-key personal AI designed to run **offline** on your own hardware using open-weight Hugging Face models (GGUF).

## Phase 1 Focus: Offline Coding (`RAVI Code` + `RAVI Core`)

Phase 1 focuses on a fast, accurate local coding assistant in your terminal:

```bash
ravi analyse my project and fix the failing tests
```

- **Zero external API costs:** Pulls quantized GGUF weights from Hugging Face (`Qwen/Qwen2.5-Coder-7B-Instruct-GGUF` or `3B` for 6 GB VRAM GPUs) and runs locally.
- **Modular architecture:**
  - `src/ravi/core/` — Local LLM runtime & agent loop (`RAVI Core`)
  - `src/ravi/code/` — Workspace inspection, search, and code tools (`RAVI Code`)
  - `src/ravi/shell/` — Safe test & command execution (`RAVI Shell`)
  - `src/ravi/memory/` — Local knowledge & context (`RAVI Memory`)
  - `src/ravi/connectors/` — Optional connectors for GitHub, Firebase MCP, and Hugging Face
  - `web/` — Companion web dashboard (planned for Firebase Hosting Spark free tier)

## Quickstart (Day 1)

```powershell
# 1. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install RAVI in editable mode
pip install -e ".[dev]"

# Optional: install local Hugging Face + GGUF runtime
pip install -e ".[local]"

# 3. Check status and configuration
ravi status
ravi model list
```

## License

MIT — see [LICENSE](LICENSE).
