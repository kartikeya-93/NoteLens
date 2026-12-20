"""Local storage for cleaned scans and their transcripts."""

from collections.abc import Generator
from contextlib import closing
from pathlib import Path
import sqlite3
from uuid import UUID


NEXT_UPDATE = """
    max(
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now'),
        strftime('%Y-%m-%dT%H:%M:%fZ', pages.updated_at, '+0.001 seconds')
    )
"""


class Library:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS pages (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    subject TEXT NOT NULL DEFAULT '',
                    transcript TEXT NOT NULL,
                    png BLOB NOT NULL,
                    original BLOB,
                    original_format TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                )
            """)
            columns = {row[1] for row in connection.execute("PRAGMA table_info(pages)")}
            if "subject" not in columns:
                connection.execute("ALTER TABLE pages ADD COLUMN subject TEXT NOT NULL DEFAULT ''")
            if "original" not in columns:
                connection.execute("ALTER TABLE pages ADD COLUMN original BLOB")
            if "original_format" not in columns:
                connection.execute("ALTER TABLE pages ADD COLUMN original_format TEXT NOT NULL DEFAULT ''")

    def save(
        self, page_id: UUID, title: str, transcript: str, png: bytes,
        subject: str = "", original: tuple[bytes, str] | None = None,
    ) -> None:
        original_bytes, original_format = original if original is not None else (None, "")
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(f"""
                INSERT INTO pages (id, title, subject, transcript, png, original, original_format, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                ON CONFLICT(id) DO UPDATE SET title=excluded.title,
                    subject=excluded.subject, transcript=excluded.transcript,
                    png=excluded.png, updated_at={NEXT_UPDATE},
                    original=coalesce(excluded.original, pages.original),
                    original_format=coalesce(nullif(excluded.original_format, ''), pages.original_format)
            """, (str(page_id), title, subject, transcript, png, original_bytes, original_format))

    def update(self, page_id: UUID, title: str, subject: str, transcript: str) -> bool:
        with closing(sqlite3.connect(self.path)) as connection, connection:
            result = connection.execute(f"""
                UPDATE pages SET title=?, subject=?, transcript=?,
                    updated_at={NEXT_UPDATE}
                WHERE id=?
            """, (title, subject, transcript, str(page_id)))
            return result.rowcount == 1

    def subjects(self) -> list[str]:
        with closing(sqlite3.connect(self.path)) as connection:
            rows = connection.execute("SELECT DISTINCT subject FROM pages WHERE subject <> '' ORDER BY subject")
            subjects = {subject.casefold(): subject for subject, in rows}
            return [subjects[key] for key in sorted(subjects)]

    def search(self, query: str, subject: str = "") -> list[dict[str, str]]:
        return [
            dict(row)
            for row in self._matching_rows("id, title, subject, transcript, original_format, updated_at", query, subject)
        ]

    def matching_pdf_pages(self, query: str, subject: str) -> Generator[tuple[bytes, str], None, None]:
        for row in self._matching_rows("png, transcript", query, subject):
            yield row["png"], row["transcript"]

    def ordered_pdf_pages(
        self, page_ids: list[str], *, require_all: bool = False,
    ) -> Generator[tuple[bytes, str], None, None]:
        with closing(sqlite3.connect(self.path)) as connection:
            connection.execute("BEGIN")
            for page_id in page_ids:
                row = connection.execute("SELECT png, transcript FROM pages WHERE id=?", (page_id,)).fetchone()
                if row is None:
                    if require_all:
                        raise KeyError(page_id)
                    continue
                yield row

    def _matching_rows(self, columns: str, query: str, subject: str) -> Generator[sqlite3.Row, None, None]:
        with closing(sqlite3.connect(self.path)) as connection:
            connection.row_factory = sqlite3.Row
            connection.create_function("casefold", 1, str.casefold, deterministic=True)
            # Only the fixed column lists above are substituted into this statement.
            yield from connection.execute(f"""
                SELECT {columns} FROM pages
                WHERE (? = '' OR casefold(subject) = ?)
                  AND (instr(casefold(title), ?) > 0 OR instr(casefold(transcript), ?) > 0)
                ORDER BY updated_at DESC, rowid DESC
            """, (subject, subject.casefold(), query.casefold(), query.casefold()))

    def image(self, page_id: UUID) -> bytes | None:
        with closing(sqlite3.connect(self.path)) as connection:
            row = connection.execute("SELECT png FROM pages WHERE id = ?", (str(page_id),)).fetchone()
            return None if row is None else row[0]

    def page(self, page_id: UUID) -> dict[str, str] | None:
        with closing(sqlite3.connect(self.path)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute("""
                SELECT id, title, subject, transcript, original_format, updated_at
                FROM pages WHERE id = ?
            """, (str(page_id),)).fetchone()
            return None if row is None else dict(row)

    def replace_scan(
        self, page_id: UUID, title: str, subject: str, transcript: str, png: bytes, updated_at: str,
    ) -> str | None:
        with closing(sqlite3.connect(self.path)) as connection, connection:
            result = connection.execute(f"""
                UPDATE pages SET title=?, subject=?, transcript=?, png=?,
                    updated_at={NEXT_UPDATE}
                WHERE id=? AND updated_at=?
                RETURNING updated_at
            """, (title, subject, transcript, png, str(page_id), updated_at)).fetchone()
            return None if result is None else result[0]

    def original(self, page_id: UUID) -> tuple[bytes, str] | None:
        with closing(sqlite3.connect(self.path)) as connection:
            row = connection.execute(
                "SELECT original, original_format FROM pages WHERE id = ? AND original IS NOT NULL",
                (str(page_id),),
            ).fetchone()
            return None if row is None else (row[0], row[1])

    def backup(self, destination: Path) -> None:
        with closing(sqlite3.connect(self.path)) as source:
            with closing(sqlite3.connect(destination)) as copy:
                source.backup(copy)

    def remove(self, page_id: UUID) -> bool:
        with closing(sqlite3.connect(self.path)) as connection, connection:
            result = connection.execute("DELETE FROM pages WHERE id = ?", (str(page_id),))
            return result.rowcount == 1
