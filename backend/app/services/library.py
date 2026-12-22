"""Local storage for cleaned scans and their transcripts."""

from collections.abc import Generator
from contextlib import closing
from datetime import datetime
from io import BytesIO
from pathlib import Path
import sqlite3
from uuid import UUID

from PIL import Image

from backend.app.pipeline.images import MAX_UPLOAD_BYTES, PHOTO_FORMATS, validate_image
from backend.app.services.revision_topics import IMAGE_CARD_BACKUP, initialize_topics, read_topic_backup, restore_topic_backup


NEXT_UPDATE = """
    max(
        strftime('%Y-%m-%dT%H:%M:%fZ', 'now'),
        strftime('%Y-%m-%dT%H:%M:%fZ', pages.updated_at, '+0.001 seconds')
    )
"""
BACKUP_REQUIRED_COLUMNS = ("id", "title", "transcript", "png", "updated_at")
BACKUP_OPTIONAL_COLUMNS = {
    "subject": "''", "tags": "''", "original": "NULL", "original_format": "''", "appearance": "'clean'",
}


class InvalidBackup(ValueError):
    """The uploaded file does not contain a readable NoteLens library."""


def validate_backup_page(page: sqlite3.Row) -> None:
    # Tag normalization can add a space after each comma in the 400-character input.
    for name, limit in (("id", 36), ("title", 160), ("subject", 100), ("tags", 600),
                        ("transcript", 100_000), ("updated_at", 40), ("original_format", 4)):
        if not isinstance(page[name], str) or len(page[name]) > limit:
            raise ValueError("Invalid page metadata")
    if str(UUID(page["id"])) != page["id"] or not page["title"].strip():
        raise ValueError("Invalid page identity")
    datetime.fromisoformat(page["updated_at"])
    if page["appearance"] not in ("clean", "color", "original"):
        raise ValueError("Invalid scan appearance")

    scan = page["png"]
    if not isinstance(scan, bytes) or not 0 < len(scan) <= MAX_UPLOAD_BYTES:
        raise ValueError("Invalid scan size")
    validate_image(BytesIO(scan), ("PNG",))

    original, image_format = page["original"], page["original_format"]
    if original is None and not image_format:
        return
    if (not isinstance(original, bytes) or not 0 < len(original) <= MAX_UPLOAD_BYTES
            or image_format not in PHOTO_FORMATS):
        raise ValueError("Invalid original photo")
    validate_image(BytesIO(original), (image_format,), decode=True)


