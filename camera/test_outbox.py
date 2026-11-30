import json
import os
import sqlite3
import stat
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from camera.outbox import SQLiteOutbox, OutboxFull, OutboxError


def event(event_id, species="vespa_velutina_candidate"):
    return {"id": event_id, "observed_at": "2026-11-20T00:00:00Z", "station_id": "station-1", "species": species, "confidence": 0.8, "prey_detected": False, "origin": "camera"}


class OutboxTests(unittest.TestCase):
    def test_persistence_dedupe_ack_and_capacity(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "private" / "outbox.sqlite3")
            box = SQLiteOutbox(path, max_rows=2)
            self.assertTrue(box.enqueue(event("a")))
            self.assertFalse(box.enqueue(event("a")))
            self.assertEqual(box.count(), 1)
            self.assertEqual(SQLiteOutbox(path, max_rows=2).pending(10)[0]["id"], "a")
            box.enqueue(event("b"))
            with self.assertRaises(OutboxFull):
                box.enqueue(event("c"))
            self.assertTrue(box.acknowledge("a"))
            self.assertFalse(box.acknowledge("a"))
            self.assertEqual(box.count(), 1)

    def test_offline_restart_retry_and_acknowledgement(self):
        """Failed sends must remain queued across restart; only acknowledged IDs leave."""
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "private" / "outbox.sqlite3")
            offline = SQLiteOutbox(path, max_rows=3)
            offline.enqueue(event("offline-001"))
            offline.enqueue(event("offline-002"))
            self.assertEqual([x["id"] for x in offline.pending()], ["offline-001", "offline-002"])

            # A connection failure cannot acknowledge either pending event.
            del offline
            recovered = SQLiteOutbox(path, max_rows=3)
            self.assertEqual(recovered.count(), 2)
            self.assertFalse(recovered.enqueue(event("offline-001")))
            self.assertEqual(recovered.count(), 2)

            # After transport recovery, only the confirmed event is removed.
            self.assertTrue(recovered.acknowledge("offline-001"))
            restarted = SQLiteOutbox(path, max_rows=3)
            self.assertEqual([x["id"] for x in restarted.pending()], ["offline-002"])
            self.assertFalse(restarted.acknowledge("offline-001"))
            self.assertTrue(restarted.acknowledge("offline-002"))
            self.assertEqual(SQLiteOutbox(path).count(), 0)

    def test_full_queue_survives_restart_without_data_loss(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "private" / "outbox.sqlite3")
            box = SQLiteOutbox(path, max_rows=2)
            box.enqueue(event("oldest"))
            box.enqueue(event("second"))
            with self.assertRaises(OutboxFull):
                box.enqueue(event("overflow"))
            restarted = SQLiteOutbox(path, max_rows=2)
            self.assertEqual([x["id"] for x in restarted.pending()], ["oldest", "second"])
            self.assertFalse(restarted.enqueue(event("oldest")))
            collision = event("oldest")
            collision["confidence"] = 0.9
            with self.assertRaises(OutboxError):
                restarted.enqueue(collision)
            self.assertTrue(restarted.acknowledge("oldest"))
            self.assertTrue(SQLiteOutbox(path, max_rows=2).enqueue(event("overflow")))
            self.assertEqual([x["id"] for x in SQLiteOutbox(path, max_rows=2).pending()],
                             ["second", "overflow"])

    def test_rejects_payload_with_media_or_extra_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = SQLiteOutbox(str(Path(tmp) / "outbox.sqlite3"))
            payload = event("a")
            payload["image_path"] = "secret.jpg"
            with self.assertRaises(ValueError):
                box.enqueue(payload)

    def test_requires_explicit_camera_origin_for_new_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = SQLiteOutbox(str(Path(tmp) / "outbox.sqlite3"))
            for origin in ("manual_observation", "local_media_unverified", None):
                payload = event("invalid-" + str(origin))
                payload["origin"] = origin
                with self.subTest(origin=origin), self.assertRaises(ValueError):
                    box.enqueue(payload)
            missing = event("missing-origin")
            del missing["origin"]
            with self.assertRaises(ValueError):
                box.enqueue(missing)

    def test_existing_legacy_rows_are_preserved_without_startup_migration(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "legacy.sqlite3")
            legacy = event("legacy-pending")
            del legacy["origin"]
            original = json.dumps(legacy, sort_keys=True, separators=(",", ":"))
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("""CREATE TABLE outbox (
                    event_id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
                )""")
                db.execute(
                    "INSERT INTO outbox(event_id, payload_json) VALUES(?, ?)",
                    (legacy["id"], original),
                )

            # Opening the new runtime must not rewrite or discard old rows.
            box = SQLiteOutbox(path)
            self.assertEqual(box.pending(10), [legacy])
            with closing(sqlite3.connect(path)) as db:
                stored = db.execute(
                    "SELECT payload_json FROM outbox WHERE event_id=?",
                    (legacy["id"],),
                ).fetchone()[0]
            self.assertEqual(stored, original)

    def test_event_id_conflict_is_not_silently_deduplicated(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = SQLiteOutbox(str(Path(tmp) / "outbox.sqlite3"))
            box.enqueue(event("same"))
            other = event("same")
            other["confidence"] = 0.9
            with self.assertRaises(OutboxError):
                box.enqueue(other)

    def test_detection_cooldown_survives_outbox_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "outbox.sqlite3")
            first = SQLiteOutbox(path)
            self.assertTrue(first.enqueue_if_due(
                event("first"), cooldown_seconds=30, now_epoch=1000
            ))
            restarted = SQLiteOutbox(path)
            self.assertFalse(restarted.enqueue_if_due(
                event("second"), cooldown_seconds=30, now_epoch=1029
            ))
            self.assertTrue(restarted.enqueue_if_due(
                event("third"), cooldown_seconds=30, now_epoch=1030
            ))
            self.assertEqual(restarted.count(), 2)

    def test_full_outbox_does_not_advance_cooldown(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = SQLiteOutbox(str(Path(tmp) / "outbox.sqlite3"), max_rows=1)
            self.assertTrue(box.enqueue_if_due(
                event("first", "vespa_velutina_candidate"),
                cooldown_seconds=30, now_epoch=1000
            ))
            with self.assertRaises(OutboxFull):
                box.enqueue_if_due(
                    event("second", "vespa_crabro_candidate"),
                    cooldown_seconds=30, now_epoch=1010
                )
            box.acknowledge("first")
            self.assertTrue(box.enqueue_if_due(
                event("third", "vespa_crabro_candidate"),
                cooldown_seconds=30, now_epoch=1011
            ))

    def test_rejects_invalid_cooldown_and_clock(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = SQLiteOutbox(str(Path(tmp) / "outbox.sqlite3"))
            for index, invalid in enumerate((-1, float("nan"), True, 86401)):
                with self.assertRaises(ValueError):
                    box.enqueue_if_due(event("bad-" + str(index)), cooldown_seconds=invalid)
            with self.assertRaises(ValueError):
                box.enqueue_if_due(event("bad-clock"), cooldown_seconds=30, now_epoch=float("inf"))

    def test_rejects_symlinked_outbox_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "target.sqlite3"
            SQLiteOutbox(str(target))
            link = root / "linked.sqlite3"
            try:
                link.symlink_to(target)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"symlink creation is unavailable: {exc}")
            with self.assertRaisesRegex(ValueError, "symbolic links or junctions"):
                SQLiteOutbox(str(link))

    def test_rejects_symlinked_outbox_parent_without_chmod_or_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target_dir = root / "target"
            target_dir.mkdir()
            linked_dir = root / "linked"
            try:
                linked_dir.symlink_to(target_dir, target_is_directory=True)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"symlink creation is unavailable: {exc}")

            if os.name == "posix":
                target_dir.chmod(0o755)
            before_mode = stat.S_IMODE(target_dir.stat().st_mode)
            with self.assertRaisesRegex(ValueError, "symbolic links or junctions"):
                SQLiteOutbox(str(linked_dir / "outbox.sqlite3"))

            self.assertFalse((target_dir / "outbox.sqlite3").exists())
            self.assertEqual(stat.S_IMODE(target_dir.stat().st_mode), before_mode)

    def _make_hardlink(self, target: Path, alias: Path) -> None:
        try:
            os.link(os.fspath(target), os.fspath(alias))
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"hard-link creation is unavailable: {type(exc).__name__}")

    def test_rejects_parent_traversal_before_abspath_hides_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real_parent = root / "real-parent"
            nested = real_parent / "nested"
            nested.mkdir(parents=True)
            linked_parent = root / "linked-parent"
            try:
                linked_parent.symlink_to(nested, target_is_directory=True)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"directory symlink creation is unavailable: {type(exc).__name__}")
            unsafe_path = linked_parent / ".." / "outbox.sqlite3"

            with self.assertRaisesRegex(ValueError, "parent traversal"):
                SQLiteOutbox(str(unsafe_path))

            self.assertFalse((real_parent / "outbox.sqlite3").exists())
            self.assertFalse((root / "outbox.sqlite3").exists())

    def test_rejects_hard_linked_database_without_changing_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "unrelated.bin"
            target.write_bytes(b"preserve-this-file")
            alias = root / "outbox.sqlite3"
            self._make_hardlink(target, alias)
            before_mode = stat.S_IMODE(target.stat().st_mode)

            with self.assertRaisesRegex(ValueError, "must not be hard-linked"):
                SQLiteOutbox(str(alias))

            self.assertEqual(target.read_bytes(), b"preserve-this-file")
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), before_mode)

    def test_rejects_hard_linked_database_replacement_before_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            database = root / "outbox.sqlite3"
            box = SQLiteOutbox(str(database))
            target = root / "unrelated.bin"
            target.write_bytes(b"preserve-this-file")
            database.unlink()
            self._make_hardlink(target, database)
            before_mode = stat.S_IMODE(target.stat().st_mode)

            with self.assertRaisesRegex(ValueError, "must not be hard-linked"):
                box.count()

            self.assertEqual(target.read_bytes(), b"preserve-this-file")
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), before_mode)

    def test_rejects_hard_linked_sqlite_sidecars_before_reopen(self):
        for suffix in ("-wal", "-shm", "-journal"):
            with self.subTest(sidecar=suffix), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                box = SQLiteOutbox(str(root / "outbox.sqlite3"))
                target = root / "unrelated.bin"
                target.write_bytes(b"preserve-this-file")
                sidecar = Path(box.path + suffix)
                self._make_hardlink(target, sidecar)
                before_mode = stat.S_IMODE(target.stat().st_mode)

                with self.assertRaisesRegex(ValueError, "must not be hard-linked"):
                    box.count()

                self.assertEqual(target.read_bytes(), b"preserve-this-file")
                self.assertEqual(stat.S_IMODE(target.stat().st_mode), before_mode)

    def test_rejects_non_regular_database_path(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("FIFO creation is unavailable on this platform")
        with tempfile.TemporaryDirectory() as tmp:
            fifo = Path(tmp) / "outbox.sqlite3"
            os.mkfifo(fifo)
            with self.assertRaisesRegex(ValueError, "must be regular files"):
                SQLiteOutbox(str(fifo))

    def test_rejects_symlinked_sqlite_sidecars_before_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            box = SQLiteOutbox(str(root / "outbox.sqlite3"))
            target = root / "unrelated.bin"
            target.write_bytes(b"preserve-this-file")
            sidecar = Path(box.path + "-wal")
            try:
                sidecar.symlink_to(target)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"symlink creation is unavailable: {type(exc).__name__}")

            with self.assertRaisesRegex(ValueError, "symbolic links or junctions"):
                box.count()
            self.assertEqual(target.read_bytes(), b"preserve-this-file")


if __name__ == "__main__":
    unittest.main()
