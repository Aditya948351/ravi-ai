"""Safe local workspace file inspection and search helpers."""

from __future__ import annotations

import os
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
    """Return sorted relative file paths under root, pruning ignored directories early."""
    files: list[str] = []
    root = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS)
        rel_dir = Path(dirpath).relative_to(root)
        for fname in sorted(filenames):
            rel = (rel_dir / fname).as_posix() if rel_dir != Path(".") else fname
            files.append(rel)
            if len(files) >= max_files:
                return files
    return files


def list_project_dirs(root: Path, max_dirs: int = 100) -> list[str]:
    """Return sorted relative directory paths under root, pruning ignored directories."""
    folders: list[str] = []
    root = root.resolve()
    for dirpath, dirnames, _ in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS)
        rel_dir = Path(dirpath).relative_to(root)
        for dname in dirnames:
            rel = (rel_dir / dname).as_posix() if rel_dir != Path(".") else dname
            folders.append(rel)
            if len(folders) >= max_dirs:
                return folders
    return folders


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
