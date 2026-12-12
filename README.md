# RAVI v2 — JARVIS System Assistant & Local RAG

> **R A V I** — *Reasoning Assistant for Virtual Intelligence*
>
> **Your AI. Your Machine. Your Rules.**

RAVI v2 is a local-first, system-level desktop assistant (inspired by JARVIS) built for your **RTX 4050** using portable Ollama (`qwen2.5-coder:3b`) and an HTML/CSS/JS HUD via `pywebview`.

## Features (Zero IoT, 100% Desktop & Local AI)
- **JARVIS HUD:** Live telemetry for CPU, RAM, RTX 4050 GPU (VRAM/temp/utilization), battery, and network status.
- **Desktop Actions:** Launch apps & specific Chrome profiles, control volume, capture screenshots, and run PowerShell commands.
- **Local RAG + Learned Memory:** Index local folders (`.txt`, `.md`, `.py`, `.json`, `.csv`) and train custom Q&A/commands in SQLite (`memory.db`).
- **Voice Output:** Built-in Windows Speech synthesis toggle for spoken JARVIS responses.

## Quickstart

```powershell
# Install in .venv (with pywebview desktop HUD)
.\.venv\Scripts\python.exe -m pip install -e ".[desktop,dev]"

# Launch the JARVIS HUD
.\.venv\Scripts\ravi.exe
```
