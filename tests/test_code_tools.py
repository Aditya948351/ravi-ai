"""Tests for RAVI Code workspace inspection helpers."""

from pathlib import Path

from ravi.code.tools import list_project_files, read_file_snippet, search_text


def test_list_project_files_ignores_hidden_dirs(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("print('hi')\n", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")

    files = list_project_files(tmp_path)
    assert files == ["src/app.py"]


def test_read_file_snippet_line_numbers(tmp_path: Path) -> None:
    target = tmp_path / "sample.py"
    target.write_text("a\nb\nc\nd\n", encoding="utf-8")

    snippet = read_file_snippet(target, start_line=2, end_line=3)
    assert snippet == "2: b\n3: c"


def test_search_text_finds_matches(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text("def hello_ravi():\n    return 42\n", encoding="utf-8")

    matches = search_text(tmp_path, "HELLO_RAVI")
    assert matches == [("main.py", 1, "def hello_ravi():")]
