import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core.account_manager import AccountManager
from core.legacy import import_legacy
from database.db import MIGRATIONS, Database
from utils.logger import redact


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_upgrade_keeps_data_and_makes_backup(self):
        migrations = self.dir / "m"
        shutil.copytree(MIGRATIONS, migrations)
        db = Database(self.dir / "s.db", migrations)
        db.set_setting("k", "مقدار")
        db.close()
        current = Database(self.dir / "s.db", migrations).version
        (migrations / "099_test.sql").write_text("ALTER TABLE accounts ADD COLUMN extra TEXT;")
        db = Database(self.dir / "s.db", migrations)
        self.assertEqual(db.get_setting("k"), "مقدار")
        self.assertEqual(db.version, 99)
        db.close()
        # v3: timestamped, verified backup instead of a fixed name that could be overwritten
        self.assertEqual(len(list(self.dir.glob(f"s.db.v{current}.*.bak"))), 1)

    def test_v1_import_copies_session_group_and_history(self):
        (self.dir / "shad_scheduler.max").write_bytes(b"session")
        (self.dir / "config.json").write_text(json.dumps({
            "selected_group": {"title": "گروه", "guid": "g1", "can_send": True},
            "scheduled_history": [{"message_id": "1", "group_guid": "g1", "when_ts": 2e9, "preview": "p"}]},
            ensure_ascii=False), encoding="utf-8")
        db = Database(self.dir / "s.db")
        accounts = AccountManager(db, self.dir)
        with mock.patch.dict(os.environ, {"DARKOB_SESSION_DIR": str(self.dir / "none")}):
            self.assertTrue(import_legacy(db, accounts, self.dir))
            self.assertEqual(import_legacy(db, accounts, self.dir), "")
        self.assertTrue((self.dir / "shad_scheduler.max").exists())  # original untouched
        self.assertEqual(db.one("SELECT title FROM groups")["title"], "گروه")
        self.assertEqual(db.one("SELECT origin FROM scheduled_messages")["origin"], "legacy")
        db.close()

    def test_redaction(self):
        text = redact("phone 09123456789 auth=" + "q" * 32 + " pass_key: secret")
        for secret in ("09123456789", "q" * 32, "secret"):
            self.assertNotIn(secret, text)
