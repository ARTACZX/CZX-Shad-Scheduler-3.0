"""Independent accounts: one session file, one client and one lock per account."""
from __future__ import annotations

import asyncio
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable, Optional

from database.db import Database

from . import client as shad
from .errors import AppError, classify


@dataclass
class Runtime:
    adapter: Optional[object] = None
    connecting: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)  # connect/disconnect


@dataclass
class LogoutResult:
    server_revoked: bool
    message: str


class AccountManager:
    def __init__(self, db: Database, directory: Path,
                 connector: Callable[[Path], Awaitable] = None,
                 login_func: Callable[[Path], Awaitable] = None, bus=None):
        self.db = db
        self.bus = bus
        self.sessions = Path(directory) / "sessions"
        self.sessions.mkdir(parents=True, exist_ok=True)
        self.connector = connector or shad.connect_saved
        self.login_func = login_func or shad.interactive_login
        self._runtime: dict = {}

    # ---------- records ----------
    def runtime(self, account_id: str) -> Runtime:
        return self._runtime.setdefault(account_id, Runtime())

    def get(self, account_id: str):
        row = self.db.one("SELECT * FROM accounts WHERE id=?", (account_id,))
        if row is None:
            raise AppError("حساب پیدا نشد.", "not_found")
        return row

    def list(self) -> list:
        return self.db.all("SELECT * FROM accounts ORDER BY created_at, rowid")

    def _check_name(self, name: str, ignore: str = "") -> str:
        name = name.strip()
        if not name:
            raise AppError("نام حساب خالی است.", "invalid_input")
        if self.db.one("SELECT 1 FROM accounts WHERE name=? AND id<>?", (name, ignore)):
            raise AppError("حسابی با این نام وجود دارد.", "duplicate")
        return name

    def add(self, name: str) -> str:
        name = self._check_name(name)
        account_id = uuid.uuid4().hex
        self.db.execute("INSERT INTO accounts(id,name,session_file,created_at) VALUES(?,?,?,?)",
                        (account_id, name, account_id, int(time.time())))
        if self.bus is not None:
            self.bus.publish("account.added", account_id=account_id, entity="account", entity_id=account_id)
        return account_id

    def rename(self, account_id: str, name: str) -> None:
        self.db.execute("UPDATE accounts SET name=? WHERE id=?",
                        (self._check_name(name, account_id), account_id))

    @property
    def active_id(self) -> Optional[str]:
        value = self.db.get_setting("active_account")
        accounts = [a["id"] for a in self.list()]
        return value if value in accounts else (accounts[0] if accounts else None)

    def switch(self, account_id: str) -> None:
        """Only changes which account the menus act on; connections are untouched."""
        self.get(account_id)
        self.db.set_setting("active_account", account_id)

    def _set_auth_state(self, account_id: str, state: str) -> None:
        row = self.db.one("SELECT auth_state FROM accounts WHERE id=?", (account_id,))
        self.db.execute("UPDATE accounts SET auth_state=? WHERE id=?", (state, account_id))
        if self.bus is not None and row is not None and row["auth_state"] != state:
            self.bus.publish("account.auth_state", account_id=account_id, entity="account",
                             entity_id=account_id, previous=row["auth_state"], state=state)

    def session_base(self, account_id: str) -> Path:
        return self.sessions / self.get(account_id)["session_file"]

    def status(self, account_id: str) -> str:
        runtime = self.runtime(account_id)
        if runtime.connecting:
            return "connecting"
        if runtime.adapter is not None:
            return "connected"
        state = self.get(account_id)["auth_state"]
        return {"logged_in": "disconnected", "new": "not logged in",
                "logged_out": "logged out"}.get(state, state)

    # ---------- connection ----------
    def adapter(self, account_id: str):
        adapter = self.runtime(account_id).adapter
        if adapter is None:
            raise AppError("حساب متصل نیست.", "network")
        return adapter

    async def connect(self, account_id: str):
        runtime = self.runtime(account_id)
        async with runtime.lock:
            return await self._connect_locked(account_id, runtime)

    async def _connect_locked(self, account_id: str, runtime: Runtime):
        if runtime.adapter is not None:
            return runtime.adapter
        if self.get(account_id)["auth_state"] in ("new", "logged_out"):
            raise AppError("ابتدا وارد حساب شوید.", "auth_expired")
        runtime.connecting = True
        try:
            runtime.adapter = await self.connector(self.session_base(account_id))
        except Exception as exc:
            error = classify(exc)
            if error.kind == "auth_expired":
                self._set_auth_state(account_id, "expired")
            self.db.log_error(account_id, "connect", error.kind, str(error))
            raise error from exc
        finally:
            runtime.connecting = False
        self._set_auth_state(account_id, "logged_in")
        return runtime.adapter

    async def disconnect(self, account_id: str) -> None:
        runtime = self.runtime(account_id)
        async with runtime.lock:
            adapter, runtime.adapter = runtime.adapter, None
            if adapter is not None:
                await adapter.close()

    async def reconnect(self, account_id: str):
        await self.disconnect(account_id)
        return await self.connect(account_id)

    async def mark_expired(self, account_id: str) -> None:
        await self.disconnect(account_id)
        self._set_auth_state(account_id, "expired")

    async def connect_all(self) -> dict:
        ids = [a["id"] for a in self.list() if a["auth_state"] in ("logged_in", "expired")]
        results = await asyncio.gather(*(self.connect(i) for i in ids), return_exceptions=True)
        return {i: (r if isinstance(r, BaseException) else None) for i, r in zip(ids, results)}

    async def close_all(self) -> None:
        await asyncio.gather(*(self.disconnect(i) for i in list(self._runtime)), return_exceptions=True)

    # ---------- login / logout / remove ----------
    async def login(self, account_id: str) -> None:
        await self.disconnect(account_id)
        path = Path(f"{self.session_base(account_id)}.max")
        backup = path.with_name(path.name + ".previous")
        previous_state = self.get(account_id)["auth_state"]
        if previous_state == "logged_in" and path.exists():
            await self.connect(account_id)  # valid session: no new OTP needed
            return
        if path.exists():
            path.replace(backup)  # darkob must not reuse stale credentials during login
        try:
            await self.login_func(self.session_base(account_id))
        except BaseException:
            if backup.exists():
                backup.replace(path)
            raise
        backup.unlink(missing_ok=True)
        self._set_auth_state(account_id, "logged_in")
        adapter = await self.connect(account_id)
        guid = await adapter.my_guid()
        other = self.db.one("SELECT name FROM accounts WHERE user_guid=? AND id<>?", (guid, account_id))
        if guid and other:
            await self.logout(account_id)
            raise AppError(f"این حساب شاد قبلاً با نام «{other['name']}» اضافه شده است.", "duplicate")
        previous = self.get(account_id)["user_guid"]
        if previous and guid and previous != guid:
            await self.logout(account_id)
            raise AppError("با حساب دیگری وارد شدید. برای آن یک حساب جدید بسازید.", "auth_failed")
        if guid:
            self.db.execute("UPDATE accounts SET user_guid=? WHERE id=?", (guid, account_id))

    def _delete_session_files(self, account_id: str) -> None:
        name = self.get(account_id)["session_file"]
        for path in self.sessions.glob(f"{name}.*"):
            path.unlink()

    async def logout(self, account_id: str) -> LogoutResult:
        """Server-side logout. The local session is deleted ONLY if the server confirms."""
        try:
            adapter = await self.connect(account_id)
            await adapter.logout()
        except Exception as exc:
            error = classify(exc)
            self.db.log_error(account_id, "logout", error.kind, str(error))
            await self.disconnect(account_id)
            return LogoutResult(False, f"نشست روی سرور باطل نشد (یا تأیید نشد): {error}")
        await self.disconnect(account_id)
        self._delete_session_files(account_id)
        self._set_auth_state(account_id, "logged_out")
        return LogoutResult(True, "سرور خروج را تأیید کرد و نشست محلی حذف شد.")

    async def forget_session(self, account_id: str) -> None:
        """Delete the local session WITHOUT revoking it on the server."""
        await self.disconnect(account_id)
        self._delete_session_files(account_id)
        self._set_auth_state(account_id, "logged_out")

    async def remove(self, account_id: str, confirm_name: str) -> None:
        """Permanently delete this account's local data. Does not revoke the server session."""
        if confirm_name.strip() != self.get(account_id)["name"]:
            raise AppError("نام وارد شده مطابقت ندارد؛ حذف انجام نشد.", "invalid_input")
        await self.disconnect(account_id)
        self._delete_session_files(account_id)
        with self.db.transaction():
            self.db.execute("DELETE FROM error_logs WHERE account_id=?", (account_id,))
            self.db.execute("DELETE FROM accounts WHERE id=?", (account_id,))  # cascades
        self._runtime.pop(account_id, None)
        if self.bus is not None:  # stored without account_id: the account no longer exists
            self.bus.publish("account.removed", entity="account", entity_id=account_id)

    def adopt_session(self, name: str, source: Path) -> str:
        """Copy (never move) a v1 session file into a new account."""
        account_id = self.add(name)
        shutil.copy2(source, f"{self.session_base(account_id)}.max")
        self._set_auth_state(account_id, "logged_in")
        return account_id
