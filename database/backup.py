"""Verified SQLite backups and restore.

A backup is written with SQLite's online backup API (consistent even in WAL
mode), then opened read-only and checked with ``PRAGMA integrity_check``. A
backup that cannot be verified is deleted and reported as an error: the caller
must never proceed as if it existed.
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Optional


class BackupError(Exception):
    """A backup could not be created, verified or restored."""


def _open_readonly(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def _tables(conn: sqlite3.Connection) -> set:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def verify(path: Path, expected_version: Optional[int] = None,
           expected_tables: Optional[set] = None) -> None:
    """Raise BackupError unless ``path`` is a readable, intact SQLite database."""
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        raise BackupError(f"backup file missing or empty: {path.name}")
    try:
        conn = _open_readonly(path)
        try:
            result = conn.execute("PRAGMA integrity_check").fetchall()
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = _tables(conn)
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        raise BackupError(f"backup is not a valid database ({path.name}): {exc}") from exc
    if result != [("ok",)]:
        raise BackupError(f"integrity check failed for {path.name}: {result[:3]}")
    if expected_version is not None and version != expected_version:
        raise BackupError(f"backup version {version} != expected {expected_version} ({path.name})")
    if expected_tables is not None and not expected_tables <= tables:
        raise BackupError(f"backup is missing tables {sorted(expected_tables - tables)} ({path.name})")


def _unique_name(db_path: Path, label: str) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%SZ", time.gmtime())
    candidate = db_path.with_name(f"{db_path.name}.{label}.{stamp}.bak")
    counter = 1
    while candidate.exists():  # never overwrite an earlier backup
        candidate = db_path.with_name(f"{db_path.name}.{label}.{stamp}-{counter}.bak")
        counter += 1
    return candidate


def create_verified(conn: sqlite3.Connection, db_path: Path, label: str) -> Path:
    """Back up the open connection next to ``db_path`` and verify the copy.

    ``label`` becomes part of the file name, e.g. ``scheduler.db.v1.20261211-101500.bak``
    (matched by the ``*.db.v*.bak`` rule in .gitignore).
    """
    target = _unique_name(Path(db_path), label)
    expected_version = conn.execute("PRAGMA user_version").fetchone()[0]
    expected_tables = _tables(conn)
    try:
        dest = sqlite3.connect(target)
        try:
            conn.backup(dest)
            # One self-contained file: no -wal/-shm companions that could be lost when copying.
            dest.execute("PRAGMA journal_mode = DELETE")
        finally:
            dest.close()
        verify(target, expected_version, expected_tables)
    except (sqlite3.Error, OSError, BackupError) as exc:
        target.unlink(missing_ok=True)
        raise BackupError(f"backup failed: {exc}") from exc
    return target


def restore(backup_path: Path, db_path: Path) -> Path:
    """Replace ``db_path`` with a verified backup. The application must be closed.

    The current database is first backed up itself (``pre-restore``), so a
    restore can always be undone. Returns the path of that safety copy.
    """
    backup_path, db_path = Path(backup_path), Path(db_path)
    verify(backup_path)
    safety = None
    if db_path.exists():
        current = sqlite3.connect(db_path)
        try:
            safety = create_verified(current, db_path, "pre-restore")
        finally:
            current.close()
    try:
        source = _open_readonly(backup_path)
        dest = sqlite3.connect(db_path)
        try:
            source.backup(dest)
        finally:
            dest.close()
            source.close()
        verify(db_path)
    except (sqlite3.Error, BackupError) as exc:
        raise BackupError(f"restore failed; the previous database is saved as {safety}: {exc}") from exc
    return safety
