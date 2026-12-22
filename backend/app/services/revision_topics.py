"""Saved study topics and excerpts that retain links to their source pages."""

from collections.abc import Iterable
from contextlib import closing
import sqlite3
from pathlib import Path
from uuid import UUID, uuid4

from backend.app.services.recall_images import Mask, valid_mask, validate_recall_image


MASK_FIELDS = ("x", "y", "width", "height")
IMAGE_CARD_FIELDS = ("page_id", "prompt", "image", *MASK_FIELDS, "review_state")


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
    connection.execute("""
        CREATE TABLE IF NOT EXISTS revision_image_cards (
            id TEXT PRIMARY KEY,
            topic_id TEXT NOT NULL REFERENCES revision_topics(id) ON DELETE CASCADE,
            page_id TEXT NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
            prompt TEXT NOT NULL,
            image BLOB NOT NULL,
            x REAL NOT NULL,
            y REAL NOT NULL,
            width REAL NOT NULL,
            height REAL NOT NULL,
            review_state TEXT NOT NULL DEFAULT '' CHECK (review_state IN ('', 'again', 'got_it'))
        )
    """)
    connection.execute("CREATE INDEX IF NOT EXISTS revision_image_cards_topic ON revision_image_cards(topic_id)")
    connection.execute("CREATE INDEX IF NOT EXISTS revision_image_cards_page ON revision_image_cards(page_id)")


def topic_label(text: str) -> str:
    return " ".join(text.split())


def ensure_topic(connection: sqlite3.Connection, name: str, subject: str) -> dict:
    connection.execute("""
        INSERT INTO revision_topics (id, name, subject, name_key, subject_key)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(subject_key, name_key) DO NOTHING
    """, (str(uuid4()), name, subject, name.casefold(), subject.casefold()))
    return dict(connection.execute("""
        SELECT id, name, subject FROM revision_topics WHERE name_key=? AND subject_key=?
    """, (name.casefold(), subject.casefold())).fetchone())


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
                WITH items AS (
                    SELECT topic_id, review_state FROM revision_passages
                    UNION ALL
                    SELECT topic_id, review_state FROM revision_image_cards
                )
                SELECT t.id, t.name, t.subject, count(items.topic_id) AS saved_count,
                    count(CASE WHEN items.review_state='again' THEN 1 END) AS missed_count
                FROM revision_topics t LEFT JOIN items ON t.id = items.topic_id
                GROUP BY t.id ORDER BY t.subject_key, t.name_key
            """)]

    def create(self, name: str, subject: str) -> dict:
        with closing(self.connect()) as connection, connection:
            return ensure_topic(connection, name, subject)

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
            passages = [{**dict(row), "excerpt_changed": bool(row["excerpt_changed"])} for row in items]
            cards = connection.execute("""
                SELECT r.id, r.page_id, r.prompt, r.review_state, r.x, r.y, r.width, r.height,
                    p.title, p.subject, p.original_format
                FROM revision_image_cards r JOIN pages p ON p.id = r.page_id
                WHERE r.topic_id=? ORDER BY r.rowid DESC
            """, (str(topic_id),))
            image_cards = []
            for row in cards:
                card = dict(row)
                card["mask"] = {key: card.pop(key) for key in MASK_FIELDS}
                image_cards.append(card)
            return {**dict(topic), "passages": passages, "image_cards": image_cards}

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

    def add_image_card(
        self, card_id: UUID, page_id: UUID, revision: str, prompt: str, image: bytes, mask: Mask,
        *, topic_id: UUID | None, new_topic: tuple[str, str] | None,
    ) -> str:
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            previous = connection.execute("SELECT topic_id, page_id FROM revision_image_cards WHERE id=?", (str(card_id),)).fetchone()
            if previous:
                if previous["page_id"] != str(page_id) or (topic_id and previous["topic_id"] != str(topic_id)):
                    raise ValueError("This card was already saved. Reopen Hide & Recall to create another card.")
                return previous["topic_id"]
            page = connection.execute("SELECT updated_at FROM pages WHERE id=?", (str(page_id),)).fetchone()
            if page is None:
                raise KeyError("Source page")
            if page["updated_at"] != revision:
                raise ValueError("The scan changed. Reopen Hide & Recall to select the answer again.")
            if new_topic is not None:
                target = ensure_topic(connection, *new_topic)["id"]
            else:
                target = str(topic_id)
                if connection.execute("SELECT 1 FROM revision_topics WHERE id=?", (target,)).fetchone() is None:
                    raise KeyError("Topic")
            connection.execute("""
                INSERT INTO revision_image_cards (id, topic_id, page_id, prompt, image, x, y, width, height)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (str(card_id), target, str(page_id), prompt, image, *mask))
            return target

    def study_image(self, topic_id: UUID, card_id: UUID) -> bytes | None:
        with closing(self.connect()) as connection:
            row = connection.execute("""
                SELECT image FROM revision_image_cards WHERE topic_id=? AND id=?
            """, (str(topic_id), str(card_id))).fetchone()
            return None if row is None else row["image"]

    def review_image(self, topic_id: UUID, card_id: UUID, rating: str) -> bool:
        with closing(self.connect()) as connection, connection:
            return connection.execute("""
                UPDATE revision_image_cards SET review_state=? WHERE topic_id=? AND id=?
            """, (rating, str(topic_id), str(card_id))).rowcount == 1

    def remove_image_card(self, topic_id: UUID, card_id: UUID) -> bool:
        with closing(self.connect()) as connection, connection:
            return connection.execute("""
                DELETE FROM revision_image_cards WHERE topic_id=? AND id=?
            """, (str(topic_id), str(card_id))).rowcount == 1


IMAGE_CARD_BACKUP = """
    SELECT r.id, r.topic_id, r.page_id, r.prompt, r.image, r.x, r.y, r.width, r.height, r.review_state,
        p.id AS source_page
    FROM revision_image_cards r LEFT JOIN pages p ON r.page_id=p.id ORDER BY r.rowid
"""


def read_topic_backup(source: sqlite3.Connection) -> tuple[list[sqlite3.Row], list[sqlite3.Row], bool]:
    topics = source.execute("PRAGMA main.table_list('revision_topics')").fetchone()
    passages = source.execute("PRAGMA main.table_list('revision_passages')").fetchone()
    image_cards = source.execute("PRAGMA main.table_list('revision_image_cards')").fetchone()
    if not topics and not passages and not image_cards:
        return [], [], False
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
    if image_cards:
        if image_cards["type"] != "table":
            raise ValueError("Invalid study table")
        for row in source.execute(IMAGE_CARD_BACKUP):
            mask = tuple(row[key] for key in MASK_FIELDS)
            if (str(UUID(row["id"])) != row["id"] or row["topic_id"] not in names or not row["source_page"]
                    or not isinstance(row["prompt"], str) or len(row["prompt"]) > 200
                    or row["review_state"] not in ("", "again", "got_it") or not valid_mask(mask)):
                raise ValueError("Invalid study card")
            validate_recall_image(row["image"])
    return topic_rows, passage_rows, bool(image_cards)


def restore_topic_backup(
    destination: sqlite3.Connection, topics: list[sqlite3.Row], passages: list[sqlite3.Row],
    image_cards: Iterable[sqlite3.Row],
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
    destination.executemany("""
        INSERT INTO revision_image_cards (id, topic_id, page_id, prompt, image, x, y, width, height, review_state)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING
    """, ((row["id"], topic_ids[row["topic_id"]], *(row[key] for key in IMAGE_CARD_FIELDS)) for row in image_cards))
