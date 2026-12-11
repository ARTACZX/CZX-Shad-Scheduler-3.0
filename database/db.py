"""SQLite persistence with numbered, verified migrations (PRAGMA user_version).

Upgrade procedure for an existing database (see database/backup.py):
1. verified backup (online backup API + integrity_check) -- refuse to migrate if it fails;
2. each migration in its own transaction -- rolled back on any error;
3. post-migration verification: integrity, foreign keys, version, required tables.
"""
from __future__ import annotations

import itertools
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator, List, Optional

from . import backup

MIGRATIONS = Path(__file__).resolve().parent / "migrations"

# Tables the application code relies on. Checked after every upgrade.
REQUIRED_TABLES = frozenset({
    "accounts", "groups", "scheduled_messages", "message_events", "poll_configs",
    "poll_history", "app_settings", "error_logs",
})


class MigrationError(Exception):
    """The database could not be upgraded safely. User data was not modified."""


def discover(folder: Path) -> List[tuple]:
    """[(version, path)] sorted; duplicate version numbers are an error."""
    found = sorted((int(p.name.split("_")[0]), p) for p in Path(folder).glob("[0-9]*.sql"))
    versions = [v for v, _ in found]
    duplicates = sorted({v for v in versions if versions.count(v) > 1})
    if duplicates:
        raise MigrationError(f"duplicate migration numbers: {duplicates}")
    return found


class Database:
    def __init__(self, path: Path, migrations: Path = MIGRATIONS):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, isolation_level=None, timeout=10)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self._after_commit: List[Callable[[], None]] = []
        self._savepoints = itertools.count(1)
        self.last_backup: Optional[Path] = None
        try:
            self._migrate(migrations)
        except BaseException:
            self.conn.close()
            raise

    # ---------- migrations ----------
    @property
    def version(self) -> int:
        return self.conn.execute("PRAGMA user_version").fetchone()[0]

    def _migrate(self, folder: Path) -> None:
        available = discover(folder)
        latest = available[-1][0] if available else 0
        current = self.version
        if current > latest:
            raise MigrationError(
                f"database schema v{current} is newer than this application supports (v{latest}); "
                "update the application instead of opening this database with an older version")
        pending = [(v, p) for v, p in available if v > current]
        if not pending:
            return
        if current:  # existing user data: verified backup first, or nothing happens
            try:
                self.last_backup = backup.create_verified(self.conn, self.path, f"v{current}")
            except backup.BackupError as exc:
                raise MigrationError(f"upgrade cancelled, no verified backup could be made: {exc}") from exc
        for version, script in pending:
            sql = script.read_text(encoding="utf-8")
            try:
                self.conn.executescript(f"BEGIN;\n{sql}\nPRAGMA user_version = {version};\nCOMMIT;")
            except sqlite3.Error as exc:
                if self.conn.in_transaction:
                    self.conn.execute("ROLLBACK")
                where = f"; backup: {self.last_backup.name}" if self.last_backup else ""
                raise MigrationError(f"migration {script.name} failed and was rolled back "
                                     f"(schema stays v{self.version}){where}: {exc}") from exc
        self._verify_schema(latest, any(p.name == "001_initial.sql" for _, p in available))

    def _verify_schema(self, expected_version: int, check_tables: bool) -> None:
        problems = []
        if [tuple(r) for r in self.conn.execute("PRAGMA integrity_check")] != [("ok",)]:
            problems.append("integrity_check failed")
        if self.conn.execute("PRAGMA foreign_key_check").fetchall():
            problems.append("foreign_key_check reported violations")
        if self.version != expected_version:
            problems.append(f"user_version {self.version} != {expected_version}")
        tables = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if check_tables and not REQUIRED_TABLES <= tables:
            problems.append(f"missing tables {sorted(REQUIRED_TABLES - tables)}")
        if problems:
            where = f" Restore from {self.last_backup.name}." if self.last_backup else ""
            raise MigrationError("schema verification failed after upgrade: " + "; ".join(problems) + where)

    # ---------- transactions ----------
    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """All-or-nothing block. The outermost one is a write transaction
        (BEGIN IMMEDIATE); nested ones are savepoints, so callers can be combined
        freely without "cannot start a transaction within a transaction"."""
        if self.conn.in_transaction:
            name = f"sp{next(self._savepoints)}"
            mark = len(self._after_commit)
            self.conn.execute(f"SAVEPOINT {name}")
            try:
                yield self.conn
            except BaseException:
                self.conn.execute(f"ROLLBACK TO {name}")
                self.conn.execute(f"RELEASE {name}")
                del self._after_commit[mark:]  # callbacks of the undone work must not run
                raise
            self.conn.execute(f"RELEASE {name}")
            return
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self.conn
        except BaseException:
            self.conn.execute("ROLLBACK")
            self._after_commit.clear()
            raise
        self.conn.execute("COMMIT")
        self._run_after_commit()

    atomic = transaction  # name used where nesting is the point

    def on_commit(self, callback: Callable[[], None]) -> None:
        """Run ``callback`` once the current transaction commits (now, if there is none).
        Dropped if the work it belongs to is rolled back."""
        if self.conn.in_transaction:
            self._after_commit.append(callback)
        else:
            callback()

    def _run_after_commit(self) -> None:
        callbacks, self._after_commit = self._after_commit, []
        for callback in callbacks:
            try:
                callback()
            except Exception:  # a listener must never undo or break a committed change
                from utils.logger import log

                log.exception("after-commit callback failed")

    # ---------- queries ----------
    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        return self.conn.execute(sql, params)

    def all(self, sql: str, params: tuple = ()) -> list:
        return self.conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: tuple = ()) -> Optional[sqlite3.Row]:
        return self.conn.execute(sql, params).fetchone()

    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.one("SELECT value FROM app_settings WHERE key=?", (key,))
        return json.loads(row["value"]) if row else default

    def set_setting(self, key: str, value: Any) -> None:
        self.execute("INSERT INTO app_settings(key,value) VALUES(?,?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, json.dumps(value, ensure_ascii=False)))

    def log_error(self, account_id: Optional[str], operation: str, kind: str, detail: str) -> None:
        from utils.logger import log, redact

        detail = redact(detail)[:500]
        log.error("operation failed", extra={"fields": {
            "account": account_id, "operation": operation, "kind": kind, "detail": detail}})
        self.execute("INSERT INTO error_logs(at,account_id,operation,kind,detail) VALUES(?,?,?,?,?)",
                     (int(time.time()), account_id, operation, kind, detail))

    def backup_now(self, label: str = "manual") -> Path:
        """User-requested verified backup of the live database."""
        return backup.create_verified(self.conn, self.path, label)

    def close(self) -> None:
        self.conn.close()
