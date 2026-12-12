"""Tests for RAVI v2 JARVIS brain, Local RAG memory, Desktop Actions, and HUD API."""

import threading
from pathlib import Path

from ravi.actions.desktop import get_system_telemetry
from ravi.core.jarvis import parse_tool_call, run_jarvis_turn
from ravi.hud.app import UI_INDEX, JarvisHUDAPI
from ravi.memory.rag import MemoryRAGStore


class FakeOllama:
    """Deterministic fake Ollama client for unit tests."""

    def __init__(self, turns: list[tuple[str, list]]) -> None:
        self._turns = iter(turns)
        self.seen_messages: list[list[dict]] = []

    def chat_turn(self, model: str, messages: list[dict], tools=None):
        self.seen_messages.append(messages)
        return next(self._turns)


def test_memory_rag_teach_index_and_search(tmp_path: Path) -> None:
    store = MemoryRAGStore(db_path=tmp_path / "memory.db")
    store.teach("my portfolio", "https://aditya.dev")

    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "notes.md").write_text("RAVI v2 runs on RTX 4050 with local RAG.", encoding="utf-8")

    summary = store.index_folder(docs)
    assert summary["files"] == 1
    assert summary["chunks"] == 1
    assert store.stats() == {"qa_count": 1, "chunk_count": 1}

    hits = store.search("RTX 4050 local RAG")
    assert any("notes.md" in h.source for h in hits)


def test_run_jarvis_turn_injects_rag_and_cancels(tmp_path: Path) -> None:
    store = MemoryRAGStore(db_path=tmp_path / "memory.db")
    store.teach("favorite editor", "VS Code")

    fake = FakeOllama([("Your favorite editor is VS Code.", [])])
    reply = run_jarvis_turn(
        client=fake,  # type: ignore[arg-type]
        memory=store,
        prompt="what is my favorite editor",
    )
    assert "VS Code" in reply
    assert "VS Code" in fake.seen_messages[0][-1]["content"]

    cancel = threading.Event()
    cancel.set()
    stopped = run_jarvis_turn(
        client=fake,  # type: ignore[arg-type]
        memory=store,
        prompt="hello",
        cancel_event=cancel,
    )
    assert stopped == "Stopped by user."


def test_parse_tool_call_handles_fenced_and_raw() -> None:
    assert parse_tool_call('```tool\n{"tool": "screenshot", "args": {}}\n```') == (
        "screenshot",
        {},
    )
    assert parse_tool_call('{"name": "open_app", "arguments": {"target": "chrome"}}') == (
        "open_app",
        {"target": "chrome"},
    )


def test_hud_assets_and_api(tmp_path: Path) -> None:
    assert UI_INDEX.is_file()
    assert (UI_INDEX.parent / "style.css").is_file()
    assert (UI_INDEX.parent / "app.js").is_file()

    store = MemoryRAGStore(db_path=tmp_path / "memory.db")
    api = JarvisHUDAPI(memory=store)
    assert api.teach("creator", "Aditya")["ok"] is True
    assert api.set_model("qwen2.5-coder:3b")["selected_model"] == "qwen2.5-coder:3b"
    assert api.set_voice(True)["voice_enabled"] is True
    stats = get_system_telemetry()
    assert "cpu_percent" in stats and "gpu_name" in stats
