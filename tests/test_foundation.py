"""Phase 1 (Foundation): verified backups/migrations, atomic history, event bus,
event store, structured logging, service registry, application wiring."""
import asyncio
import json
import logging
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.application import Application
from core.event_bus import EventBus
from core.service_registry import ServiceRegistry
from database import backup
from database.db import MIGRATIONS, Database, MigrationError
from utils.logger import JsonFormatter, sanitize

from tests.helpers import G1, Base


class TempDir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.migrations = self.dir / "m"
        shutil.copytree(MIGRATIONS, self.migrations)

    def tearDown(self):
        self.tmp.cleanup()

    def make_db(self):
        db = Database(self.dir / "s.db", self.migrations)
        db.set_setting("k", "مقدار")
        return db


class BackupAndMigrationTests(TempDir):
    def test_backup_is_verified_and_never_overwritten(self):
        db = self.make_db()
        first, second = db.backup_now(), db.backup_now()
        self.assertNotEqual(first, second)
        backup.verify(first, db.version)
        db.close()

    def test_corrupt_backup_is_rejected(self):
        bad = self.dir / "bad.bak"
        bad.write_bytes(b"not a database" * 100)
        with self.assertRaises(backup.BackupError):
            backup.verify(bad)

    def test_regression_H3_unverifiable_backup_blocks_migration(self):
        self.make_db().close()
        (self.migrations / "099_x.sql").write_text("ALTER TABLE accounts ADD COLUMN x TEXT;")
        with mock.patch.object(backup, "verify", side_effect=backup.BackupError("broken copy")):
            with self.assertRaises(MigrationError):
                Database(self.dir / "s.db", self.migrations)
        conn = sqlite3.connect(self.dir / "s.db")
        self.assertNotEqual(conn.execute("PRAGMA user_version").fetchone()[0], 99)
        self.assertFalse(any(r[1] == "x" for r in conn.execute("PRAGMA table_info(accounts)")))
        self.assertEqual(list(self.dir.glob("s.db.v*.bak")), [])  # failed copy removed
        conn.close()

    def test_failed_migration_rolls_back_and_keeps_a_usable_backup(self):
        before = self.make_db()
        version = before.version
        before.close()
        (self.migrations / "099_bad.sql").write_text("ALTER TABLE accounts ADD COLUMN x TEXT;\nNOT SQL;")
        with self.assertRaises(MigrationError) as caught:
            Database(self.dir / "s.db", self.migrations)
        self.assertIn("rolled back", str(caught.exception))
        (self.migrations / "099_bad.sql").unlink()
        db = Database(self.dir / "s.db", self.migrations)
        self.assertEqual((db.version, db.get_setting("k")), (version, "مقدار"))
        db.close()
        [saved] = self.dir.glob(f"s.db.v{version}.*.bak")
        backup.verify(saved, version)

    def test_duplicate_migration_numbers_are_refused(self):
        (self.migrations / "001_again.sql").write_text("SELECT 1;")
        with self.assertRaises(MigrationError):
            Database(self.dir / "s.db", self.migrations)

    def test_database_newer_than_app_is_not_touched(self):
        self.make_db().close()
        conn = sqlite3.connect(self.dir / "s.db")
        conn.execute("PRAGMA user_version = 999")
        conn.close()
        with self.assertRaises(MigrationError):
            Database(self.dir / "s.db", self.migrations)
        conn = sqlite3.connect(self.dir / "s.db")
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 999)
        conn.close()

    def test_restore_brings_data_back_and_saves_the_current_db(self):
        db = self.make_db()
        saved = db.backup_now()
        db.set_setting("k", "changed")
        db.close()
        safety = backup.restore(saved, self.dir / "s.db")
        db = Database(self.dir / "s.db", self.migrations)
        self.assertEqual(db.get_setting("k"), "مقدار")
        db.close()
        conn = sqlite3.connect(safety)
        self.assertIn("changed", conn.execute("SELECT value FROM app_settings WHERE key='k'").fetchone()[0])
        conn.close()

    def test_v2_database_upgrades_with_indexes_and_events_table(self):
        only_v1 = self.dir / "v1"
        only_v1.mkdir()
        shutil.copy(MIGRATIONS / "001_initial.sql", only_v1)
        old = Database(self.dir / "s.db", only_v1)
        old.set_setting("k", 1)
        old.close()
        db = Database(self.dir / "s.db")
        names = {r[0] for r in db.all("SELECT name FROM sqlite_master")}
        self.assertTrue({"app_events", "ix_message_events_ref", "ix_messages_account_status"} <= names)
        self.assertEqual(db.get_setting("k"), 1)
        self.assertIsNotNone(db.last_backup)
        db.close()


