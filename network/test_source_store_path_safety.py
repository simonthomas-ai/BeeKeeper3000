"""Path-safety tests for the durable source journal."""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from network.source_event_store import SQLiteSourceEventStore


class SourceStorePathSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def _symlink(self, target: Path, link: Path, *, directory: bool = False) -> None:
        try:
            os.symlink(
                os.fspath(target),
                os.fspath(link),
                target_is_directory=directory,
            )
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlink creation is unavailable: {type(exc).__name__}")

    def _hardlink(self, target: Path, link: Path) -> None:
        try:
            os.link(os.fspath(target), os.fspath(link))
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"hard-link creation is unavailable: {type(exc).__name__}")

    def test_rejects_parent_traversal_before_abspath_hides_symlink(self):
        real_parent = self.root / "real-parent"
        nested = real_parent / "nested"
        nested.mkdir(parents=True, mode=0o700)
        linked_parent = self.root / "linked-parent"
        self._symlink(nested, linked_parent, directory=True)
        unsafe_path = linked_parent / ".." / "source.sqlite3"

        with self.assertRaisesRegex(ValueError, "parent traversal"):
            SQLiteSourceEventStore(str(unsafe_path))

        self.assertFalse((real_parent / "source.sqlite3").exists())
        self.assertFalse((self.root / "source.sqlite3").exists())

    def test_rejects_hard_linked_database_file_without_touching_target(self):
        target = self.root / "shared.sqlite3"
        target.write_bytes(b"preserve-this-file")
        alias = self.root / "alias.sqlite3"
        self._hardlink(target, alias)

        with self.assertRaisesRegex(ValueError, "must not be hard-linked"):
            SQLiteSourceEventStore(str(alias))

        self.assertEqual(target.read_bytes(), b"preserve-this-file")

    def test_rejects_hard_linked_database_replacement_after_initialization(self):
        database = self.root / "source.sqlite3"
        store = SQLiteSourceEventStore(str(database))
        target = self.root / "preserve-after-hardlink.bin"
        target.write_bytes(b"preserve-this-file")
        database.unlink()
        self._hardlink(target, database)

        with self.assertRaisesRegex(ValueError, "must not be hard-linked"):
            store.start_sequence()

        self.assertEqual(target.read_bytes(), b"preserve-this-file")

    def test_rejects_hard_linked_sqlite_sidecars_without_touching_targets(self):
        for suffix in ("-wal", "-shm", "-journal"):
            with self.subTest(sidecar=suffix):
                database = self.root / f"source{suffix.replace('-', '_')}.sqlite3"
                store = SQLiteSourceEventStore(str(database))
                target = self.root / f"preserve{suffix.replace('-', '_')}.bin"
                target.write_bytes(b"preserve-this-file")
                sidecar = Path(store.path + suffix)
                self._hardlink(target, sidecar)

                with self.assertRaisesRegex(ValueError, "must not be hard-linked"):
                    store.start_sequence()

                self.assertEqual(target.read_bytes(), b"preserve-this-file")
                sidecar.unlink()

    def test_rejects_non_regular_database_path(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("FIFO creation is unavailable on this platform")
        fifo = self.root / "source.sqlite3"
        os.mkfifo(fifo)
        with self.assertRaisesRegex(ValueError, "must be regular files"):
            SQLiteSourceEventStore(str(fifo))

    def test_rejects_symlinked_database_file_without_touching_target(self):
        target = self.root / "real.sqlite3"
        target.write_bytes(b"preserve-this-file")
        alias = self.root / "alias.sqlite3"
        self._symlink(target, alias)

        with self.assertRaisesRegex(
            ValueError, "must not traverse symbolic links or junctions"
        ):
            SQLiteSourceEventStore(str(alias))

        self.assertEqual(target.read_bytes(), b"preserve-this-file")

    def test_rejects_symlinked_parent_directory_before_creating_database(self):
        real_parent = self.root / "real-parent"
        real_parent.mkdir(mode=0o700)
        linked_parent = self.root / "linked-parent"
        self._symlink(real_parent, linked_parent, directory=True)

        with self.assertRaisesRegex(
            ValueError, "must not traverse symbolic links or junctions"
        ):
            SQLiteSourceEventStore(str(linked_parent / "source.sqlite3"))

        self.assertFalse((real_parent / "source.sqlite3").exists())

    def test_rejects_junctioned_parent_directory_on_windows(self):
        if os.name != "nt":
            self.skipTest("Windows junction semantics are platform-specific")
        real_parent = self.root / "junction-target"
        real_parent.mkdir()
        junction = self.root / "junction-parent"
        command = f'mklink /J "{junction}" "{real_parent}"'
        result = subprocess.run(
            ["cmd.exe", "/c", command],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            self.skipTest("Windows junction creation is unavailable")
        try:
            with self.assertRaisesRegex(
                ValueError, "must not traverse symbolic links or junctions"
            ):
                SQLiteSourceEventStore(str(junction / "source.sqlite3"))
            self.assertFalse((real_parent / "source.sqlite3").exists())
        finally:
            os.rmdir(junction)


    def test_rejects_database_symlink_swapped_after_initialization(self):
        database = self.root / "source.sqlite3"
        store = SQLiteSourceEventStore(str(database))
        target = self.root / "preserve-after-swap.bin"
        target.write_bytes(b"preserve-this-file")
        database.unlink()
        self._symlink(target, database)

        with self.assertRaisesRegex(
            ValueError, "must not traverse symbolic links or junctions"
        ):
            store.start_sequence()

        self.assertEqual(target.read_bytes(), b"preserve-this-file")

    def test_rejects_symlinked_sqlite_sidecars_without_touching_targets(self):
        for suffix in ("-wal", "-shm", "-journal"):
            with self.subTest(sidecar=suffix):
                database = self.root / f"source{suffix.replace('-', '_')}.sqlite3"
                store = SQLiteSourceEventStore(str(database))
                target = self.root / f"preserve{suffix.replace('-', '_')}.bin"
                target.write_bytes(b"preserve-this-file")
                sidecar = Path(store.path + suffix)
                self._symlink(target, sidecar)

                with self.assertRaisesRegex(
                    ValueError, "must not traverse symbolic links or junctions"
                ):
                    store.start_sequence()

                self.assertEqual(target.read_bytes(), b"preserve-this-file")
                sidecar.unlink()

if __name__ == "__main__":
    unittest.main()
