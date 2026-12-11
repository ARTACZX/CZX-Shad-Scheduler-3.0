"""Scheduled-message records, registration, reconciliation, cancel and send-now.

Invariants: registering never deletes or edits another record; a record is never
removed because the server did not list it; an uncertain registration is never
resent automatically.
"""
from __future__ import annotations

import asyncio
import hashlib
import sqlite3
import time
from typing import Iterable, Optional

from database.db import Database
from modules.group_manager import parse_groups

from .account_manager import AccountManager
from .client import to_epoch, wire_text
from .errors import AppError, DuplicateError, classify

DRAFT, QUEUED, REGISTERING = "draft", "queued", "registering"
REGISTERED, UNKNOWN, FAILED, MISSED = "registered", "unknown", "failed", "missed"
MISSING, DUE, SENT, CANCELLED = "missing_on_server", "due_unconfirmed", "sent", "cancelled"
ON_SERVER = (REGISTERED, MISSING, DUE, UNKNOWN)
STATUSES = (DRAFT, QUEUED, REGISTERING, REGISTERED, UNKNOWN, MISSING, DUE, SENT, FAILED, MISSED, CANCELLED)
# Columns that _set/_set_if_changed may write (audit L4: no caller-controlled SQL names).
WRITABLE = frozenset({"status", "error", "message_id", "attempts", "next_attempt_at", "dup_seq", "text",
                      "scheduled_at", "group_guid", "fingerprint", "last_sync_at"})
MATCH_SECONDS = 60
MAX_ATTEMPTS = 5
MAX_TEXT = 4096


def fingerprint(text: str, when_ts: int) -> str:
    return hashlib.sha256(f"{int(when_ts)}|{wire_text(text)}".encode("utf-8")).hexdigest()


