"""CZX Auto Poll: at most one vote per account per poll, only in selected groups.

The server field names (poll_id, question, options, poll_status.state,
poll_status.selection_index) are not defined by darkob and are UNVERIFIED against
a live Shad account. Anything unexpected results in "review", never in a vote.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Optional

from core.client import find_key, to_epoch
from core.errors import classify
from utils.timezones import window_start

from .poll_matcher import match_option

GRACE_SECONDS = 15 * 60  # polls posted shortly before the window opens still count
RETRYABLE = ("detected", "error")


def parse_poll(message: dict) -> Optional[dict]:
    poll = message.get("poll")
    if not isinstance(poll, dict):
        return None
    options = poll.get("options")
    if isinstance(options, list):
        options = [o.get("text") if isinstance(o, dict) else o for o in options]
    poll_id = poll.get("poll_id")
    if not poll_id or not isinstance(options, list) or not all(isinstance(o, str) for o in options):
        return None
    return {"poll_id": str(poll_id), "question": str(poll.get("question", "")), "options": options,
            "type": poll.get("type") or find_key(poll, "poll_type"), "time": to_epoch(message.get("time"))}


def vote_state(status: dict):
    """('open', None) only when positively known to be open and not voted."""
    selected = status.get("selection_index")
    if isinstance(selected, str) and selected.lstrip("-").isdigit():
        selected = int(selected)
    if isinstance(selected, int) and selected >= 0:
        return "voted", selected
    state = status.get("state")
    if state in ("Closed", "Stopped"):
        return "closed", None
    if state == "Open" and selected == -1:
        return "open", None
    return "unknown", None


class AutoPoll:
    def __init__(self, db, accounts, clock=lambda: datetime.now(timezone.utc)):
        self.db = db
        self.accounts = accounts
        self.clock = clock

    def config(self, account_id: str):
        self.db.execute("INSERT OR IGNORE INTO poll_configs(account_id) VALUES(?)", (account_id,))
        return self.db.one("SELECT * FROM poll_configs WHERE account_id=?", (account_id,))

    def set_config(self, account_id: str, **values) -> None:
        self.config(account_id)
        columns = ",".join(f"{k}=?" for k in values)
        self.db.execute(f"UPDATE poll_configs SET {columns} WHERE account_id=?",
                        (*values.values(), account_id))

    def history(self, account_id: str, limit: int = 30) -> list:
        return self.db.all("SELECT * FROM poll_history WHERE account_id=? ORDER BY id DESC LIMIT ?",
                           (account_id, limit))

    def _record(self, account_id, guid, poll, status, index=None, detail="") -> None:
        self.db.execute(
            "INSERT INTO poll_history(account_id,group_guid,poll_id,question,options,selected_index,"
            "status,detail,updated_at) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(account_id,poll_id) DO UPDATE "
            "SET selected_index=excluded.selected_index,status=excluded.status,detail=excluded.detail,"
            "updated_at=excluded.updated_at",
            (account_id, guid, poll["poll_id"], poll["question"],
             json.dumps(poll["options"], ensure_ascii=False), index, status, detail[:300], int(time.time())))

    async def tick(self, account_id: str) -> int:
        """One scan of the selected groups. Returns the number of confirmed votes."""
        cfg = self.config(account_id)
        if not cfg["enabled"]:
            return 0
        begin = window_start(self.clock(), cfg["start_time"], cfg["end_time"], cfg["timezone"])
        if begin is None:
            return 0
        groups = self.db.all("SELECT guid FROM groups WHERE account_id=? AND poll_selected=1", (account_id,))
        if not groups:
            return 0
        adapter = await self.accounts.connect(account_id)
        votes = 0
        for group in groups:
            try:
                for message in await adapter.recent_messages(group["guid"]):
                    poll = parse_poll(message) if isinstance(message, dict) else None
                    if poll and poll["time"] and poll["time"] >= begin.timestamp() - GRACE_SECONDS:
                        votes += await self._handle(account_id, group["guid"], poll, adapter)
            except Exception as exc:
                error = classify(exc)
                self.db.log_error(account_id, "auto_poll", error.kind, str(error))
                if error.kind in ("auth_expired", "network", "rate_limit"):
                    raise error from exc
        return votes

    async def _handle(self, account_id: str, guid: str, poll: dict, adapter) -> int:
        previous = self.db.one("SELECT status FROM poll_history WHERE account_id=? AND poll_id=?",
                               (account_id, poll["poll_id"]))
        if previous and previous["status"] not in RETRYABLE:
            return 0
        cfg = self.config(account_id)  # re-read: auto_vote may have been switched off
        if poll["type"] == "Quiz":
            self._record(account_id, guid, poll, "skipped", detail="quiz")
            return 0
        match = match_option(poll["options"], cfg["keyword"])
        if match.result != "match":
            self._record(account_id, guid, poll, "review" if match.result == "ambiguous" else "no_match",
                         detail=match.result)
            return 0
        index = match.index
        try:
            state, selected = vote_state(await adapter.poll_status(poll["poll_id"]))
        except Exception as exc:
            self._record(account_id, guid, poll, "error", index, str(classify(exc)))
            return 0
        if state == "voted":
            self._record(account_id, guid, poll, "already_voted", selected)
        elif state == "closed":
            self._record(account_id, guid, poll, "closed", index)
        elif state == "unknown":
            self._record(account_id, guid, poll, "review", index, "وضعیت رأی قابل تشخیص نیست.")
        elif not cfg["auto_vote"]:
            self._record(account_id, guid, poll, "detected", index, "حالت آزمایشی: رأی ارسال نشد.")
        else:
            return await self._vote(account_id, guid, poll, index, adapter)
        return 0

    async def _vote(self, account_id, guid, poll, index, adapter) -> int:
        # Written BEFORE the request: a crash or timeout can never cause a second vote.
        self._record(account_id, guid, poll, "voting", index)
        try:
            await adapter.vote(poll["poll_id"], index)
            state, selected = vote_state(await adapter.poll_status(poll["poll_id"]))
        except Exception as exc:
            error = classify(exc)
            self._record(account_id, guid, poll, "unverified" if error.maybe_executed else "failed",
                         index, str(error))
            return 0
        if state == "voted" and selected == index:
            self._record(account_id, guid, poll, "voted", index)
            return 1
        if state == "voted":
            self.set_config(account_id, auto_vote=0)
            self._record(account_id, guid, poll, "mismatch", selected,
                         "گزینهٔ ثبت‌شده متفاوت است؛ رأی خودکار خاموش شد.")
        else:
            self._record(account_id, guid, poll, "unverified", index, "سرور رأی را در وضعیت نشان نداد.")
        return 0
