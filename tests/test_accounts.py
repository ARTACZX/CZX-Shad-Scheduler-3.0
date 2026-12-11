from pathlib import Path

from core.errors import AppError

from tests.helpers import G1, Base


class AccountTests(Base):
    async def asyncSetUp(self):
        self.a, self.b = await self.account("A"), await self.account("B")
        for acc in (self.a, self.b):
            await self.messages.register_many([self.messages.create(acc, G1, "hi", self.later(2), "queued")])

    def session(self, account_id):
        return Path(f"{self.accounts.sessions / account_id}.max")

    def assert_b_intact(self):
        self.assertTrue(self.session(self.b).exists())
        self.assertEqual(self.accounts.status(self.b), "connected")
        self.assertEqual([r["status"] for r in self.messages.list(self.b)], ["registered"])
        self.assertNotIn(self.user(self.b), self.server.revoked)

    async def test_sessions_and_data_are_independent(self):
        self.assertNotEqual(self.session(self.a), self.session(self.b))
        self.assertIsNot(self.accounts.adapter(self.a), self.accounts.adapter(self.b))
        self.assertEqual(len(self.messages.list(self.a)), 1)
        self.assertEqual(len(self.server_texts(self.a)), 1)

    async def test_disconnect_keeps_session_and_other_account(self):
        await self.accounts.disconnect(self.a)
        self.assertTrue(self.session(self.a).exists())
        self.assertEqual(self.accounts.status(self.a), "disconnected")
        self.assertEqual(self.server.revoked, [])
        self.assert_b_intact()
        await self.accounts.reconnect(self.a)
        self.assertEqual(self.accounts.status(self.a), "connected")

    async def test_logout_revokes_only_that_account(self):
        result = await self.accounts.logout(self.a)
        self.assertTrue(result.server_revoked)
        self.assertEqual(self.server.revoked, [self.user(self.a)])
        self.assertFalse(self.session(self.a).exists())
        self.assertEqual(self.accounts.status(self.a), "logged out")
        self.assert_b_intact()

    async def test_unconfirmed_logout_is_not_reported_as_revoked(self):
        for failure in ("none", ConnectionError("down")):
            self.server.fail[(self.user(self.a), "logout")] = failure
            result = await self.accounts.logout(self.a)
            self.assertFalse(result.server_revoked)
            self.assertTrue(self.session(self.a).exists())
        self.assert_b_intact()

    async def test_remove_needs_confirmation_and_only_removes_one(self):
        with self.assertRaises(AppError):
            await self.accounts.remove(self.a, "wrong")
        await self.accounts.remove(self.a, "A")
        self.assertFalse(self.session(self.a).exists())
        self.assertEqual([a["name"] for a in self.accounts.list()], ["B"])
        self.assertEqual(len(self.messages.list()), 1)
        self.assert_b_intact()

    async def test_switch_does_not_disconnect(self):
        self.accounts.switch(self.b)
        self.assertEqual(self.accounts.active_id, self.b)
        self.assertEqual(self.accounts.status(self.a), "connected")

    async def test_same_shad_account_twice_is_rejected(self):
        c = self.accounts.add("C")
        self.users[c] = self.user(self.a)
        with self.assertRaises(AppError):
            await self.accounts.login(c)
        self.assertTrue(self.session(self.a).exists())

    async def test_failed_relogin_restores_previous_session(self):
        await self.accounts.mark_expired(self.a)
        self.assertEqual(self.accounts.status(self.a), "expired")

        async def broken(base):
            raise AppError("bad code", "auth_failed")

        self.accounts.login_func = broken
        with self.assertRaises(AppError):
            await self.accounts.login(self.a)
        self.assertTrue(self.session(self.a).exists())

    async def test_duplicate_name(self):
        with self.assertRaises(AppError):
            self.accounts.add("A")
        with self.assertRaises(AppError):
            self.accounts.rename(self.b, "A")
