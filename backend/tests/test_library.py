from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from backend.app.services.library import Library


class LibraryTests(unittest.TestCase):
    def test_older_library_gains_original_uploads_without_losing_scans(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "library.sqlite3"
            page_id = uuid4()
            connection = sqlite3.connect(path)
            with connection:
                connection.execute("""
                    CREATE TABLE pages (
                        id TEXT PRIMARY KEY, title TEXT NOT NULL, transcript TEXT NOT NULL,
                        png BLOB NOT NULL, updated_at TEXT NOT NULL
                    )
                """)
                connection.execute(
                    "INSERT INTO pages VALUES (?, ?, ?, ?, ?)",
                    (str(page_id), "Earlier page", "Reference text", b"scan", "2026-12-19"),
                )
            connection.close()

            library = Library(path)
            self.assertEqual(library.image(page_id), b"scan")
            self.assertIsNone(library.original(page_id))
            library.save(page_id, "Earlier page", "Reference text", b"scan", original=(b"source", "JPEG"))
            library.save(page_id, "Updated title", "Updated text", b"new scan")

            reopened = Library(path)
            self.assertEqual(reopened.original(page_id), (b"source", "JPEG"))
            self.assertEqual(reopened.image(page_id), b"new scan")
            self.assertEqual(reopened.search("updated text")[0]["original_format"], "JPEG")
