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


def _reject_writable_ancestors(path: Path) -> None:
    """Reject existing group/world-writable directories unless sticky-bit protected."""
    if os.name != "posix":
        return
    for component in (path, *path.parents):
        try:
            details = component.lstat()
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise UnsafeBackupPath("backup directory permissions could not be inspected") from exc
        if not stat.S_ISDIR(details.st_mode):
            continue
        writable = details.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
        sticky = details.st_mode & stat.S_ISVTX
        if writable and not sticky:
            raise UnsafeBackupPath(
                "backup path must not traverse group/world-writable directories without a sticky bit"
            )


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
    _reject_writable_ancestors(absolute)
    return absolute


def validate_sqlite_storage(
    path: str | os.PathLike, *, allow_missing: bool = False
) -> Path:
    """Require a regular, single-link database and safe existing SQLite sidecars.

    When allow_missing is true, an absent database is permitted only if none of
    its SQLite sidecars exist. This is intended for a first-open preflight.
    """
    database = reject_link_components(path)
    candidates = (database, *(Path(f"{database}{suffix}") for suffix in _SQLITE_SIDECARS))
    database_missing = False
    for index, candidate in enumerate(candidates):
        candidate = reject_link_components(candidate)
        try:
            details = candidate.lstat()
        except FileNotFoundError:
            if index == 0:
                if not allow_missing:
                    raise
                database_missing = True
            continue
        except OSError as exc:
            raise UnsafeBackupPath("SQLite storage files could not be inspected safely") from exc
        if database_missing:
            raise UnsafeBackupPath("orphaned SQLite sidecar exists without its database")
        if not stat.S_ISREG(details.st_mode):
            raise UnsafeBackupPath("SQLite database and sidecars must be regular files")
        if details.st_nlink != 1:
            raise UnsafeBackupPath("SQLite database and sidecars must not be hard-linked")
    return database


def prepare_sqlite_storage(path: str | os.PathLike) -> Path:
    """Validate a SQLite target and exclusively pre-create it with mode 0600 on POSIX.

    O_EXCL prevents following a final-component symlink introduced between the
    preflight and file creation. Parent-directory races still require a private
    service-owned directory and are not claimed to be fully race-free.
    """
    database = reject_link_components(path)
    validate_sqlite_storage(database, allow_missing=True)
    try:
        database.lstat()
    except FileNotFoundError:
        if os.name == "posix":
            nofollow = getattr(os, "O_NOFOLLOW", None)
            if nofollow is None:
                raise UnsafeBackupPath("safe exclusive SQLite file creation is unavailable")
            flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | nofollow
            try:
                descriptor = os.open(os.fspath(database), flags, 0o600)
            except FileExistsError:
                # A concurrent creator won; the final validation below decides
                # whether the created object is acceptable.
                pass
            else:
                os.close(descriptor)
    return validate_sqlite_storage(database, allow_missing=(os.name != "posix"))
