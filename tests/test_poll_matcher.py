import unittest
from datetime import datetime

from modules.poll_matcher import match_option
from utils.jalali import TEHRAN
from utils.timezones import window_start

from tests.helpers import G1, G2, Base


class MatcherTests(unittest.TestCase):
    def check(self, options, expected, index=None, keyword="حاضر"):
        match = match_option(options, keyword)
        self.assertEqual((match.result, match.index), (expected, index), options)

    def test_exact_wins(self):
        self.check(["من حاضر هستم", "حاضر", "غایب"], "match", 1)

    def test_variants_and_normalization(self):
        for option in ("حاضر هستم", "من حاضرم", "  من   حاضر\u200cهستم ✅", "حاضِر"):
            self.check(["غایب هستم", option], "match", 1)
        self.check(["علي می‌آيد"], "match", 0, keyword="علی")
        self.check(["كلاس", "x"], "match", 0, keyword="کلاس")

    def test_shortest_then_ambiguous(self):
        self.check(["من حاضر هستم", "حاضرم"], "match", 1)
        self.check(["حاضر الف", "حاضر باء", "حاضر جیم"], "ambiguous")
        self.check(["حاضر", "حاضر "], "ambiguous")

    def test_never_selects_negated_or_unrelated(self):
        for option in ("حاضر نیستم", "غیر حاضر", "غیرحاضر", "حاضر نمی‌شوم", "شاید حاضر باشم",
                       "نه حاضر", "حاضری خوردم؟ نه", "محاضرات"):
            self.check([option, "غایب"], "none")

    def test_time_window(self):
        def at(hour, minute=0):
            return datetime(2026, 12, 9, hour, minute, tzinfo=TEHRAN)

        self.assertIsNotNone(window_start(at(19), "19:00", "20:30", "Asia/Tehran"))
        for moment in (at(18, 59), at(20, 30)):
            self.assertIsNone(window_start(moment, "19:00", "20:30", "Asia/Tehran"))
        self.assertEqual(window_start(at(0, 30), "23:00", "01:00", "Asia/Tehran").day, 8)


class AutoPollTests(Base):
    async def asyncSetUp(self):
        self.acc = await self.account("A")
        await self.groups.refresh(self.acc)
        self.groups.toggle(self.acc, G1, "poll_selected")
        self.poll.set_config(self.acc, enabled=1, auto_vote=1, start_time="00:00", end_time="23:59")
        self.poll.clock = lambda: datetime.now(TEHRAN).replace(hour=12)
        self.stamp = int(self.poll.clock().timestamp())
        self.post("p1", ["حاضر هستم", "غایب هستم"])

    def post(self, poll_id, options, guid=G1, at=None):
        self.server.messages.setdefault(guid, []).append({
            "message_id": poll_id, "type": "Poll", "time": str(at or self.stamp),
            "poll": {"poll_id": poll_id, "question": "?", "options": options}})

    def result(self, poll_id="p1"):
        return self.db.one("SELECT status FROM poll_history WHERE poll_id=?", (poll_id,))["status"]

    async def test_votes_once_even_after_restart(self):
        self.assertEqual(await self.poll.tick(self.acc), 1)
        self.server.polls.clear()  # even if the server forgot, we never vote twice
        await self.restart()
        self.assertEqual(await self.poll.tick(self.acc), 0)
        self.assertEqual(self.server.votes, [(self.user(self.acc), "p1", 0)])

    async def test_unselected_group_and_old_poll_ignored(self):
        self.server.messages.clear()
        self.post("p2", ["حاضر"], guid=G2)
        self.post("p3", ["حاضر"], at=1000)
        await self.poll.tick(self.acc)
        self.assertEqual(self.server.votes, [])

    async def test_dry_run_then_enable(self):
        self.poll.set_config(self.acc, auto_vote=0)
        await self.poll.tick(self.acc)
        self.assertEqual((self.result(), self.server.votes), ("detected", []))
        self.poll.set_config(self.acc, auto_vote=1)
        self.assertEqual(await self.poll.tick(self.acc), 1)

    async def test_already_voted_unknown_status_and_ambiguous(self):
        self.post("p2", ["حاضر"])
        self.post("p3", ["حاضر الف", "حاضر باء"])
        self.server.polls[(self.user(self.acc), "p1")] = {"state": "Open", "selection_index": 1}
        self.server.polls[(self.user(self.acc), "p2")] = {"state": "Open"}
        await self.poll.tick(self.acc)
        self.assertEqual([self.result(p) for p in ("p1", "p2", "p3")], ["already_voted", "review", "review"])
        self.assertEqual(self.server.votes, [])

    async def test_lost_vote_reply_is_not_retried(self):
        self.server.fail[(self.user(self.acc), "vote_poll")] = "none"
        self.assertEqual(await self.poll.tick(self.acc), 0)
        self.assertEqual(self.result(), "unverified")
        self.server.fail.clear()
        await self.poll.tick(self.acc)
        self.assertEqual(self.server.votes, [])

    async def test_status_failure_is_retried_without_voting(self):
        self.server.fail[(self.user(self.acc), "get_poll_status")] = ConnectionError()
        await self.poll.tick(self.acc)
        self.assertEqual((self.result(), self.server.votes), ("error", []))
        self.server.fail.clear()
        self.assertEqual(await self.poll.tick(self.acc), 1)
