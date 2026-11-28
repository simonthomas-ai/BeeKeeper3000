"""Safe SQLite backup/verify/restore helpers for the local camera outbox."""
from __future__ import annotations

import argparse
import os
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

from network.backup_permissions import assert_private_directory


class OutboxBackupError(RuntimeError):
    pass


def _is_link_or_junction(path: Path) -> bool:
    """Return whether a path component is a symlink or, where supported, junction."""
    try:
        if path.is_symlink():
            return True
        is_junction = getattr(path, "is_junction", None)
        return bool(is_junction()) if callable(is_junction) else False
    except OSError as exc:
        raise OutboxBackupError("backup path components could not be inspected") from exc


def _reject_link_components(path: str | Path) -> Path:
    """Return an absolute lexical path after rejecting linked path components."""
    candidate = Path(path).expanduser()
    absolute = Path(os.path.abspath(os.fspath(candidate)))
    # Check before resolve(); resolve() alone follows a symlinked parent and hides it.
    for component in (absolute, *absolute.parents):
        if _is_link_or_junction(component):
            raise OutboxBackupError("backup path must not traverse symbolic links or junctions")
    return absolute


def _existing_regular_file(path: str | Path) -> Path:
    """Resolve an existing regular file only after checking every path component."""
    absolute = _reject_link_components(path)
    try:
        source = absolute.resolve(strict=True)
        details = source.stat()
    except OSError as exc:
        raise OutboxBackupError("database does not exist or cannot be read") from exc
    if not stat.S_ISREG(details.st_mode):
        raise OutboxBackupError("outbox database is not a regular file")
    return source


def _validate(path: str | Path) -> None:
    source = _existing_regular_file(path)
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            result = db.execute("PRAGMA integrity_check").fetchone()
            if result != ("ok",):
                raise OutboxBackupError("SQLite integrity check failed")

            # table_info() hides generated columns and does not distinguish
            # virtual tables. Require the exact ordinary SQLiteOutbox shape.
            table_rows = db.execute("PRAGMA table_list('outbox')").fetchall()
            if (
                len(table_rows) != 1
                or table_rows[0][2] != "table"
                or table_rows[0][3] != 3
            ):
                raise OutboxBackupError(
                    "camera outbox schema must be an ordinary three-column table"
                )

            columns = [
                (row[1], str(row[2]).upper(), row[3], row[5], row[6])
                for row in db.execute("PRAGMA table_xinfo(outbox)").fetchall()
            ]
            expected_columns = [
                ("event_id", "TEXT", 0, 1, 0),
                ("payload_json", "TEXT", 1, 0, 0),
                ("created_at", "TEXT", 1, 0, 0),
            ]
            if columns != expected_columns:
                raise OutboxBackupError("camera outbox schema is incomplete or unsupported")
    except sqlite3.Error as exc:
        raise OutboxBackupError("cannot verify camera outbox database") from exc


def verify(source: str | Path) -> None:
    _validate(source)


def _new_destination(path: str | Path) -> Path:
    return _reject_link_components(path)


def _copy_to_new_database(source: Path, destination: Path) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Re-check after creation so a linked parent cannot redirect the backup.
    _reject_link_components(destination.parent)
    assert_private_directory(destination.parent)
    reserved = False
    try:
        descriptor = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
        reserved = True
        with closing(sqlite3.connect(source, timeout=5)) as source_db, closing(
            sqlite3.connect(destination, timeout=5)
        ) as target_db:
            source_db.backup(target_db)
        if os.name == "posix":
            os.chmod(destination, 0o600)
        _validate(destination)
        return destination
    except FileExistsError as exc:
        raise OutboxBackupError("backup destination must be a new file") from exc
    except Exception:
        if reserved:
            try:
                destination.unlink(missing_ok=True)
            except OSError:
                pass
        raise


def backup(source: str | Path, destination: str | Path) -> Path:
    src = _existing_regular_file(source)
    dst = _new_destination(destination)
    if src == dst or dst.exists():
        raise OutboxBackupError("backup destination must be a new file")
    _validate(src)
    return _copy_to_new_database(src, dst)


def restore(source: str | Path, destination: str | Path) -> Path:
    src = Path(source).expanduser().resolve(strict=True)
    dst = _new_destination(destination)
    if src == dst or dst.exists():
        raise OutboxBackupError("restore destination must be a new file")
    _validate(src)
    return _copy_to_new_database(src, dst)


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify and copy a BeeKeeper camera outbox database")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("backup", "verify", "restore"):
        cmd = sub.add_parser(name)
        if name == "restore":
            cmd.add_argument("--backup", required=True)
            cmd.add_argument("--destination", required=True)
        else:
            cmd.add_argument("--source", required=True)
            if name == "backup":
                cmd.add_argument("--destination", required=True)
    args = parser.parse_args()
    if args.command == "backup":
        print(backup(args.source, args.destination))
    elif args.command == "verify":
        verify(args.source)
        print("Camera outbox backup integrity and schema verified.")
    else:
        print(restore(args.backup, args.destination))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
