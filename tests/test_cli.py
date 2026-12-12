"""Tests for the RAVI CLI entrypoint."""

from ravi.cli import main


def test_cli_status_succeeds(capsys) -> None:
    code = main(["status"])
    captured = capsys.readouterr()
    assert code == 0
    assert "RAVI v" in captured.out
    assert "Connectors:" in captured.out


def test_cli_model_list_succeeds(capsys) -> None:
    code = main(["model", "list"])
    captured = capsys.readouterr()
    assert code == 0
    assert "qwen2.5-coder-7b" in captured.out
    assert "qwen2.5-coder-3b" in captured.out
