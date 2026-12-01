"""Tests for consistent and non-overwriting source journal backups."""
import os
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from network.source_backup import backup_database, restore_database, verify_database
from network.source_event_store import SQLiteSourceEventStore


def _restrict_windows_test_directory(path: Path) -> None:
    if os.name != "nt":
        return
    script = r"""
$ErrorActionPreference = 'Stop'
$path = $env:BEEKEEPER_TEST_BACKUP_PATH
$identity = [Security.Principal.WindowsIdentity]::GetCurrent().User
$acl = New-Object System.Security.AccessControl.DirectorySecurity
$acl.SetOwner($identity)
$acl.SetAccessRuleProtection($true, $false)
$userRule = New-Object System.Security.AccessControl.FileSystemAccessRule(
    $identity, "FullControl", "ContainerInherit,ObjectInherit", "None", "Allow"
)
$systemSid = New-Object System.Security.Principal.SecurityIdentifier("S-1-5-18")
$systemRule = New-Object System.Security.AccessControl.FileSystemAccessRule(
    $systemSid, "FullControl", "ContainerInherit,ObjectInherit", "None", "Allow"
)
$acl.SetAccessRule($userRule)
$acl.AddAccessRule($systemRule)
Set-Acl -LiteralPath $path -AclObject $acl
"""
    environment = os.environ.copy()
    environment["BEEKEEPER_TEST_BACKUP_PATH"] = str(path)
    system_root = environment.get("SystemRoot", r"C:\Windows")
    program_files = environment.get("ProgramFiles", r"C:\Program Files")
    environment["PSModulePath"] = os.pathsep.join((
        os.path.join(system_root, "System32", "WindowsPowerShell", "v1.0", "Modules"),
        os.path.join(program_files, "WindowsPowerShell", "Modules"),
    ))
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
        env=environment,
    )


class SourceBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        _restrict_windows_test_directory(self.root)
        self.source = self.root / "source.sqlite3"
        self.store = SQLiteSourceEventStore(str(self.source))
        self.store.append({
            "id": "backup-test-1", "observed_at": "2026-11-20T10:00:00Z",
            "station_id": "station_north", "species": "vespa_velutina",
            "confidence": 0.91, "prey_detected": False,
        })

    def tearDown(self):
        self.temp.cleanup()

    def _create_symlink(self, link: Path, target: Path, *, directory: bool = False) -> None:
        try:
            link.symlink_to(target, target_is_directory=directory)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlink creation is unavailable on this runner: {exc}")

    def _backup_directory(self) -> Path:
        directory = self.root / "backups"
        directory.mkdir(mode=0o700)
        _restrict_windows_test_directory(directory)
        return directory

    def test_backup_and_restore_preserve_events(self):
        backup = self._backup_directory() / "source-backup.sqlite3"
        backup_database(self.source, backup)
        self.assertEqual(verify_database(backup)["events"], 1)
        restored = self.root / "restored.sqlite3"
        restore_database(backup, restored)
        self.assertEqual(verify_database(restored)["events"], 1)
        with closing(sqlite3.connect(restored)) as db:
            row = db.execute(
                "SELECT event_id FROM source_events WHERE event_id='backup-test-1'"
            ).fetchone()
        self.assertIsNotNone(row)

    def test_backup_restore_preserves_tombstone_against_deleted_event_replay(self):
        self.assertTrue(self.store.delete("backup-test-1"))
        backup = self._backup_directory() / "source-erasure-backup.sqlite3"
        backup_database(self.source, backup)
        restored = self.root / "restored-erasure.sqlite3"
        restore_database(backup, restored)
        reopened = SQLiteSourceEventStore(str(restored))
        self.assertEqual(reopened.count(), 0)
        with self.assertRaises(Exception):
            reopened.append({
                "id": "backup-test-1", "observed_at": "2026-11-20T10:00:00Z",
                "station_id": "station_north", "species": "vespa_velutina",
                "confidence": 0.91, "prey_detected": False,
            })

    def test_refuses_to_overwrite_existing_backup(self):
        destination = self.root / "existing.sqlite3"
        destination.write_bytes(b"keep-me")
        with self.assertRaises(FileExistsError):
            backup_database(self.source, destination)
        self.assertEqual(destination.read_bytes(), b"keep-me")

    def test_rejects_non_source_database(self):
        invalid = self.root / "not-source.sqlite3"
        with closing(sqlite3.connect(invalid)) as db:
            with db:
                db.execute("CREATE TABLE unrelated (id INTEGER)")
        with self.assertRaises(sqlite3.DatabaseError):
            verify_database(invalid)

    def test_rejects_corrupt_snapshot(self):
        corrupt = self.root / "corrupt.sqlite3"
        corrupt.write_bytes(b"not a sqlite database")
        with self.assertRaises(sqlite3.DatabaseError):
            restore_database(corrupt, self.root / "restored.sqlite3")

    def test_rejects_parent_traversal_before_normalization(self):
        target = self.root / "elsewhere"
        target.mkdir()
        link = self.root / "linked-parent"
        self._create_symlink(link, target, directory=True)
        disguised = link / ".." / self.source.name
        with self.assertRaises(ValueError):
            verify_database(disguised)

    def test_rejects_parent_traversal_in_backup_destination(self):
        target = self.root / "elsewhere"
        target.mkdir()
        link = self.root / "linked-parent"
        self._create_symlink(link, target, directory=True)
        destination = link / ".." / "backup.sqlite3"
        with self.assertRaises(ValueError):
            backup_database(self.source, destination)
        self.assertFalse((self.root / "backup.sqlite3").exists())

    def test_rejects_symlink_source(self):
        alias = self.root / "source-link.sqlite3"
        self._create_symlink(alias, self.source)
        with self.assertRaises(ValueError):
            verify_database(alias)

    def test_rejects_hardlinked_source(self):
        alias = self.root / "source-hardlink.sqlite3"
        try:
            os.link(self.source, alias)
        except OSError as exc:
            self.skipTest(f"hardlink creation is unavailable on this runner: {exc}")
        with self.assertRaises(ValueError):
            verify_database(self.source)

    def test_rejects_symlinked_sqlite_sidecar(self):
        sidecar = Path(f"{self.source}-wal")
        sidecar.unlink(missing_ok=True)
        target = self.root / "outside-sidecar"
        target.write_bytes(b"not a database")
        self._create_symlink(sidecar, target)
        with self.assertRaises(ValueError):
            verify_database(self.source)


if __name__ == "__main__":
    unittest.main()
