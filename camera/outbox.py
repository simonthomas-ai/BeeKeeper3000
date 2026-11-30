"""Bounded, persistent metadata-only SQLite outbox and detection cooldowns."""
from __future__ import annotations

import json
import math
import os
import sqlite3
import stat
import time
from contextlib import contextmanager
from pathlib import Path


class OutboxError(RuntimeError):
    pass


class OutboxFull(OutboxError):
    pass


def _is_link_or_junction(path: Path) -> bool:
    """Return whether a path component is a symlink or, where supported, junction."""
    try:
        if path.is_symlink():
            return True
        is_junction = getattr(path, "is_junction", None)
        return bool(is_junction()) if callable(is_junction) else False
    except OSError as exc:
        raise ValueError("outbox path components could not be inspected") from exc


def _reject_link_components(path: str | Path) -> Path:
    """Normalize an outbox path lexically and reject linked path components.

    Do not call Path.resolve() before this check: resolve() follows links and
    hides the very path component that must be rejected.
    """
    candidate = Path(path).expanduser()
    # Reject parent traversal before abspath() normalizes away components.
    # Otherwise "symlink/../file" could hide the symlink from the later walk.
    if ".." in candidate.parts:
        raise ValueError("outbox path must not contain parent traversal")
    absolute = Path(os.path.abspath(os.fspath(candidate)))
    for component in (absolute, *absolute.parents):
        if _is_link_or_junction(component):
            raise ValueError("outbox path must not traverse symbolic links or junctions")
    return absolute


def _reject_unsafe_existing_file(path: Path) -> None:
    """Reject non-regular or multiply-linked SQLite files before opening them."""
    try:
        details = path.lstat()
    except FileNotFoundError:
        return
    except OSError as exc:
        raise ValueError("outbox files could not be inspected safely") from exc
    if not stat.S_ISREG(details.st_mode):
        raise ValueError("outbox database and SQLite sidecars must be regular files")
    if details.st_nlink != 1:
        raise ValueError("outbox database and SQLite sidecars must not be hard-linked")


