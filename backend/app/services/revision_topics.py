"""Saved study topics and excerpts that retain links to their source pages."""

from contextlib import closing
import sqlite3
from pathlib import Path
from uuid import UUID, uuid4


def initialize_topics(connection: sqlite3.Connection) -> None:
    connection.execute("""
        CREATE TABLE IF NOT EXISTS revision_topics (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            subject TEXT NOT NULL,
            name_key TEXT NOT NULL,
            subject_key TEXT NOT NULL,
            UNIQUE (subject_key, name_key)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS revision_passages (
            id TEXT PRIMARY KEY,
            topic_id TEXT NOT NULL REFERENCES revision_topics(id) ON DELETE CASCADE,
            page_id TEXT NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
            excerpt TEXT NOT NULL,
            UNIQUE (topic_id, page_id, excerpt)
        )
    """)
    columns = {row[1] for row in connection.execute("PRAGMA table_info(revision_passages)")}
    if "review_state" not in columns:
        connection.execute("""
            ALTER TABLE revision_passages ADD COLUMN review_state TEXT NOT NULL DEFAULT ''
                CHECK (review_state IN ('', 'again', 'got_it'))
        """)
    connection.execute("CREATE INDEX IF NOT EXISTS revision_passages_page ON revision_passages(page_id)")


def topic_label(text: str) -> str:
    return " ".join(text.split())


class RevisionTopics:
    def __init__(self, path: Path):
        self.path = path

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def list(self) -> list[dict]:
        with closing(self.connect()) as connection:
            return [dict(row) for row in connection.execute("""
                SELECT t.id, t.name, t.subject, count(p.id) AS saved_count,
                    count(CASE WHEN p.review_state='again' THEN 1 END) AS missed_count
                FROM revision_topics t LEFT JOIN revision_passages p ON t.id = p.topic_id
                GROUP BY t.id ORDER BY t.subject_key, t.name_key
            """)]

    def create(self, name: str, subject: str) -> dict:
        with closing(self.connect()) as connection, connection:
            connection.execute("""
                INSERT INTO revision_topics (id, name, subject, name_key, subject_key)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(subject_key, name_key) DO NOTHING
            """, (str(uuid4()), name, subject, name.casefold(), subject.casefold()))
            return dict(connection.execute("""
                SELECT id, name, subject FROM revision_topics WHERE name_key=? AND subject_key=?
            """, (name.casefold(), subject.casefold())).fetchone())

    def update(self, topic_id: UUID, name: str, subject: str) -> bool:
        with closing(self.connect()) as connection, connection:
            return connection.execute("""
                UPDATE revision_topics SET name=?, subject=?, name_key=?, subject_key=? WHERE id=?
            """, (name, subject, name.casefold(), subject.casefold(), str(topic_id))).rowcount == 1

    def remove(self, topic_id: UUID) -> bool:
        with closing(self.connect()) as connection, connection:
            return connection.execute("DELETE FROM revision_topics WHERE id=?", (str(topic_id),)).rowcount == 1

    def detail(self, topic_id: UUID) -> dict | None:
        with closing(self.connect()) as connection:
            connection.execute("BEGIN")
            topic = connection.execute(
                "SELECT id, name, subject FROM revision_topics WHERE id=?", (str(topic_id),),
            ).fetchone()
            if topic is None:
                return None
            items = connection.execute("""
                SELECT r.id, r.page_id, r.excerpt, r.review_state, p.title, p.subject, p.original_format,
                    (r.excerpt <> '' AND instr(p.transcript, r.excerpt) = 0) AS excerpt_changed
                FROM revision_passages r JOIN pages p ON p.id = r.page_id
                WHERE r.topic_id=? ORDER BY r.rowid DESC
            """, (str(topic_id),))
            return {**dict(topic), "passages": [
                {**dict(row), "excerpt_changed": bool(row["excerpt_changed"])} for row in items
            ]}

    def add_passage(self, topic_id: UUID, page_id: UUID, excerpt: str) -> str:
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            topic, page = str(topic_id), str(page_id)
            exists = connection.execute("SELECT 1 FROM revision_topics WHERE id=?", (topic,)).fetchone()
            if exists is None:
                raise KeyError("Topic")
            existing = connection.execute("""
                SELECT id FROM revision_passages WHERE topic_id=? AND page_id=? AND excerpt=?
            """, (topic, page, excerpt)).fetchone()
            if existing:
                return existing["id"]
            source = connection.execute("SELECT transcript FROM pages WHERE id=?", (page,)).fetchone()
            if source is None:
                raise KeyError("Page")
            if excerpt and excerpt not in source["transcript"]:
                raise ValueError("The transcript changed. Search again to save the current passage.")

            passage = str(uuid4())
            connection.execute("""
                INSERT INTO revision_passages (id, topic_id, page_id, excerpt) VALUES (?, ?, ?, ?)
            """, (passage, topic, page, excerpt))
            return passage

    def remove_passage(self, topic_id: UUID, passage_id: UUID) -> bool:
        with closing(self.connect()) as connection, connection:
            return connection.execute(
                "DELETE FROM revision_passages WHERE topic_id=? AND id=?", (str(topic_id), str(passage_id)),
            ).rowcount == 1

    def review(self, topic_id: UUID, passage_id: UUID, rating: str) -> bool:
        with closing(self.connect()) as connection, connection:
            return connection.execute("""
                UPDATE revision_passages SET review_state=? WHERE topic_id=? AND id=? AND excerpt<>''
            """, (rating, str(topic_id), str(passage_id))).rowcount == 1


