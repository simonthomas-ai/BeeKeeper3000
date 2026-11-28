"""Regression tests for safe camera-outbox backup path and schema validation."""
from __future__ import annotations

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from camera.outbox import SQLiteOutbox
from camera.outbox_backup import OutboxBackupError, backup, verify


class OutboxBackupSafetyTests(unittest.TestCase):
    def make_outbox(self, path: Path) -> None:
        SQLiteOutbox(str(path))

    def test_rejects_generated_column_hidden_by_table_info(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "generated.sqlite3"
            with closing(sqlite3.connect(path)) as db, db:
                db.execute(
                    """CREATE TABLE outbox (
                        event_id TEXT PRIMARY KEY,
                        payload_json TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        hidden_value TEXT GENERATED ALWAYS AS (event_id) VIRTUAL
                    )"""
                )
            # PRAGMA table_info() exposes only the three visible base columns.
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(
                    len(db.execute("PRAGMA table_info(outbox)").fetchall()), 3
                )
            with self.assertRaisesRegex(OutboxBackupError, "schema"):
                verify(path)

    def test_rejects_virtual_table_named_outbox(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "virtual.sqlite3"
            with closing(sqlite3.connect(path)) as db, db:
                try:
                    db.execute(
                        "CREATE VIRTUAL TABLE outbox USING fts5(event_id, payload_json, created_at)"
                    )
                except sqlite3.OperationalError as exc:
                    self.skipTest(f"SQLite FTS5 is unavailable: {exc}")
            with self.assertRaisesRegex(OutboxBackupError, "ordinary three-column"):
                verify(path)

    def test_rejects_symlinked_source_file_and_parent_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target_dir = root / "target"
            target_dir.mkdir()
            source = target_dir / "outbox.sqlite3"
            self.make_outbox(source)
            file_link = root / "outbox-link.sqlite3"
            dir_link = root / "target-link"
            try:
                file_link.symlink_to(source)
                dir_link.symlink_to(target_dir, target_is_directory=True)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"symlink creation is unavailable: {exc}")

            with self.assertRaisesRegex(OutboxBackupError, "symbolic links or junctions"):
                verify(file_link)
            with self.assertRaisesRegex(OutboxBackupError, "symbolic links or junctions"):
                verify(dir_link / "outbox.sqlite3")

    def test_rejects_symlinked_backup_destination_parent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.sqlite3"
            self.make_outbox(source)
            real_destination_dir = root / "real-destination"
            real_destination_dir.mkdir()
            linked_destination_dir = root / "linked-destination"
            try:
                linked_destination_dir.symlink_to(
                    real_destination_dir, target_is_directory=True
                )
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"symlink creation is unavailable: {exc}")

            with self.assertRaisesRegex(OutboxBackupError, "symbolic links or junctions"):
                backup(source, linked_destination_dir / "backup.sqlite3")
            self.assertEqual(list(real_destination_dir.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