class SQLiteOutbox:
    def __init__(self, path: str, *, max_rows: int = 10_000):
        if not isinstance(path, str) or not path.strip():
            raise ValueError("outbox database path is required")
        if type(max_rows) is not int or not 1 <= max_rows <= 1_000_000:
            raise ValueError("max_rows must be between 1 and 1000000")
        target = _reject_link_components(path)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Re-check after directory creation and before SQLite opens the path.
        target = _reject_link_components(target)
        self.path = str(target)
        self.max_rows = max_rows
        if os.name == "posix":
            details = target.parent.stat()
            if details.st_uid != os.getuid():
                raise PermissionError("outbox directory must belong to the service account")
            os.chmod(target.parent, 0o700)
        self._initialize()
        self._secure()

    def _validate_storage_paths(self):
        """Fail closed on linked, special, or multiply-linked DB and sidecar paths."""
        for name in (
            self.path,
            self.path + "-wal",
            self.path + "-shm",
            self.path + "-journal",
        ):
            candidate = _reject_link_components(name)
            _reject_unsafe_existing_file(candidate)

    def _secure(self):
        # Validate before chmod: chmod follows hard links and could otherwise
        # change permissions on an unrelated file sharing the same inode.
        self._validate_storage_paths()
        if os.name == "posix":
            for file in (self.path, self.path + "-wal", self.path + "-shm", self.path + "-journal"):
                try:
                    os.chmod(file, 0o600)
                except FileNotFoundError:
                    pass

    def _connect(self):
        # Check both before and immediately after SQLite opens the path. This
        # blocks pre-existing hard-link/special-file aliases; it is not a
        # race-free openat/O_NOFOLLOW guarantee against a concurrent writer.
        self._validate_storage_paths()
        db = sqlite3.connect(self.path, timeout=5)
        try:
            self._validate_storage_paths()
            db.execute("PRAGMA busy_timeout=5000")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA secure_delete=ON")
        except Exception:
            db.close()
            raise
        return db

    @contextmanager
    def _connection(self):
        """Commit/rollback the SQLite transaction and always close the handle.

        sqlite3.Connection as a context manager does not close the connection;
        explicit close is required for deterministic cleanup on Windows.
        """
        db = self._connect()
        try:
            with db:
                yield db
        finally:
            db.close()

    def _initialize(self):
        with self._connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS outbox (
                event_id TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS detection_cooldowns (
                species TEXT NOT NULL,
                prey_detected INTEGER NOT NULL CHECK (prey_detected IN (0, 1)),
                last_emitted_epoch REAL NOT NULL,
                PRIMARY KEY (species, prey_detected)
            )""")
        self._secure()

    @staticmethod
    def _canonical_event(event: dict) -> tuple[str, str]:
        if not isinstance(event, dict) or set(event) != {
            "id", "observed_at", "station_id", "species", "confidence",
            "prey_detected", "origin",
        }:
            raise ValueError("outbox accepts only the strict camera source event schema")
        if event.get("origin") != "camera":
            raise ValueError("camera outbox accepts only explicit origin=camera")
        canonical = json.dumps(
            event, ensure_ascii=False, allow_nan=False,
            sort_keys=True, separators=(",", ":")
        )
        event_id = event.get("id")
        if not isinstance(event_id, str) or not event_id:
            raise ValueError("event id is required")
        species = event.get("species")
        if not isinstance(species, str) or not species.strip() or len(species) > 160:
            raise ValueError("event species must be a non-empty label of at most 160 characters")
        if type(event.get("prey_detected")) is not bool:
            raise ValueError("prey_detected must be boolean")
        return event_id, canonical

    def enqueue(self, event: dict) -> bool:
        """Insert an event without applying a detection cooldown."""
        event_id, canonical = self._canonical_event(event)
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT payload_json FROM outbox WHERE event_id=?", (event_id,)
            ).fetchone()
            if existing:
                if existing[0] != canonical:
                    raise OutboxError("event ID collision with different payload")
                return False
            count = int(db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0])
            if count >= self.max_rows:
                raise OutboxFull("outbox is full; pending events were not deleted")
            db.execute(
                "INSERT INTO outbox(event_id,payload_json) VALUES(?,?)",
                (event_id, canonical),
            )
        self._secure()
        return True

    def enqueue_if_due(
        self,
        event: dict,
        *,
        cooldown_seconds: float,
        now_epoch: float | None = None,
    ) -> bool:
        """Atomically apply a persistent species cooldown and enqueue an event."""
        event_id, canonical = self._canonical_event(event)
        if (
            isinstance(cooldown_seconds, bool)
            or not isinstance(cooldown_seconds, (int, float))
            or not math.isfinite(float(cooldown_seconds))
            or not 0 <= float(cooldown_seconds) <= 86_400
        ):
            raise ValueError("cooldown_seconds must be finite and between 0 and 86400")
        current = time.time() if now_epoch is None else now_epoch
        if (
            isinstance(current, bool)
            or not isinstance(current, (int, float))
            or not math.isfinite(float(current))
            or current < 0
        ):
            raise ValueError("now_epoch must be a finite non-negative timestamp")

        species = event["species"].strip()
        prey = int(event["prey_detected"])
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            last = db.execute(
                "SELECT last_emitted_epoch FROM detection_cooldowns "
                "WHERE species=? AND prey_detected=?",
                (species, prey),
            ).fetchone()
            # A backwards clock adjustment deliberately keeps the cooldown active.
            if last is not None and float(current) - float(last[0]) < float(cooldown_seconds):
                return False

            existing = db.execute(
                "SELECT payload_json FROM outbox WHERE event_id=?", (event_id,)
            ).fetchone()
            if existing:
                if existing[0] != canonical:
                    raise OutboxError("event ID collision with different payload")
                return False

            count = int(db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0])
            if count >= self.max_rows:
                raise OutboxFull("outbox is full; pending events were not deleted")

            db.execute(
                "INSERT INTO outbox(event_id,payload_json) VALUES(?,?)",
                (event_id, canonical),
            )
            db.execute(
                """INSERT INTO detection_cooldowns
                   (species,prey_detected,last_emitted_epoch) VALUES(?,?,?)
                   ON CONFLICT(species,prey_detected) DO UPDATE
                   SET last_emitted_epoch=excluded.last_emitted_epoch""",
                (species, prey, float(current)),
            )
        self._secure()
        return True

    def pending(self, limit: int = 100) -> list[dict]:
        if type(limit) is not int or not 1 <= limit <= 1000:
            raise ValueError("pending limit must be between 1 and 1000")
        with self._connection() as db:
            rows = db.execute(
                "SELECT payload_json FROM outbox ORDER BY created_at,event_id LIMIT ?",
                (limit,),
            ).fetchall()
        self._secure()
        try:
            return [json.loads(row[0]) for row in rows]
        except json.JSONDecodeError as exc:
            raise OutboxError("stored outbox row is corrupt") from exc

    def acknowledge(self, event_id: str) -> bool:
        if not isinstance(event_id, str) or not event_id:
            raise ValueError("event_id is required")
        with self._connection() as db:
            cursor = db.execute("DELETE FROM outbox WHERE event_id=?", (event_id,))
        self._secure()
        return cursor.rowcount == 1

    def count(self) -> int:
        with self._connection() as db:
            result = int(db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0])
        self._secure()
        return result