def read_topic_backup(source: sqlite3.Connection) -> tuple[list[sqlite3.Row], list[sqlite3.Row]]:
    topics = source.execute("PRAGMA main.table_list('revision_topics')").fetchone()
    passages = source.execute("PRAGMA main.table_list('revision_passages')").fetchone()
    if not topics and not passages:
        return [], []
    if not topics or not passages or topics["type"] != "table" or passages["type"] != "table":
        raise ValueError("Invalid revision tables")

    topic_rows = list(source.execute("SELECT id, name, subject FROM revision_topics ORDER BY rowid"))
    names = set()
    for row in topic_rows:
        if str(UUID(row["id"])) != row["id"] or not isinstance(row["name"], str) or not isinstance(row["subject"], str):
            raise ValueError("Invalid topic identity")
        name, subject = topic_label(row["name"]), topic_label(row["subject"])
        if not 0 < len(name) <= 120 or len(subject) > 100:
            raise ValueError("Invalid topic name or subject")
        names.add(row["id"])

    columns = {row["name"] for row in source.execute("PRAGMA main.table_info(revision_passages)")}
    review = "r.review_state" if "review_state" in columns else "''"
    passage_rows = list(source.execute(f"""
        SELECT r.id, r.topic_id, r.page_id, r.excerpt, p.id AS source_page, {review} AS review_state
        FROM revision_passages r LEFT JOIN pages p ON r.page_id=p.id ORDER BY r.rowid
    """))
    for row in passage_rows:
        if (str(UUID(row["id"])) != row["id"] or row["topic_id"] not in names or not row["source_page"]
                or not isinstance(row["excerpt"], str) or len(row["excerpt"]) > 600
                or row["review_state"] not in ("", "again", "got_it")
                or (row["review_state"] and not row["excerpt"])):
            raise ValueError("Invalid topic passage")
    return topic_rows, passage_rows


def restore_topic_backup(
    destination: sqlite3.Connection, topics: list[sqlite3.Row], passages: list[sqlite3.Row],
) -> None:
    topic_ids = {}
    for row in topics:
        topic_id, name, subject = row["id"], topic_label(row["name"]), topic_label(row["subject"])
        destination.execute("""
            INSERT INTO revision_topics (id, name, subject, name_key, subject_key) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT DO NOTHING
        """, (topic_id, name, subject, name.casefold(), subject.casefold()))
        mapped, = destination.execute("""
            SELECT id FROM revision_topics WHERE id=? OR (name_key=? AND subject_key=?)
            ORDER BY id=? DESC LIMIT 1
        """, (topic_id, name.casefold(), subject.casefold(), topic_id)).fetchone()
        topic_ids[topic_id] = mapped
    destination.executemany("""
        INSERT INTO revision_passages (id, topic_id, page_id, excerpt, review_state) VALUES (?, ?, ?, ?, ?)
        ON CONFLICT DO NOTHING
    """, ((row["id"], topic_ids[row["topic_id"]], row["page_id"], row["excerpt"], row["review_state"]) for row in passages))