class TransactionTests(TempDir):
    def test_on_commit_runs_after_commit_and_is_dropped_on_rollback(self):
        db = self.make_db()
        ran = []
        db.on_commit(lambda: ran.append("now"))
        with db.transaction():
            db.on_commit(lambda: ran.append("outer"))
            with self.assertRaises(ValueError), db.atomic():
                db.on_commit(lambda: ran.append("inner"))
                db.set_setting("k", "inner")
                raise ValueError
            self.assertEqual(ran, ["now"])
        self.assertEqual(ran, ["now", "outer"])
        self.assertEqual(db.get_setting("k"), "مقدار")  # savepoint undone
        db.close()


class MessageHistoryTests(Base):
    async def asyncSetUp(self):
        self.a = await self.account("A")

    def statuses(self, ref):
        return [e["status"] for e in self.messages.events(ref)]

    async def test_regression_M2_claim_is_recorded(self):
        ref = self.messages.create(self.a, G1, "x", self.later(1), "queued")
        await self.messages.register_many([ref])
        self.assertEqual(self.statuses(ref), ["queued", "registering", "registered"])

    async def test_regression_M1_status_and_event_are_atomic(self):
        ref = self.messages.create(self.a, G1, "x", self.later(1))
        real = self.db.execute

        def failing(sql, params=()):
            if sql.startswith("INSERT INTO message_events"):
                raise sqlite3.OperationalError("disk full (simulated)")
            return real(sql, params)

        with mock.patch.object(self.db, "execute", failing):
            with self.assertRaises(sqlite3.OperationalError):
                self.messages.queue([ref])
        self.assertEqual(self.messages.get(ref)["status"], "draft")
        self.assertEqual(self.statuses(ref), ["draft"])

    async def test_regression_L4_unknown_column_is_refused(self):
        ref = self.messages.create(self.a, G1, "x", self.later(1))
        with self.assertRaises(ValueError):
            self.messages._set(ref, "draft", **{"status=status--": 1})


class EventBusTests(unittest.IsolatedAsyncioTestCase):
    async def test_failing_subscriber_is_isolated(self):
        bus, seen = EventBus(), []
        bus.subscribe("x", lambda e: 1 / 0)
        bus.subscribe("x", lambda e: seen.append(e.payload["n"]))
        bus.subscribe("*", lambda e: seen.append("all"))
        with self.assertLogs("czx", logging.ERROR):
            bus.publish("x", n=1)
        self.assertEqual((seen, bus.errors), ([1, "all"], 1))

    async def test_async_handler_and_unsubscribe(self):
        bus, seen = EventBus(), []

        async def handler(event):
            await asyncio.sleep(0)
            seen.append(event.type)

        unsubscribe = bus.subscribe("y", handler)
        bus.publish("y")
        await bus.drain()
        unsubscribe()
        bus.publish("y")
        await bus.drain()
        self.assertEqual(seen, ["y"])

    async def test_event_payload_is_read_only(self):
        event = EventBus().publish("z", a=1)
        with self.assertRaises(TypeError):
            event.payload["a"] = 2


