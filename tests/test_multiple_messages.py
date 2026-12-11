"""Mandatory regression: registering new messages never loses earlier ones."""
from core.errors import DuplicateError

from tests.helpers import G1, G2, Base


class MultipleMessageTests(Base):
    async def add(self, account, text, hours, guid=G1):
        ref = self.messages.create(account, guid, text, self.later(hours), "queued")
        await self.messages.register_many([ref])
        return ref

    def statuses(self, account=None, guid=None):
        return [(r["text"], r["status"]) for r in self.messages.list(account, guid)]

    async def test_a_b_c_survive_registration_sync_and_restart(self):
        acc = await self.account("A")
        for hours, text in enumerate("ABC", 1):
            await self.add(acc, text, hours)
        expected = [(t, "registered") for t in "ABC"]
        self.assertEqual(self.server_texts(acc), list("ABC"))
        await self.messages.sync(acc, G1)
        self.assertEqual(self.statuses(acc), expected)
        await self.restart()
        await self.messages.sync(acc, G1)
        self.assertEqual(self.statuses(acc), expected)
        self.assertEqual(len({r["message_id"] for r in self.messages.list()}), 3)
        self.assertNotIn("999", {r["message_id"] for r in self.messages.list()})  # chat_update id

    async def test_multiple_groups_and_accounts(self):
        a, b = await self.account("A"), await self.account("B")
        refs = [self.messages.create(acc, g, f"m{i}", self.later(i + 1), "queued")
                for acc in (a, b) for g in (G1, G2) for i in range(3)]
        results = await self.messages.register_many(refs)
        self.assertEqual(set(results.values()), {"registered"})
        await self.restart()
        for acc in (a, b):
            await self.messages.sync_account(acc)
            for g in (G1, G2):
                self.assertEqual(self.statuses(acc, g), [(f"m{i}", "registered") for i in range(3)])
        self.assertEqual(len(self.messages.list()), 12)

    async def test_all_pages_are_read(self):
        acc = await self.account("A")
        for i in range(7):
            await self.add(acc, f"m{i}", i + 1)
        self.server.page_size = 3
        summary = await self.messages.sync(acc, G1)
        self.assertEqual((summary["server"], summary["complete"], summary["missing"]), (7, True, 0))

    async def test_missing_partial_and_failed_listing_never_delete(self):
        acc = await self.account("A")
        for i, text in enumerate("ABC", 1):
            await self.add(acc, text, i)
        key = (self.user(acc), G1)
        full = list(self.server.scheduled[key])
        self.server.fail[(self.user(acc), "get_scheduled_messages")] = "none"
        await self.messages.sync_account(acc)
        self.assertEqual([s for _, s in self.statuses()], ["registered"] * 3)
        del self.server.fail[(self.user(acc), "get_scheduled_messages")]
        self.server.scheduled[key] = [full[0], {"unreadable": 1}]  # partial answer
        await self.messages.sync(acc, G1)
        self.assertEqual([s for _, s in self.statuses()], ["registered"] * 3)
        self.server.scheduled[key] = [full[0]]
        await self.messages.sync(acc, G1)
        self.assertEqual([s for _, s in self.statuses()],
                         ["registered", "missing_on_server", "missing_on_server"])
        self.server.scheduled[key] = full
        await self.messages.sync(acc, G1)
        self.assertEqual([s for _, s in self.statuses()], ["registered"] * 3)

    async def test_lost_reply_is_unknown_not_resent_then_reconciled(self):
        acc = await self.account("A")
        self.server.fail[(self.user(acc), "send_message")] = "none"
        ref = await self.add(acc, "x", 1)
        self.assertEqual(self.messages.get(ref)["status"], "unknown")
        await self.restart()
        await self.engine.run_once(acc)
        self.assertEqual(self.server_texts(acc), [])  # never resent automatically
        # the server had in fact accepted it
        self.server.scheduled[(self.user(acc), G1)] = [
            {"message_id": "5", "text": "x", "scheduled_time": self.messages.get(ref)["scheduled_at"]}]
        await self.messages.sync(acc, G1)
        self.assertEqual((self.messages.get(ref)["status"], self.messages.get(ref)["message_id"]),
                         ("registered", "5"))
        self.assertEqual(len(self.messages.list()), 1)

    async def test_server_side_messages_are_imported_once(self):
        acc = await self.account("A")
        self.server.scheduled[(self.user(acc), G1)] = [
            {"message_id": "7", "text": "phone", "scheduled_time": self.later(3)}]
        await self.messages.sync(acc, G1)
        await self.messages.sync(acc, G1)
        self.assertEqual(self.statuses(), [("phone", "registered")])

    async def test_cancel_removes_only_the_chosen_one(self):
        acc = await self.account("A")
        refs = [await self.add(acc, t, i) for i, t in enumerate("ABC", 1)]
        await self.messages.cancel(refs[1])
        self.assertEqual(self.server_texts(acc), ["A", "C"])
        self.assertEqual([s for _, s in self.statuses()], ["registered", "cancelled", "registered"])

    async def test_duplicates_and_drafts(self):
        acc = await self.account("A")
        when = self.later(1)
        ref = self.messages.create(acc, G1, "x", when)
        with self.assertRaises(DuplicateError):
            self.messages.create(acc, G1, "x ", when)
        self.messages.create(acc, G1, "x", when, allow_duplicate=True)
        self.messages.create(acc, G2, "x", when)
        self.messages.edit(ref, text="edited")
        await self.restart()
        self.assertEqual(len(self.messages.list(status="draft")), 3)
        self.assertEqual(self.server.scheduled, {})  # drafts are never sent
        self.assertEqual(len(self.messages.list(guid=G2)), 1)
        self.assertEqual(len(self.messages.list(since=when + 1)), 0)

    async def test_registering_twice_sends_once(self):
        acc = await self.account("A")
        ref = await self.add(acc, "x", 1)
        await self.messages.register_many([ref, ref])
        self.assertEqual(self.server_texts(acc), ["x"])

    async def test_bulk_reports_each_failure_separately(self):
        acc = await self.account("A")
        good = self.messages.create(acc, G1, "ok", self.later(1), "queued")
        bad = self.messages.create(acc, "g0" + "z" * 30, "no", self.later(1), "queued")
        results = await self.messages.register_many([bad, good])
        self.assertEqual(results, {bad: "failed", good: "registered"})
