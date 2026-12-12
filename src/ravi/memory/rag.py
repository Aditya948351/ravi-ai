"""Local SQLite memory (learned Q&A) + fast keyword/chunk RAG over user folders."""

from __future__ import annotations

import os
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DB_PATH = Path.home() / ".ravi" / "memory.db"
INDEXABLE_EXTS = {".txt", ".md", ".py", ".json", ".csv", ".html", ".css", ".js", ".ts"}
IGNORED_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "runtime", "models"}
TOKEN_RE = re.compile(r"[a-z0-9_]+")


@dataclass(frozen=True)
class RagHit:
    """Retrieved document chunk or learned memory entry."""

    source: str
    score: int
    snippet: str


class MemoryRAGStore:
    """SQLite-backed personal Q&A memory and local folder RAG index."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = (db_path or DEFAULT_DB_PATH).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS qa_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    question TEXT NOT NULL UNIQUE,
                    answer TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rag_chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    folder TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    content TEXT NOT NULL
                )
                """
            )

    def teach(self, question: str, answer: str) -> None:
        """Save or update a learned Q&A pair in SQLite memory."""
        q = question.strip()
        a = answer.strip()
        if not q or not a:
            raise ValueError("Both question and answer are required.")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO qa_memory (question, answer) VALUES (?, ?) "
                "ON CONFLICT(question) DO UPDATE SET answer = excluded.answer",
                (q, a),
            )

    def list_qa(self, limit: int = 20) -> list[tuple[str, str]]:
        """Return recently taught Q&A pairs."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT question, answer FROM qa_memory ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [(str(r[0]), str(r[1])) for r in rows]

    def index_folder(self, folder: Path, chunk_size: int = 800) -> dict[str, int]:
        """Index supported text files in `folder` into SQLite RAG chunks."""
        root = folder.resolve()
        if not root.is_dir():
            raise ValueError(f"Folder not found: {folder}")

        files_indexed = 0
        chunks_indexed = 0
        with self._connect() as conn:
            conn.execute("DELETE FROM rag_chunks WHERE folder = ?", (str(root),))
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS)
                for fname in sorted(filenames):
                    fpath = Path(dirpath) / fname
                    if fpath.suffix.lower() not in INDEXABLE_EXTS:
                        continue
                    try:
                        text = fpath.read_text(encoding="utf-8", errors="ignore").strip()
                    except OSError:
                        continue
                    if not text:
                        continue
                    files_indexed += 1
                    rel = fpath.relative_to(root).as_posix()
                    for idx in range(0, min(len(text), 40000), chunk_size):
                        chunk = text[idx : idx + chunk_size].strip()
                        if chunk:
                            conn.execute(
                                "INSERT INTO rag_chunks (folder, file_path, chunk_index, content) "
                                "VALUES (?, ?, ?, ?)",
                                (str(root), rel, idx // chunk_size, chunk),
                            )
                            chunks_indexed += 1
        return {"files": files_indexed, "chunks": chunks_indexed}

    def stats(self) -> dict[str, int]:
        """Return counts of learned Q&A entries and indexed RAG chunks."""
        with self._connect() as conn:
            qa_count = conn.execute("SELECT COUNT(*) FROM qa_memory").fetchone()[0]
            chunk_count = conn.execute("SELECT COUNT(*) FROM rag_chunks").fetchone()[0]
        return {"qa_count": int(qa_count), "chunk_count": int(chunk_count)}

    def search(self, query: str, top_k: int = 4) -> list[RagHit]:
        """Search learned Q&A and indexed RAG chunks by token overlap."""
        q_tokens = set(TOKEN_RE.findall(query.lower()))
        if not q_tokens:
            return []

        hits: list[RagHit] = []
        with self._connect() as conn:
            for q, a in conn.execute("SELECT question, answer FROM qa_memory").fetchall():
                overlap = len(q_tokens & set(TOKEN_RE.findall(f"{q} {a}".lower())))
                if overlap > 0:
                    hits.append(RagHit(source=f"memory:{q}", score=overlap + 2, snippet=a))

            for fpath, content in conn.execute(
                "SELECT file_path, content FROM rag_chunks"
            ).fetchall():
                overlap = len(q_tokens & set(TOKEN_RE.findall(content.lower())))
                if overlap > 0:
                    hits.append(RagHit(source=str(fpath), score=overlap, snippet=content[:500]))

        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:top_k]