class ApplicationTests(Base):
    """The real wiring (Application.build) against the mocked server."""

    def boot(self):
        self.app = Application.build(self.dir, connector=self.connector, login_func=self.login, tick=0.01)
        self.db, self.accounts, self.messages = self.app.db, self.app.accounts, self.app.messages
        self.groups, self.poll, self.engine = self.app.groups, self.app.auto_poll, self.app.engine

    async def asyncTearDown(self):
        await self.app.shutdown()

    def tearDown(self):
        self.tmp.cleanup()

    async def test_registry_and_persisted_events(self):
        self.assertEqual(list(self.app.registry),
                         sorted(["db", "bus", "events", "accounts", "groups", "messages", "auto_poll", "engine"]))
        a = await self.account("A")
        ref = self.messages.create(a, G1, "x", self.later(1), "queued")
        await self.messages.register_many([ref])
        changes = [json.loads(r["payload"])["status"]
                   for r in reversed(self.app.events.recent(event_type="message.status_changed"))]
        self.assertEqual(changes, ["queued", "registering", "registered"])
        self.assertTrue(self.app.events.recent(event_type="account.auth_state", account_id=a))

    async def test_rolled_back_change_publishes_nothing(self):
        a = await self.account("A")
        seen = []
        self.app.bus.subscribe("message.status_changed", seen.append)
        with self.assertRaises(RuntimeError), self.db.transaction():
            self.messages.create(a, G1, "x", self.later(1))
            raise RuntimeError
        self.assertEqual(seen, [])

    async def test_removing_an_account_removes_its_events(self):
        a = await self.account("A")
        self.messages.create(a, G1, "x", self.later(1))
        await self.accounts.remove(a, "A")
        self.assertEqual(self.app.events.recent(account_id=a), [])
        self.assertTrue(self.app.events.recent(event_type="account.removed"))

    async def test_service_events(self):
        a = await self.account("A")
        self.engine.start(a)
        await asyncio.sleep(0.05)
        await self.engine.stop(a)
        types = [r["type"] for r in self.app.events.recent(account_id=a)]
        self.assertIn("service.started", types)
        self.assertIn("service.stopped", types)


class LoggingAndRegistryTests(unittest.TestCase):
    def test_json_log_is_valid_and_redacted(self):
        record = logging.LogRecord("czx", logging.ERROR, __file__, 1, "phone 09123456789", None, None)
        record.fields = {"account": "a1", "auth": "secret", "detail": "pass_key: hunter2"}
        line = JsonFormatter().format(record)
        entry = json.loads(line)
        self.assertEqual(entry["account"], "a1")
        for secret in ("09123456789", "secret", "hunter2"):
            self.assertNotIn(secret, line)

    def test_sanitize_drops_sensitive_keys(self):
        self.assertEqual(sanitize({"phone_number": "0912", "nested": {"private_key": "k", "ok": 1}}),
                         {"nested": {"ok": 1}})

    def test_registry(self):
        registry = ServiceRegistry()
        registry.register("x", 1)
        self.assertEqual(registry.get("x", int), 1)
        with self.assertRaises(ValueError):
            registry.register("x", 2)
        with self.assertRaises(KeyError):
            registry.get("missing")
        with self.assertRaises(TypeError):
            registry.get("x", str)


class NestedTransactionTests(TempDir):
    def test_regression_nested_transaction_calls_do_not_crash(self):
        """v2.1.0 raised 'cannot start a transaction within a transaction' on nesting."""
        db = self.make_db()
        with db.transaction():
            with db.transaction():
                db.set_setting("k", "nested")
        self.assertEqual(db.get_setting("k"), "nested")
        db.close()


class BackupFileTests(TempDir):
    def test_backup_is_a_single_self_contained_file(self):
        db = self.make_db()
        saved = db.backup_now()
        backup.verify(saved)
        db.close()
        self.assertEqual([p.name for p in self.dir.glob(saved.name + "*")], [saved.name])