class MessageManager:
    def __init__(self, db: Database, accounts: AccountManager, interval: float = 1.5, bus=None):
        self.db = db
        self.accounts = accounts
        self.interval = interval  # pause between registrations of one account
        self.bus = bus
        self._locks: dict = {}

    def _lock(self, account_id: str) -> asyncio.Lock:
        return self._locks.setdefault(account_id, asyncio.Lock())

    def get(self, ref: int):
        row = self.db.one("SELECT * FROM scheduled_messages WHERE id=?", (ref,))
        if row is None:
            raise AppError("رکورد پیام پیدا نشد.", "invalid_message")
        return row

    @staticmethod
    def _columns(fields: dict) -> str:
        unknown = set(fields) - WRITABLE
        if unknown:
            raise ValueError(f"not a writable message column: {sorted(unknown)}")
        return ",".join(f"{k}=?" for k in fields)

    def _event(self, ref: int, status: str, note: str = "", previous: Optional[str] = None,
               account_id: Optional[str] = None) -> None:
        """History row now; bus event only after the surrounding transaction commits."""
        self.db.execute("INSERT INTO message_events(message_ref,at,status,note) VALUES(?,?,?,?)",
                        (ref, int(time.time()), status, note or None))
        if self.bus is not None and previous != status:
            bus = self.bus
            self.db.on_commit(lambda: bus.publish(
                "message.status_changed", account_id=account_id, entity="message", entity_id=ref,
                previous=previous, status=status))

    def _set(self, ref: int, status: str, note: str = "", **fields) -> None:
        """Status change and its history event are written atomically (audit M1)."""
        fields.update(status=status, error=note or None)
        columns = self._columns(fields)
        with self.db.atomic():
            before = self.db.one("SELECT status, account_id FROM scheduled_messages WHERE id=?", (ref,))
            self.db.execute(f"UPDATE scheduled_messages SET {columns} WHERE id=?", (*fields.values(), ref))
            self._event(ref, status, note, before["status"] if before else None,
                        before["account_id"] if before else None)

    def events(self, ref: int) -> list:
        return self.db.all("SELECT * FROM message_events WHERE message_ref=? ORDER BY id", (ref,))

    @staticmethod
    def _validate(text: str, when_ts: int) -> None:
        if not text or not text.strip():
            raise AppError("متن پیام خالی است.", "invalid_input")
        if len(text) > MAX_TEXT or text.count("\n") > 128:
            raise AppError("متن بیش از حد بلند است (۴۰۹۶ نویسه / ۱۲۸ خط).", "invalid_input")
        if when_ts <= time.time():
            raise AppError("زمان انتخاب‌شده گذشته است.", "invalid_time")

    def _next_seq(self, account_id: str, guid: str, fp: str, allow: bool, ignore: int = 0) -> int:
        row = self.db.one(
            "SELECT MAX(dup_seq) AS m FROM scheduled_messages WHERE account_id=? AND group_guid=? "
            "AND fingerprint=? AND id<>? AND status NOT IN (?,?,?)",
            (account_id, guid, fp, ignore, CANCELLED, FAILED, MISSED))
        if row["m"] is None:
            return 0
        if not allow:
            raise DuplicateError("همین پیام برای همین گروه و زمان قبلاً ثبت شده است.")
        return row["m"] + 1

    def create(self, account_id: str, guid: str, text: str, when_ts: int,
               status: str = DRAFT, allow_duplicate: bool = False) -> int:
        when_ts = int(when_ts)
        self._validate(text, when_ts)
        fp = fingerprint(text, when_ts)
        with self.db.transaction():
            seq = self._next_seq(account_id, guid, fp, allow_duplicate)
            ref = self.db.execute(
                "INSERT INTO scheduled_messages(account_id,group_guid,text,scheduled_at,created_at,"
                "status,fingerprint,dup_seq) VALUES(?,?,?,?,?,?,?,?)",
                (account_id, guid, text, when_ts, int(time.time()), status, fp, seq)).lastrowid
            self._event(ref, status, account_id=account_id)
        return ref

    def edit(self, ref: int, text: Optional[str] = None, when_ts: Optional[int] = None,
             guid: Optional[str] = None, allow_duplicate: bool = False) -> None:
        row = self.get(ref)
        if row["status"] not in (DRAFT, QUEUED):
            raise AppError("فقط پیام‌های ثبت‌نشده قابل ویرایش‌اند.", "invalid_message")
        text = row["text"] if text is None else text
        when_ts = row["scheduled_at"] if when_ts is None else int(when_ts)
        guid = guid or row["group_guid"]
        self._validate(text, when_ts)
        fp = fingerprint(text, when_ts)
        with self.db.transaction():
            seq = self._next_seq(row["account_id"], guid, fp, allow_duplicate, ref)
            self._set(ref, row["status"], text=text, scheduled_at=when_ts, group_guid=guid,
                      fingerprint=fp, dup_seq=seq)

    def queue(self, refs: Iterable[int]) -> None:
        for ref in refs:
            if self.get(ref)["status"] == DRAFT:
                self._set(ref, QUEUED)

    def list(self, account_id: str = None, guid: str = None, status: str = None,
             since: int = None, until: int = None) -> list:
        clauses, params = [], []
        for clause, value in (("account_id=?", account_id), ("group_guid=?", guid), ("status=?", status),
                              ("scheduled_at>=?", since), ("scheduled_at<?", until)):
            if value is not None:
                clauses.append(clause)
                params.append(value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return self.db.all(f"SELECT * FROM scheduled_messages {where} ORDER BY scheduled_at, id",
                           tuple(params))

    def recover_interrupted(self) -> int:
        """After a crash, in-flight registrations are uncertain. Call once at startup."""
        rows = self.list(status=REGISTERING)
        for row in rows:
            self._set(row["id"], UNKNOWN, "برنامه حین ثبت بسته شد؛ همگام‌سازی کنید.")
        return len(rows)

    # ---------- registration ----------
    async def register_many(self, refs: Iterable[int]) -> dict:
        """Accounts run concurrently; each account registers one message at a time.
        Returns {ref: final status}."""
        per_account: dict = {}
        for ref in refs:
            per_account.setdefault(self.get(ref)["account_id"], []).append(ref)
        results: dict = {}

        async def run(account_id: str, items: list) -> None:
            async with self._lock(account_id):
                try:
                    adapter = await self.accounts.connect(account_id)
                    groups = {g.guid: g for g in parse_groups(await adapter.chats())}
                except Exception as exc:
                    error = classify(exc)
                    if error.kind == "auth_expired":
                        await self.accounts.mark_expired(account_id)
                    self.db.log_error(account_id, "register", error.kind, str(error))
                    for ref in items:
                        results[ref] = self.get(ref)["status"]  # stays queued
                    return
                for position, ref in enumerate(items):
                    if position:
                        await asyncio.sleep(self.interval)
                    results[ref], stop = await self._register_one(ref, adapter, groups)
                    if stop:  # rate limit / expired session / offline: keep the rest queued
                        for rest in items[position + 1:]:
                            results[rest] = self.get(rest)["status"]
                        return

        outcomes = await asyncio.gather(*(run(a, i) for a, i in per_account.items()),
                                        return_exceptions=True)
        for account_id, outcome in zip(per_account, outcomes):
            if isinstance(outcome, BaseException):
                self.db.log_error(account_id, "register", "unexpected", repr(outcome))
        return results

    async def _register_one(self, ref: int, adapter, groups: dict):
        # Atomic claim: a record can only be sent by whoever moves it out of 'queued'.
        # The claim is recorded in the history in the same transaction (audit M2).
        with self.db.atomic():
            claimed = self.db.execute("UPDATE scheduled_messages SET status=? WHERE id=? AND status=?",
                                      (REGISTERING, ref, QUEUED)).rowcount
            row = self.get(ref)
            if claimed:
                self._event(ref, REGISTERING, previous=QUEUED, account_id=row["account_id"])
        if not claimed:
            return row["status"], False
        if row["scheduled_at"] <= time.time() + 5:
            self._set(ref, MISSED, "زمان پیام پیش از ثبت گذشت؛ ارسال نشد.")
            return MISSED, False
        # An empty chat list is inconclusive (darkob returns [] on some failures).
        group = groups.get(row["group_guid"])
        if groups and (group is None or not group.can_send):
            self._set(ref, FAILED, "گروه پیدا نشد یا اجازهٔ ارسال ندارید.")
            return FAILED, False
        try:
            message_id = await adapter.schedule_text(row["group_guid"], row["text"], row["scheduled_at"])
        except asyncio.CancelledError:
            self._set(ref, UNKNOWN, "ثبت قطع شد؛ همگام‌سازی کنید.")
            raise
        except Exception as exc:
            error = classify(exc)
            self.db.log_error(row["account_id"], "register", error.kind, str(error))
            if error.maybe_executed:
                self._set(ref, UNKNOWN, str(error))
                return UNKNOWN, error.kind == "network"
            if error.kind in ("rate_limit", "network", "auth_expired"):
                attempts = row["attempts"] + 1
                status = FAILED if attempts >= MAX_ATTEMPTS and error.kind == "rate_limit" else QUEUED
                self._set(ref, status, str(error), attempts=attempts,
                          next_attempt_at=int(time.time()) + min(30 * 2 ** attempts, 900))
                if error.kind == "auth_expired":
                    await self.accounts.mark_expired(row["account_id"])
                return status, True
            self._set(ref, FAILED, str(error))
            return FAILED, False
        try:
            self._set(ref, REGISTERED, message_id=message_id)
        except sqlite3.IntegrityError:  # never attach one server id to two records
            self._set(ref, REGISTERED, f"شناسهٔ تکراری از سرور ({message_id}) نادیده گرفته شد.")
        return REGISTERED, False

    def retry(self, ref: int) -> None:
        """Explicit user action. For 'unknown' records the UI warns about duplicates first."""
        row = self.get(ref)
        if row["status"] not in (FAILED, UNKNOWN, MISSED):
            raise AppError("این پیام قابل تلاش دوباره نیست.", "invalid_message")
        self._validate(row["text"], row["scheduled_at"])
        with self.db.transaction():
            seq = self._next_seq(row["account_id"], row["group_guid"], row["fingerprint"], True, ref)
            self._set(ref, QUEUED, attempts=0, next_attempt_at=0, dup_seq=seq)

    # ---------- reconciliation ----------
    async def sync(self, account_id: str, guid: str) -> dict:
        async with self._lock(account_id):
            adapter = await self.accounts.connect(account_id)
            server, complete = await adapter.list_scheduled(guid)  # raises -> nothing changes
            now = int(time.time())
            records = [r for r in self.list(account_id, guid) if r["status"] in ON_SERVER]
            unmatched = {m.message_id: m for m in server}
            matches: dict = {}
            for record in records:
                if record["message_id"] in unmatched:
                    matches[record["id"]] = unmatched.pop(record["message_id"])
            known = {r["message_id"] for r in self.list(account_id, guid) if r["message_id"]}
            for record in records:  # records without an id: exact text + time, one-to-one
                if record["id"] in matches or record["message_id"]:
                    continue
                for message in list(unmatched.values()):
                    if (message.message_id not in known and message.scheduled_at
                            and abs(message.scheduled_at - record["scheduled_at"]) <= MATCH_SECONDS
                            and message.text.strip() == wire_text(record["text"])):
                        matches[record["id"]] = unmatched.pop(message.message_id)
                        break

            absent_due = [r for r in records if r["id"] not in matches and r["status"] != UNKNOWN
                          and r["scheduled_at"] and r["scheduled_at"] <= now]
            history = []
            if complete and absent_due:
                try:
                    history = await adapter.recent_messages(guid, 50)
                except AppError as exc:
                    self.db.log_error(account_id, "sync.history", exc.kind, str(exc))

            summary = {"server": len(server), "complete": complete, "imported": 0, "missing": 0}
            used_history = set()
            for record in records:
                ref, found = record["id"], matches.get(record["id"])
                if found:
                    changes = {"message_id": found.message_id, "last_sync_at": now}
                    if found.scheduled_at and record["origin"] != "app":
                        changes["scheduled_at"] = found.scheduled_at
                    self._set_if_changed(record, REGISTERED, "", changes)
                elif not complete:
                    continue  # partial answer says nothing about absent records
                elif record["status"] == UNKNOWN:
                    self._set_if_changed(record, UNKNOWN, "در فهرست سرور دیده نشد.", {"last_sync_at": now})
                elif record["scheduled_at"] and record["scheduled_at"] > now:
                    summary["missing"] += 1
                    self._set_if_changed(record, MISSING, "در فهرست سرور نیست؛ رکورد حفظ شد.",
                                         {"last_sync_at": now})
                else:
                    sent = next((h for h in history if self._was_sent(record, h)
                                 and h.get("message_id") not in used_history), None)
                    if sent:
                        used_history.add(sent.get("message_id"))
                    self._set_if_changed(record, SENT if sent else DUE, "", {"last_sync_at": now})

            for message in unmatched.values():  # created elsewhere (Shad app, v1)
                if message.message_id in known:
                    continue
                with self.db.atomic():
                    ref = self.db.execute(
                        "INSERT INTO scheduled_messages(account_id,group_guid,message_id,text,scheduled_at,"
                        "created_at,status,origin,last_sync_at) VALUES(?,?,?,?,?,?,?,'server',?)",
                        (account_id, guid, message.message_id, message.text, message.scheduled_at,
                         now, REGISTERED, now)).lastrowid
                    self._event(ref, REGISTERED, "از سرور وارد شد.", account_id=account_id)
                summary["imported"] += 1
            return summary

    def _set_if_changed(self, record, status: str, note: str, changes: dict) -> None:
        try:
            if record["status"] != status:
                self._set(record["id"], status, note, **changes)
            else:
                columns = self._columns(changes)
                self.db.execute(f"UPDATE scheduled_messages SET {columns} WHERE id=?",
                                (*changes.values(), record["id"]))
        except sqlite3.IntegrityError as exc:
            self.db.log_error(record["account_id"], "sync", "database", str(exc))

    @staticmethod
    def _was_sent(record, message: dict) -> bool:
        when = to_epoch(message.get("time"))
        return (when is not None and abs(when - record["scheduled_at"]) <= 300
                and str(message.get("text", "")).strip() == wire_text(record["text"]))

    async def sync_account(self, account_id: str) -> dict:
        """Sync every group that is selected or has open records."""
        guids = {r["group_guid"] for r in self.list(account_id) if r["status"] in ON_SERVER}
        guids |= {r["guid"] for r in self.db.all(
            "SELECT guid FROM groups WHERE account_id=? AND selected=1", (account_id,))}
        results = {}
        for guid in sorted(guids):
            try:
                results[guid] = await self.sync(account_id, guid)
            except Exception as exc:
                error = classify(exc)
                self.db.log_error(account_id, "sync", error.kind, str(error))
                results[guid] = error
                if error.kind == "auth_expired":
                    await self.accounts.mark_expired(account_id)
                if error.kind in ("auth_expired", "network", "rate_limit"):
                    break
        return results

    # ---------- explicit user actions on the server ----------
    async def _server_action(self, ref: int, action: str, done: str) -> None:
        row = self.get(ref)
        if not row["message_id"]:
            raise AppError("شناسهٔ سرور این پیام معلوم نیست؛ ابتدا همگام‌سازی کنید.", "invalid_message")
        if row["status"] not in ON_SERVER:
            raise AppError("این پیام روی سرور فعال نیست.", "invalid_message")
        async with self._lock(row["account_id"]):
            adapter = await self.accounts.connect(row["account_id"])
            await getattr(adapter, action)(row["group_guid"], row["message_id"])
            self._set(ref, done)

    async def cancel(self, ref: int) -> None:
        row = self.get(ref)
        if row["status"] in (DRAFT, QUEUED, FAILED, MISSED):  # never reached the server
            self._set(ref, CANCELLED)
        else:
            await self._server_action(ref, "delete_scheduled", CANCELLED)

    async def send_now(self, ref: int) -> None:
        await self._server_action(ref, "send_now", SENT)
