"""Safe local workspace file inspection and search helpers."""

from __future__ import annotations

from pathlib import Path

IGNORED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "node_modules",
    ".pytest_cache",
    ".ruff_cache",
    ".ravi",
    "dist",
    "build",
}


def list_project_files(root: Path, max_files: int = 200) -> list[str]:
    """Return sorted relative file paths under root, skipping ignored directories."""
    files: list[str] = []
    root = root.resolve()
    for path in sorted(root.rglob("*")):
        if any(part in IGNORED_DIRS for part in path.parts):
            continue
        if path.is_file():
            files.append(path.relative_to(root).as_posix())
            if len(files) >= max_files:
                break
    return files


def read_file_snippet(path: Path, start_line: int = 1, end_line: int = 120) -> str:
    """Read an inclusive 1-based line range from a UTF-8 text file."""
    if start_line < 1:
        raise ValueError("start_line must be >= 1")
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    slice_lines = lines[start_line - 1 : end_line]
    return "\n".join(
        f"{idx}: {line}" for idx, line in enumerate(slice_lines, start=start_line)
    )


def search_text(root: Path, query: str, max_results: int = 30) -> list[tuple[str, int, str]]:
    """Case-insensitive substring search across project text files."""
    if not query:
        return []

    needle = query.lower()
    matches: list[tuple[str, int, str]] = []
    root = root.resolve()

    for rel_path in list_project_files(root, max_files=1000):
        full_path = root / rel_path
        try:
            content = full_path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue

        for line_no, line in enumerate(content.splitlines(), start=1):
            if needle in line.lower():
                matches.append((rel_path, line_no, line.strip()))
                if len(matches) >= max_results:
                    return matches
    return matches
