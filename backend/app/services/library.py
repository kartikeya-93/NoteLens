"""Local storage for cleaned scans and their transcripts."""

from contextlib import closing
from pathlib import Path
import sqlite3
from uuid import UUID


class Library:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS pages (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    transcript TEXT NOT NULL,
                    png BLOB NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)

    def save(self, page_id: UUID, title: str, transcript: str, png: bytes) -> None:
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("""
                INSERT INTO pages (id, title, transcript, png, updated_at)
                VALUES (?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                ON CONFLICT(id) DO UPDATE SET title=excluded.title,
                    transcript=excluded.transcript, png=excluded.png, updated_at=excluded.updated_at
            """, (str(page_id), title, transcript, png))

    def search(self, query: str) -> list[dict[str, str]]:
        with closing(sqlite3.connect(self.path)) as connection:
            connection.row_factory = sqlite3.Row
            connection.create_function("casefold", 1, str.casefold, deterministic=True)
            rows = connection.execute("""
                SELECT id, title, transcript, updated_at FROM pages
                WHERE instr(casefold(title), ?) > 0 OR instr(casefold(transcript), ?) > 0
                ORDER BY updated_at DESC, rowid DESC
            """, (query.casefold(), query.casefold()))
            return [dict(row) for row in rows]

    def image(self, page_id: UUID) -> bytes | None:
        with closing(sqlite3.connect(self.path)) as connection:
            row = connection.execute("SELECT png FROM pages WHERE id = ?", (str(page_id),)).fetchone()
            return None if row is None else row[0]
