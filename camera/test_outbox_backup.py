import os
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from camera.outbox import SQLiteOutbox
from camera.outbox_backup import backup, verify, restore, OutboxBackupError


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


class OutboxBackupTests(unittest.TestCase):
    def _create_symlink(self, link: Path, target: Path, *, directory: bool = False) -> None:
        try:
            link.symlink_to(target, target_is_directory=directory)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlink creation is unavailable on this runner: {exc}")

    def _source(self, root: Path) -> Path:
        source = root / "source.sqlite3"
        SQLiteOutbox(str(source))
        return source

    def test_backup_verify_restore_to_new_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _restrict_windows_test_directory(root)
            source = root / "source.sqlite3"
            box = SQLiteOutbox(str(source))
            event = {"id":"evt-1","observed_at":"2026-11-20T00:00:00Z","station_id":"station-1","species":"vespa_candidate","confidence":0.8,"prey_detected":False,"origin":"camera"}
            box.enqueue(event)
            backup_path = backup(source, root / "backup.sqlite3")
            verify(backup_path)
            restored = restore(backup_path, root / "restore.sqlite3")
            self.assertEqual(SQLiteOutbox(str(restored)).pending(10), [event])
            with self.assertRaises(OutboxBackupError):
                restore(backup_path, restored)

    def test_backup_opens_live_source_only_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _restrict_windows_test_directory(root)
            source = self._source(root)
            destination = root / "backup.sqlite3"
            source_uri = source.as_uri() + "?mode=ro"

            with patch("camera.outbox_backup.sqlite3.connect", wraps=sqlite3.connect) as connect:
                backup(source, destination)

            source_calls = [
                call for call in connect.call_args_list
                if call.args and str(call.args[0]) in {str(source), source_uri}
            ]
            self.assertEqual(len(source_calls), 2)
            self.assertTrue(all(
                str(call.args[0]) == source_uri and call.kwargs.get("uri") is True
                for call in source_calls
            ))

    def test_backup_restore_preserves_detection_cooldown(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _restrict_windows_test_directory(root)
            source = root / "source.sqlite3"
            box = SQLiteOutbox(str(source))
            first = {"id":"first","observed_at":"2026-11-20T00:00:00Z","station_id":"station-1","species":"vespa_velutina_candidate","confidence":0.8,"prey_detected":False,"origin":"camera"}
            box.enqueue_if_due(first, cooldown_seconds=30, now_epoch=1000)

            saved = backup(source, root / "camera-backup.sqlite3")
            restored_path = restore(saved, root / "camera-restored.sqlite3")
            restored = SQLiteOutbox(str(restored_path))

            during_cooldown = dict(first, id="second")
            self.assertFalse(restored.enqueue_if_due(
                during_cooldown, cooldown_seconds=30, now_epoch=1029
            ))
            after_cooldown = dict(first, id="third")
            self.assertTrue(restored.enqueue_if_due(
                after_cooldown, cooldown_seconds=30, now_epoch=1030
            ))
            self.assertEqual(
                [item["id"] for item in restored.pending(10)],
                ["first", "third"],
            )

    def test_refuses_wrong_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            wrong = Path(tmp) / "wrong.sqlite3"
            with closing(sqlite3.connect(wrong)) as db:
                with db:
                    db.execute("CREATE TABLE not_outbox(value TEXT)")
            with self.assertRaises(OutboxBackupError):
                verify(wrong)

    def test_rejects_parent_traversal_before_normalization(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self._source(root)
            target = root / "elsewhere"
            target.mkdir()
            link = root / "linked-parent"
            self._create_symlink(link, target, directory=True)
            disguised = link / ".." / source.name
            with self.assertRaises(OutboxBackupError):
                verify(disguised)

    def test_rejects_parent_traversal_in_backup_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self._source(root)
            target = root / "elsewhere"
            target.mkdir()
            link = root / "linked-parent"
            self._create_symlink(link, target, directory=True)
            destination = link / ".." / "backup.sqlite3"
            with self.assertRaises(OutboxBackupError):
                backup(source, destination)
            self.assertFalse((root / "backup.sqlite3").exists())

    def test_rejects_symlink_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self._source(root)
            alias = root / "source-link.sqlite3"
            self._create_symlink(alias, source)
            with self.assertRaises(OutboxBackupError):
                verify(alias)

    def test_rejects_hardlinked_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self._source(root)
            alias = root / "source-hardlink.sqlite3"
            try:
                os.link(source, alias)
            except OSError as exc:
                self.skipTest(f"hardlink creation is unavailable on this runner: {exc}")
            with self.assertRaises(OutboxBackupError):
                verify(source)

    def test_rejects_symlinked_sqlite_sidecar(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self._source(root)
            sidecar = Path(f"{source}-wal")
            sidecar.unlink(missing_ok=True)
            target = root / "outside-sidecar"
            target.write_bytes(b"not a database")
            self._create_symlink(sidecar, target)
            with self.assertRaises(OutboxBackupError):
                verify(source)


if __name__ == "__main__":
    unittest.main()
