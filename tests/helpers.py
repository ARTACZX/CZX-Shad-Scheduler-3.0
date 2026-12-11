"""MOCKED Shad server for unit tests. Nothing here talks to the real service."""
import tempfile
import time
import unittest
from pathlib import Path

from core.account_manager import AccountManager
from core.client import ShadAdapter
from core.errors import AppError
from core.message_manager import MessageManager
from core.scheduler import ServiceEngine
from database.db import Database
from modules.auto_poll import AutoPoll
from modules.group_manager import GroupManager

G1, G2 = "g0" + "a" * 30, "g0" + "b" * 30


class FakeServer:
    def __init__(self):
        self.scheduled = {}   # (user, guid) -> [items]
        self.next_id = 100
        self.page_size = 0    # 0 = no pagination
        self.fail = {}        # (user, method) -> exception or "none"
        self.revoked = []
        self.messages = {}    # guid -> chat messages
        self.polls = {}       # (user, poll_id) -> status
        self.votes = []


class FakeClient:
    def __init__(self, server, user):
        self.server, self.user, self.closed = server, user, False
        self.connection = object()

    def _check(self, name):
        failure = self.server.fail.get((self.user, name))
        if isinstance(failure, BaseException):
            raise failure
        return failure != "none"

    async def get_me(self, refresh=False):
        return {"user": {"user_guid": self.user}}

    async def get_chats(self, all_pages=True):
        self._check("get_chats")
        return {"chats": [{"object_guid": g, "abs_object": {"type": "Group", "title": t},
                           "access": ["SendMessages"]} for g, t in ((G1, "One"), (G2, "Two"))]}

    async def send_message(self, chat, text, schedule_time):
        if not self._check("send_message"):
            return None
        self.server.next_id += 1
        item = {"message_id": str(self.server.next_id), "text": text.strip(),
                "scheduled_time": schedule_time, "time": int(time.time())}
        self.server.scheduled.setdefault((self.user, chat), []).append(item)
        return {"message_update": {"message_id": item["message_id"]},
                "chat_update": {"chat": {"last_message": {"message_id": "999"}}}}

    async def get_scheduled_messages(self, chat, start_id=None):
        if not self._check("get_scheduled_messages"):
            return None
        items = self.server.scheduled.get((self.user, chat), [])
        size = self.server.page_size
        if not size:
            return {"messages": list(items)}
        start = int(start_id or 0)
        more = start + size < len(items)
        return {"messages": items[start:start + size], "has_continue": more, "next_start_id": str(start + size)}

    async def delete_message(self, chat, message_id, type):
        self._check("delete_message")
        key = (self.user, chat)
        self.server.scheduled[key] = [m for m in self.server.scheduled.get(key, [])
                                      if m["message_id"] != message_id]
        return {}

    async def send_now_scheduled_message(self, chat, message_id):
        return await self.delete_message(chat, message_id, "Scheduled")

    async def get_last_messages(self, chat, limit=100):
        self._check("get_last_messages")
        return {"messages": self.server.messages.get(chat, [])}

    async def get_poll_status(self, poll_id):
        self._check("get_poll_status")
        return {"poll_status": dict(self.server.polls.get((self.user, poll_id),
                                                          {"state": "Open", "selection_index": -1}))}

    async def vote_poll(self, poll_id, selection_index):
        if not self._check("vote_poll"):
            return None
        self.server.votes.append((self.user, poll_id, selection_index))
        self.server.polls[(self.user, poll_id)] = {"state": "Open", "selection_index": selection_index}
        return {}

    async def logout(self, confirm=True):
        assert confirm is False
        if not self._check("logout"):
            return None
        self.server.revoked.append(self.user)
        return {}

    async def close(self):
        self.closed = True


class Base(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.server = FakeServer()
        self.users = {}  # session file name -> user guid
        self.boot()

    def boot(self):
        """(Re)start the application on the same data directory."""
        self.db = Database(self.dir / "scheduler.db")
        self.accounts = AccountManager(self.db, self.dir, self.connector, self.login)
        self.messages = MessageManager(self.db, self.accounts, interval=0)
        self.groups = GroupManager(self.db, self.accounts)
        self.poll = AutoPoll(self.db, self.accounts)
        self.engine = ServiceEngine(self.db, self.accounts, self.messages, self.poll, tick=0.01)

    async def restart(self):
        await self.engine.stop_all()
        await self.accounts.close_all()
        self.db.close()
        self.boot()

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    async def connector(self, base):
        if not Path(f"{base}.max").exists():
            raise AppError("no session", "auth_expired")
        return ShadAdapter(FakeClient(self.server, self.users[base.name]))

    async def login(self, base):
        self.users.setdefault(base.name, f"u{len(self.users)}")
        Path(f"{base}.max").write_text(self.users[base.name])

    async def account(self, name):
        account_id = self.accounts.add(name)
        await self.accounts.login(account_id)
        return account_id

    def user(self, account_id):
        return self.users[account_id]

    def later(self, hours):
        return int(time.time()) + hours * 3600

    def server_texts(self, account_id, guid=G1):
        return [m["text"] for m in self.server.scheduled.get((self.user(account_id), guid), [])]
