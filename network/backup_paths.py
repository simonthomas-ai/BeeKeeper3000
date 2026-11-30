"""Shared fail-closed path checks for sensitive SQLite backups.

These checks reject lexical parent traversal before normalization, linked path
components, non-regular database/sidecar files and multiply-linked files.
They reduce path redirection risk but do not provide a race-free openat/O_NOFOLLOW
guarantee against a process that can concurrently modify the private directory.
"""
from __future__ import annotations

import os
import stat
from pathlib import Path


class UnsafeBackupPath(ValueError):
    """A backup path is linked, aliased, special, or cannot be inspected safely."""


_SQLITE_SIDECARS = ("-wal", "-shm", "-journal")


def _is_link_or_junction(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        is_junction = getattr(path, "is_junction", None)
        return bool(is_junction()) if callable(is_junction) else False
    except OSError as exc:
        raise UnsafeBackupPath("backup path components could not be inspected") from exc


def reject_link_components(path: str | os.PathLike) -> Path:
    """Return an absolute lexical path after rejecting traversal and linked components."""
    candidate = Path(path).expanduser()
    # abspath() normalizes away '..'. Reject it first so a preceding symlink
    # cannot disappear before the component walk.
    if ".." in candidate.parts:
        raise UnsafeBackupPath("backup path must not contain parent traversal")
    try:
        absolute = Path(os.path.abspath(os.fspath(candidate)))
    except (OSError, TypeError, ValueError) as exc:
        raise UnsafeBackupPath("backup path could not be normalized safely") from exc
    for component in (absolute, *absolute.parents):
        if _is_link_or_junction(component):
            raise UnsafeBackupPath("backup path must not traverse symbolic links or junctions")
    return absolute


def validate_sqlite_storage(path: str | os.PathLike) -> Path:
    """Require a regular, single-link database and safe existing SQLite sidecars."""
    database = reject_link_components(path)
    candidates = (database, *(Path(f"{database}{suffix}") for suffix in _SQLITE_SIDECARS))
    for index, candidate in enumerate(candidates):
        candidate = reject_link_components(candidate)
        try:
            details = candidate.lstat()
        except FileNotFoundError:
            if index == 0:
                raise
            continue
        except OSError as exc:
            raise UnsafeBackupPath("SQLite backup files could not be inspected safely") from exc
        if not stat.S_ISREG(details.st_mode):
            raise UnsafeBackupPath("SQLite database and sidecars must be regular files")
        if details.st_nlink != 1:
            raise UnsafeBackupPath("SQLite database and sidecars must not be hard-linked")
    return database