def normalized_tags(tags: str | None) -> str | None:
    if tags is None:
        return None
    labels = {}
    for value in tags.split(","):
        label = " ".join(value.split())
        if label:
            labels.setdefault(label.casefold(), label)
    return ", ".join(labels.values())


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
                    tags TEXT NOT NULL DEFAULT '',
                    transcript TEXT NOT NULL,
                    png BLOB NOT NULL,
                    original BLOB,
                    original_format TEXT NOT NULL DEFAULT '',
                    appearance TEXT NOT NULL DEFAULT 'clean',
                    updated_at TEXT NOT NULL
                )
            """)
            columns = {row[1] for row in connection.execute("PRAGMA table_info(pages)")}
            if "subject" not in columns:
                connection.execute("ALTER TABLE pages ADD COLUMN subject TEXT NOT NULL DEFAULT ''")
            if "tags" not in columns:
                connection.execute("ALTER TABLE pages ADD COLUMN tags TEXT NOT NULL DEFAULT ''")
            if "original" not in columns:
                connection.execute("ALTER TABLE pages ADD COLUMN original BLOB")
            if "original_format" not in columns:
                connection.execute("ALTER TABLE pages ADD COLUMN original_format TEXT NOT NULL DEFAULT ''")
            if "appearance" not in columns:
                connection.execute("ALTER TABLE pages ADD COLUMN appearance TEXT NOT NULL DEFAULT 'clean'")
            initialize_topics(connection)

    def save(
        self, page_id: UUID, title: str, transcript: str, png: bytes,
        subject: str = "", original: tuple[bytes, str] | None = None, *, tags: str | None = None,
        appearance: str | None = None,
    ) -> None:
        original_bytes, original_format = original if original is not None else (None, "")
        tags = normalized_tags(tags)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(f"""
                INSERT INTO pages (id, title, subject, transcript, png, original, original_format, tags, appearance, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, coalesce(?, ''), coalesce(?, 'clean'), strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                ON CONFLICT(id) DO UPDATE SET title=excluded.title,
                    subject=excluded.subject, transcript=excluded.transcript,
                    png=excluded.png, updated_at={NEXT_UPDATE},
                    original=coalesce(excluded.original, pages.original),
                    original_format=coalesce(nullif(excluded.original_format, ''), pages.original_format),
                    tags=coalesce(?, pages.tags), appearance=coalesce(?, pages.appearance)
            """, (str(page_id), title, subject, transcript, png, original_bytes, original_format, tags, appearance, tags, appearance))

    def update(self, page_id: UUID, title: str, subject: str, transcript: str, *, tags: str | None = None) -> bool:
        with closing(sqlite3.connect(self.path)) as connection, connection:
            result = connection.execute(f"""
                UPDATE pages SET title=?, subject=?, transcript=?, tags=coalesce(?, tags),
                    updated_at={NEXT_UPDATE}
                WHERE id=?
            """, (title, subject, transcript, normalized_tags(tags), str(page_id)))
            return result.rowcount == 1

    def subjects(self) -> list[str]:
        with closing(sqlite3.connect(self.path)) as connection:
            rows = connection.execute("SELECT DISTINCT subject FROM pages WHERE subject <> '' ORDER BY subject")
            subjects = {subject.casefold(): subject for subject, in rows}
            return [subjects[key] for key in sorted(subjects)]

    def tags(self) -> list[str]:
        with closing(sqlite3.connect(self.path)) as connection:
            rows = connection.execute("SELECT DISTINCT tags FROM pages WHERE tags <> '' ORDER BY tags")
            labels = {label.casefold(): label for tags, in rows for label in tags.split(", ")}
            return [labels[key] for key in sorted(labels)]

    def search(self, query: str, subject: str = "", tag: str = "") -> list[dict[str, str]]:
        return [
            dict(row)
            for row in self._matching_rows("id, title, subject, transcript, tags, original_format, updated_at", query, subject, tag)
        ]

    def matching_pdf_pages(self, query: str, subject: str, tag: str = "") -> Generator[tuple[bytes, str], None, None]:
        for row in self._matching_rows("png, transcript", query, subject, tag):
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

    def _matching_rows(self, columns: str, query: str, subject: str, tag: str) -> Generator[sqlite3.Row, None, None]:
        if "," in tag:
            return
        query = query.casefold()
        tag = " ".join(tag.casefold().split())
        with closing(sqlite3.connect(self.path)) as connection:
            connection.row_factory = sqlite3.Row
            connection.create_function("casefold", 1, str.casefold, deterministic=True)
            # Only the fixed column lists above are substituted into this statement.
            yield from connection.execute(f"""
                SELECT {columns} FROM pages
                WHERE (? = '' OR casefold(subject) = ?)
                  AND (? = '' OR instr(', ' || casefold(tags) || ', ', ', ' || ? || ', ') > 0)
                  AND (instr(casefold(title), ?) > 0 OR instr(casefold(transcript), ?) > 0 OR instr(casefold(tags), ?) > 0)
                ORDER BY updated_at DESC, rowid DESC
            """, (subject, subject.casefold(), tag, tag, query, query, query))

    def image(self, page_id: UUID) -> bytes | None:
        with closing(sqlite3.connect(self.path)) as connection:
            row = connection.execute("SELECT png FROM pages WHERE id = ?", (str(page_id),)).fetchone()
            return None if row is None else row[0]

    def image_revision(self, page_id: UUID) -> tuple[bytes, str] | None:
        with closing(sqlite3.connect(self.path)) as connection:
            return connection.execute(
                "SELECT png, updated_at FROM pages WHERE id=?", (str(page_id),),
            ).fetchone()

    def unread_pages(self) -> list[str]:
        with closing(sqlite3.connect(self.path)) as connection:
            connection.create_function("has_text", 1, lambda text: bool(text.strip()), deterministic=True)
            return [page_id for page_id, in connection.execute(
                "SELECT id FROM pages WHERE NOT has_text(transcript) ORDER BY updated_at DESC, rowid DESC",
            )]

    def write_missing_transcript(self, page_id: UUID, revision: str, text: str) -> bool:
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.create_function("has_text", 1, lambda value: bool(value.strip()), deterministic=True)
            return connection.execute(f"""
                UPDATE pages SET transcript=?, updated_at={NEXT_UPDATE}
                WHERE id=? AND updated_at=? AND NOT has_text(transcript)
            """, (text, str(page_id), revision)).rowcount == 1

    def page(self, page_id: UUID) -> dict[str, str] | None:
        with closing(sqlite3.connect(self.path)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute("""
                SELECT id, title, subject, transcript, tags, original_format, updated_at, appearance
                FROM pages WHERE id = ?
            """, (str(page_id),)).fetchone()
            return None if row is None else dict(row)

    def replace_scan(
        self, page_id: UUID, title: str, subject: str, transcript: str, png: bytes, updated_at: str,
        *, tags: str | None = None, appearance: str | None = None,
    ) -> str | None:
        with closing(sqlite3.connect(self.path)) as connection, connection:
            result = connection.execute(f"""
                UPDATE pages SET title=?, subject=?, transcript=?, png=?, tags=coalesce(?, tags),
                    appearance=coalesce(?, appearance), updated_at={NEXT_UPDATE}
                WHERE id=? AND updated_at=?
                RETURNING updated_at
            """, (title, subject, transcript, png, normalized_tags(tags), appearance, str(page_id), updated_at)).fetchone()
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

    def restore(self, backup: Path) -> tuple[int, int]:
        """Add missing pages from a validated snapshot in one transaction."""
        uri = f"{backup.resolve().as_uri()}?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as source:
            source.row_factory = sqlite3.Row
            source.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 2 * MAX_UPLOAD_BYTES + 1024 * 1024)
            try:
                source.execute("PRAGMA trusted_schema=OFF")
                table = source.execute("PRAGMA main.table_list('pages')").fetchone()
                if table is None or table["type"] != "table":
                    raise ValueError("Missing pages table")
                present = {row["name"] for row in source.execute("PRAGMA main.table_info(pages)")}
                if not set(BACKUP_REQUIRED_COLUMNS).issubset(present):
                    raise ValueError("Missing page columns")
                if source.execute("PRAGMA main.quick_check(1)").fetchone()[0] != "ok":
                    raise ValueError("Damaged backup")

                # Older backups do not include all optional fields. The projection
                # uses only known columns and fixed defaults.
                projection = ", ".join([
                    *BACKUP_REQUIRED_COLUMNS,
                    *(name if name in present else f"{value} AS {name}"
                      for name, value in BACKUP_OPTIONAL_COLUMNS.items()),
                ])
                select = f"SELECT {projection} FROM pages ORDER BY rowid"
                total = 0
                for page in source.execute(select):
                    validate_backup_page(page)
                    total += 1
                topics, passages, has_image_cards = read_topic_backup(source)
            except (sqlite3.Error, AttributeError, TypeError, ValueError, OSError, SyntaxError, Image.DecompressionBombError) as error:
                raise InvalidBackup("Choose a readable NoteLens library backup file.") from error

            # Scan and validate the entire snapshot before taking a write lock.
            # Existing page IDs always keep their current content and revision.
            with closing(sqlite3.connect(self.path)) as destination, destination:
                destination.execute("PRAGMA foreign_keys=ON")
                added = destination.executemany("""
                    INSERT INTO pages (id, title, transcript, png, updated_at, subject, tags, original, original_format, appearance)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO NOTHING
                """, source.execute(select)).rowcount
                cards = source.execute(IMAGE_CARD_BACKUP) if has_image_cards else ()
                restore_topic_backup(destination, topics, passages, cards)
            return added, total - added

    def remove(self, page_id: UUID) -> bool:
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("PRAGMA foreign_keys=ON")
            result = connection.execute("DELETE FROM pages WHERE id = ?", (str(page_id),))
            return result.rowcount == 1
