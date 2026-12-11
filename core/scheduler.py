"""Background services: exactly one task per account.

Shad's server sends scheduled messages itself. This engine registers queued
records, reconnects, reconciles periodically and runs Auto Poll.
"""
from __future__ import annotations

import asyncio
import time

from .errors import AppError, classify
from .message_manager import QUEUED

TICK = 30
SYNC_EVERY = 300
MAX_BACKOFF = 300


class ServiceEngine:
    def __init__(self, db, accounts, messages, auto_poll, tick: float = TICK, bus=None):
        self.db = db
        self.accounts = accounts
        self.messages = messages
        self.auto_poll = auto_poll
        self.tick = tick
        self.bus = bus
        self._tasks: dict = {}

    def _publish(self, event: str, account_id: str, **payload) -> None:
        if self.bus is not None:
            self.bus.publish(event, account_id=account_id, entity="service", entity_id=account_id, **payload)

    def running(self, account_id: str) -> bool:
        task = self._tasks.get(account_id)
        return task is not None and not task.done()

    def start(self, account_id: str) -> None:
        if not self.running(account_id):
            self._tasks[account_id] = asyncio.create_task(self._run(account_id))
            self._publish("service.started", account_id)

    def start_all(self) -> int:
        ids = [a["id"] for a in self.accounts.list() if a["auth_state"] == "logged_in"]
        for account_id in ids:
            self.start(account_id)
        return len(ids)

    async def stop(self, account_id: str) -> None:
        task = self._tasks.pop(account_id, None)
        if task:
            was_running = not task.done()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if was_running:
                self._publish("service.stopped", account_id, reason="requested")

    async def stop_all(self) -> None:
        await asyncio.gather(*(self.stop(i) for i in list(self._tasks)))

    def _require_session(self, account_id: str) -> None:
        if self.accounts.get(account_id)["auth_state"] == "expired":
            raise AppError("نشست منقضی شده است؛ دوباره وارد شوید.", "auth_expired")

    async def run_once(self, account_id: str, sync: bool = False) -> None:
        self._require_session(account_id)
        await self.accounts.connect(account_id)
        due = [r["id"] for r in self.messages.list(account_id, status=QUEUED)
               if r["next_attempt_at"] <= time.time()]
        if due:
            await self.messages.register_many(due)
            self._require_session(account_id)
        if sync:
            await self.messages.sync_account(account_id)
            self._require_session(account_id)
        await self.auto_poll.tick(account_id)

    async def _run(self, account_id: str) -> None:
        failures, last_sync = 0, 0.0
        while True:
            delay = self.tick
            try:
                sync = time.monotonic() - last_sync >= SYNC_EVERY or not last_sync
                await self.run_once(account_id, sync)
                if sync:
                    last_sync = time.monotonic()
                failures = 0
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                error = classify(exc)
                self.db.log_error(account_id, "service", error.kind, str(error))
                if error.kind == "auth_expired":
                    await self.accounts.mark_expired(account_id)
                    self._publish("service.stopped", account_id, reason="auth_expired")
                    return  # needs a manual login; other accounts are unaffected
                failures += 1
                delay = min(self.tick * 2 ** min(failures, 6), MAX_BACKOFF)
                self._publish("service.error", account_id, kind=error.kind, failures=failures,
                              retry_in=round(delay, 2))
                if error.kind == "network":
                    await self.accounts.disconnect(account_id)
            await asyncio.sleep(delay)
