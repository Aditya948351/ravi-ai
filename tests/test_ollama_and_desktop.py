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


def test_desktop_api_editor_and_mcp_crud(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("ravi.desktop.app.save_config", lambda cfg: tmp_path / "cfg.json")
    api = DesktopAPI(workspace=tmp_path, config=RaviConfig())

    saved = api.save_file("src/page.html", "<h1>Hello</h1>\n")
    assert saved["ok"] is True

    raw = api.read_raw_file("src/page.html")
    assert raw["ok"] is True
    assert raw["content"] == "<h1>Hello</h1>\n"

    hits = api.search_files("Hello")
    assert hits["matches"] == [{"path": "src/page.html", "line": 1, "text": "<h1>Hello</h1>"}]

    assert api.toggle_connector("github", True)["ok"] is True
    added = api.add_mcp_server("github", "stdio", "npx", "-y @modelcontextprotocol/server-github")
    assert added["ok"] is True
    assert len(api.get_state()["mcp_servers"]) == 1
    assert api.toggle_mcp_server("github", False)["ok"] is True
    assert api.remove_mcp_server("github")["ok"] is True
    assert api.get_state()["mcp_servers"] == []


def test_desktop_api_live_status_and_chat_history(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("ravi.desktop.app.check_internet_online", lambda: False)
    api = DesktopAPI(workspace=tmp_path, config=RaviConfig())
    live = api.get_live_status()
    assert live["internet_online"] is False
    assert "ollama" in live

    out = execute_coding_tool(tmp_path, "github_list_repos", {})
    assert isinstance(out, str)


def test_desktop_api_create_folder_and_recent_workspaces(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("ravi.desktop.app.save_config", lambda cfg: tmp_path / "cfg.json")
    proj_a = tmp_path / "proj_a"
    proj_b = tmp_path / "proj_b"
    proj_a.mkdir()
    proj_b.mkdir()

    api = DesktopAPI(workspace=proj_a, config=RaviConfig())
    assert api.create_folder("src/components")["ok"] is True
    assert (proj_a / "src" / "components").is_dir()
    assert "src/components" in api.get_state()["folders"]

    switched = api.switch_workspace(str(proj_b))
    assert switched["ok"] is True
    assert str(proj_b.resolve()) in api.get_state()["recent_workspaces"]

    api.set_model("qwen2.5-coder:3b")
    assert api.get_state()["selected_model"] == "qwen2.5-coder:3b"
    api.switch_workspace(str(proj_a))
    assert api.get_state()["selected_model"] == "qwen2.5-coder:7b"
    api.switch_workspace(str(proj_b))
    assert api.get_state()["selected_model"] == "qwen2.5-coder:3b"


def test_run_coding_agent_stops_on_cancel_and_repeated_tool(tmp_path: Path) -> None:
    import threading

    ev = threading.Event()
    ev.set()
    fake = FakeOllamaClient(["unused"])
    out = run_coding_agent(
        client=fake,  # type: ignore[arg-type]
        model="qwen2.5-coder:3b",
        workspace=tmp_path,
        prompt="hi",
        cancel_event=ev,
    )
    assert out == "Stopped by user."

    repeat_fake = FakeOllamaClient(
        [
            '```tool\n{"tool": "list_files", "args": {}}\n```',
            '```tool\n{"tool": "list_files", "args": {}}\n```',
        ]
    )
    rep_out = run_coding_agent(
        client=repeat_fake,  # type: ignore[arg-type]
        model="qwen2.5-coder:3b",
        workspace=tmp_path,
        prompt="loop",
    )
    assert "Stopped repeated tool call" in rep_out


def test_cloud_fallback_to_local_and_full_pc_access(tmp_path: Path, monkeypatch) -> None:
    from ravi.core.cloud import CloudCreditExhaustedError, race_chat_turns, resolve_user_path

    class ExhaustedCloud:
        def chat_turn(self, **kwargs):
            raise CloudCreditExhaustedError("HTTP 402")

    class LocalOK:
        def chat_turn(self, **kwargs):
            return "Handled locally after credit exhaustion.", []

    reply = run_coding_agent(
        client=LocalOK(),  # type: ignore[arg-type]
        model="qwen2.5-coder:3b",
        workspace=tmp_path,
        prompt="fix bug",
        cloud_client=ExhaustedCloud(),  # type: ignore[arg-type]
        cloud_model="sarvam-m",
        routing_mode="cloud_fallback",
    )
    assert reply == "Handled locally after credit exhaustion."

    winner, r_content, _ = race_chat_turns(
        lambda: ("local-win", []),
        lambda: (_ for _ in ()).throw(RuntimeError("slow/offline")),
    )
    assert winner == "local"
    assert r_content == "local-win"

    outside = tmp_path.parent / "outside.txt"
    assert resolve_user_path(tmp_path, str(outside), full_pc_access=True) == outside.resolve()
