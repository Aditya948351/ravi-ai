"""Tests for Qwen + Ollama coding loop and DesktopAPI."""

from pathlib import Path

from ravi.config import RaviConfig
from ravi.core.ollama import (
    execute_coding_tool,
    find_local_ollama_exe,
    parse_tool_call,
    run_coding_agent,
)
from ravi.desktop.app import UI_INDEX, DesktopAPI


class FakeOllamaClient:
    """Deterministic fake Ollama client for testing the tool-calling loop."""

    def __init__(self, replies: list[str]) -> None:
        self._replies = iter(replies)

    def chat(self, model: str, messages: list[dict[str, str]]) -> str:
        return next(self._replies)


def test_parse_tool_call_extracts_json() -> None:
    reply = '```tool\n{"tool": "read_file", "args": {"path": "app.py"}}\n```'
    assert parse_tool_call(reply) == ("read_file", {"path": "app.py"})

    raw_qwen = '{"name": "write_file", "arguments": {"path": "index.html", "content": "<h1>Hi</h1>"}}'
    assert parse_tool_call(raw_qwen) == (
        "write_file",
        {"path": "index.html", "content": "<h1>Hi</h1>"},
    )

    flat = '```json\n{"tool": "write_file", "path": "a.txt", "content": "ok"}\n```'
    assert parse_tool_call(flat) == ("write_file", {"path": "a.txt", "content": "ok"})


def test_execute_coding_tool_read_and_edit(tmp_path: Path) -> None:
    target = tmp_path / "calc.py"
    target.write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")

    read_out = execute_coding_tool(tmp_path, "read_file", {"path": "calc.py"})
    assert "return a - b" in read_out

    edit_out = execute_coding_tool(
        tmp_path,
        "edit_file",
        {"path": "calc.py", "target": "return a - b", "replacement": "return a + b"},
    )
    assert edit_out == "Updated calc.py"
    assert "return a + b" in target.read_text(encoding="utf-8")


def test_run_coding_agent_executes_tool_then_replies(tmp_path: Path) -> None:
    (tmp_path / "hello.py").write_text("x = 1\n", encoding="utf-8")
    fake = FakeOllamaClient(
        [
            '```tool\n{"tool": "read_file", "args": {"path": "hello.py"}}\n```',
            "Read hello.py and verified x = 1.",
        ]
    )
    events: list[tuple[str, str]] = []
    reply = run_coding_agent(
        client=fake,  # type: ignore[arg-type]
        model="qwen2.5-coder:7b",
        workspace=tmp_path,
        prompt="Inspect hello.py",
        on_event=lambda k, m: events.append((k, m)),
    )
    assert reply == "Read hello.py and verified x = 1."
    assert any(kind == "tool" for kind, _ in events)


def test_desktop_ui_assets_exist() -> None:
    assert UI_INDEX.is_file()
    assert (UI_INDEX.parent / "style.css").is_file()
    assert (UI_INDEX.parent / "app.js").is_file()


def test_desktop_api_reads_workspace_files(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text("print('ravi')\n", encoding="utf-8")
    api = DesktopAPI(workspace=tmp_path, config=RaviConfig())
    state = api.get_state()
    assert state["files"] == ["main.py"]
    assert "print('ravi')" in api.read_file("main.py")["content"]
    assert "Access denied" in api.read_file("../outside.txt")["content"]


def test_find_local_ollama_exe_prefers_project_runtime(tmp_path: Path) -> None:
    exe = tmp_path / "runtime" / "ollama" / "ollama.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    assert find_local_ollama_exe(tmp_path) == exe


def test_execute_coding_tool_handles_aliases_and_missing_keys(tmp_path: Path) -> None:
    out = execute_coding_tool(
        tmp_path, "write_file", {"file": "index.html", "code": "<h1>Hi</h1>"}
    )
    assert out == "Wrote index.html"
    assert (tmp_path / "index.html").read_text(encoding="utf-8") == "<h1>Hi</h1>"

    err_out = execute_coding_tool(tmp_path, "write_file", {"content": "missing path"})
    assert err_out.startswith("Tool error (write_file):")
