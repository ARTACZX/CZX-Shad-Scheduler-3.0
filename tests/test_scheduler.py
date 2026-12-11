import asyncio
import time

from core.errors import AppError, classify

from tests.helpers import G1, Base


class TooRequests(Exception):
    pass


class NotRegistered(Exception):
    pass


class EngineTests(Base):
    async def asyncSetUp(self):
        self.a, self.b = await self.account("A"), await self.account("B")

    def queue(self, account, text="x"):
        return self.messages.create(account, G1, text, self.later(1), "queued")

    async def wait(self, condition):
        for _ in range(200):
            if condition():
                return
            await asyncio.sleep(0.01)
        self.fail("condition not reached")

    async def test_one_account_failing_does_not_stop_the_other(self):
        self.server.fail[(self.user(self.a), "get_chats")] = ConnectionError("down")
        first, second = self.queue(self.a), self.queue(self.b)
        self.engine.start_all()
        await self.wait(lambda: self.messages.get(second)["status"] == "registered")
        self.assertEqual(self.messages.get(first)["status"], "queued")
        self.assertTrue(self.engine.running(self.a) and self.engine.running(self.b))
        await self.engine.stop(self.a)
        self.assertTrue(self.engine.running(self.b))
        await self.engine.stop_all()

    async def test_expired_session_stops_only_that_service(self):
        self.server.fail[(self.user(self.a), "get_chats")] = NotRegistered()
        self.queue(self.a)
        self.engine.start_all()
        await self.wait(lambda: not self.engine.running(self.a))
        self.assertEqual(self.accounts.status(self.a), "expired")
        self.assertTrue(self.engine.running(self.b))
        await self.engine.stop_all()

    async def test_rate_limit_keeps_the_rest_queued_with_backoff(self):
        self.server.fail[(self.user(self.a), "send_message")] = TooRequests()
        refs = [self.queue(self.a, t) for t in "ab"]
        results = await self.messages.register_many(refs)
        self.assertEqual(list(results.values()), ["queued", "queued"])
        self.assertGreater(self.messages.get(refs[0])["next_attempt_at"], time.time())
        self.assertEqual(self.messages.get(refs[1])["attempts"], 0)

    async def test_overdue_queued_message_is_not_sent_late(self):
        ref = self.queue(self.a)
        self.db.execute("UPDATE scheduled_messages SET scheduled_at=? WHERE id=?", (int(time.time()) - 60, ref))
        await self.messages.register_many([ref])
        self.assertEqual(self.messages.get(ref)["status"], "missed")
        self.assertEqual(self.server_texts(self.a), [])

    async def test_interrupted_registration_becomes_unknown(self):
        ref = self.queue(self.a)
        self.db.execute("UPDATE scheduled_messages SET status='registering' WHERE id=?", (ref,))
        await self.restart()
        self.assertEqual(self.messages.recover_interrupted(), 1)
        self.assertEqual(self.messages.get(ref)["status"], "unknown")

    async def test_invalid_time_and_text(self):
        for text, when in (("x", int(time.time()) - 1), ("  ", self.later(1)), ("a" * 5000, self.later(1))):
            with self.assertRaises(AppError):
                self.messages.create(self.a, G1, text, when)

    async def test_error_classification(self):
        self.assertEqual(classify(TooRequests()).kind, "rate_limit")
        self.assertEqual(classify(NotRegistered()).kind, "auth_expired")
        self.assertEqual(classify(ImportError("no x")).kind, "dependency")
        self.assertTrue(classify(ConnectionError()).maybe_executed)
