"""The REAL darkob 1.20.0 client with only its HTTP transport replaced.

Verifies method names, request payloads, encryption, response wrappers, paging
and exceptions. It does NOT verify how the real Shad server behaves.
"""
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

try:
    from darkob.client.core.api import Api
    from darkob.client.core.cipher import Cipher
    from darkob.client.core.session import Session
except ImportError:  # pragma: no cover
    Api = None

from core import client as shad
from core.errors import AppError

GUID = "g0" + "a" * 30
AUTH = "abcdefghijklmnopqrstuvwxyzabcdef"


@unittest.skipIf(Api is None, "darkob is not installed")
class DarkobIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name) / "acc"
        session = Session(str(self.base))
        session.insert("989000000000", AUTH, "u0" + "c" * 30, "agent", Cipher.create_keys()[1])
        session.close()
        self.requests, self.replies = [], {}
        test = self

        async def transport(api, data, max_retries=3, backoff=1.0):
            key = Cipher.passphrase(data.get("tmp_session") or AUTH)  # login uses a temporary key
            request = Cipher.decrypt(data["data_enc"], key=key)
            method = request["method"]
            test.requests.append((method, request["input"]))
            if method == "getUserInfo":
                reply = {"user": {"user_guid": "u0" + "c" * 30}}
            else:
                reply = test.replies.get(method, {})
            if callable(reply):
                reply = reply(request["input"])
            if reply is None:
                return None
            if isinstance(reply, str):
                return {"data_enc": Cipher.encrypt({"status": "ERROR", "status_det": reply}, key=key)}
            return {"data_enc": Cipher.encrypt({"status": "OK", "status_det": "OK", "data": reply}, key=key)}

        async def no_dcs(api, max_retries=3, backoff=1.0):
            api.api_url = "http://invalid.local/"

        for patch in (mock.patch.object(Api, "_http_request", transport),
                      mock.patch.object(Api, "get_dcs", no_dcs)):
            patch.start()
            self.addCleanup(patch.stop)
        self.adapter = await shad.connect_saved(self.base)

    async def asyncTearDown(self):
        await self.adapter.close()
        self.tmp.cleanup()

    def sent(self, method):
        return [i for m, i in self.requests if m == method]

    async def test_schedule_payload_and_id(self):
        self.replies["sendMessage"] = {"message_update": {"message_id": "42"}}
        when = int(time.time()) + 3600
        self.assertEqual(await self.adapter.schedule_text(GUID, " سلام ", when), "42")
        payload = self.sent("sendMessage")[0]
        self.assertEqual((payload["scheduled_time"], payload["is_scheduled"], payload["text"]),
                         (when, True, "سلام"))

    async def test_pagination_of_scheduled_history(self):
        def page(data):
            if data.get("start_id"):
                return {"messages": [{"message_id": "2", "scheduled_time": "2000000000"}]}
            return {"messages": [{"message_id": "1", "scheduled_time": 2000000000}],
                    "has_continue": True, "next_start_id": "n"}

        self.replies["getScheduledHistory"] = page
        items, complete = await self.adapter.list_scheduled(GUID)
        self.assertEqual(([m.message_id for m in items], complete), (["1", "2"], True))
        self.assertEqual(items[1].scheduled_at, 2000000000)

    async def test_other_methods(self):
        await self.adapter.delete_scheduled(GUID, "1")
        self.assertEqual(self.sent("deleteMessages")[0]["type"], "Scheduled")
        await self.adapter.send_now(GUID, "1")
        await self.adapter.vote("p", 1)
        self.assertEqual(self.sent("votePoll")[0], {"poll_id": "p", "selection_index": 1})
        self.replies["getPollStatus"] = {"poll_status": {"state": "Open", "selection_index": -1}}
        self.assertEqual((await self.adapter.poll_status("p"))["selection_index"], -1)
        self.replies["getMessages"] = {"messages": [{"message_id": "3", "text": "t"}]}
        self.assertEqual(len(await self.adapter.recent_messages(GUID)), 1)
        self.assertEqual(await self.adapter.chats(), [])
        await self.adapter.logout()
        self.assertEqual(len(self.sent("logout")), 1)

    async def test_errors(self):
        for reply, kind in ((None, "network"), ("TOO_REQUESTS", "rate_limit"), ("INVALID_AUTH", "auth_expired"),
                            ("INVALID_INPUT", "invalid_input"), ("SOMETHING", "rejected")):
            self.replies["deleteMessages"] = reply
            with self.assertRaises(AppError) as caught:
                await self.adapter.delete_scheduled(GUID, "1")
            self.assertEqual(caught.exception.kind, kind, reply)

    async def test_missing_session_never_prompts(self):
        with mock.patch("builtins.input", side_effect=AssertionError("prompted")):
            with self.assertRaises(AppError):
                await shad.connect_saved(Path(self.tmp.name) / "none")

    async def test_interactive_login_saves_an_independent_session(self):
        self.replies["sendCode"] = {"status": "OK", "phone_code_hash": "h", "send_type": "SMS"}
        # the server rejects the code, so no session may be created
        self.replies["signIn"] = "CODE_IS_EXPIRED"
        base = Path(self.tmp.name) / "new"
        with mock.patch("builtins.input", side_effect=["09120000000", "y", "11111"]), \
                mock.patch("sys.stdout"):
            with self.assertRaises(AppError):
                await shad.interactive_login(base)
        self.assertEqual(len(self.sent("sendCode")), 1)
        self.assertEqual(len(self.sent("signIn")), 1)
        self.assertFalse(Path(f"{base}.max").exists() and Session(str(base)).is_logged_in)
        self.assertTrue(Path(f"{self.base}.max").exists())  # the other session is untouched
