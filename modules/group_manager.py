"""Group discovery, send permission and per-account selection."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, List

from core.errors import AppError


@dataclass
class Group:
    title: str
    guid: str
    can_send: bool


def parse_groups(chats: Any) -> List[Group]:
    if isinstance(chats, dict):
        chats = chats.get("chats", [])
    if not isinstance(chats, list):
        raise AppError("پاسخ نامعتبر از سرور هنگام دریافت گروه‌ها.", "invalid_response")
    groups = []
    for chat in chats:
        if not isinstance(chat, dict):
            continue
        info = chat.get("abs_object")
        guid = chat.get("object_guid")
        if not isinstance(info, dict) or info.get("type") != "Group" or not guid:
            continue
        groups.append(Group(str(info.get("title") or "(بدون نام)"), str(guid),
                            "SendMessages" in (chat.get("access") or [])))
    return sorted(groups, key=lambda g: g.title.lower())


class GroupManager:
    FLAGS = ("selected", "poll_selected")

    def __init__(self, db, accounts):
        self.db = db
        self.accounts = accounts

    async def refresh(self, account_id: str) -> list:
        """Upsert groups. Never deletes: a short answer must not lose selections."""
        adapter = await self.accounts.connect(account_id)
        groups = parse_groups(await adapter.chats())
        with self.db.transaction():
            for g in groups:
                self.db.execute(
                    "INSERT INTO groups(account_id,guid,title,can_send,updated_at) VALUES(?,?,?,?,?) "
                    "ON CONFLICT(account_id,guid) DO UPDATE SET title=excluded.title,"
                    "can_send=excluded.can_send,updated_at=excluded.updated_at",
                    (account_id, g.guid, g.title, int(g.can_send), int(time.time())))
        return groups

    def list(self, account_id: str, flag: str = None) -> list:
        extra = f" AND {flag}=1" if flag in self.FLAGS else ""
        return self.db.all(f"SELECT * FROM groups WHERE account_id=?{extra} ORDER BY title", (account_id,))

    def toggle(self, account_id: str, guid: str, flag: str) -> None:
        if flag not in self.FLAGS:
            raise ValueError(flag)
        self.db.execute(f"UPDATE groups SET {flag}=1-{flag} WHERE account_id=? AND guid=?",
                        (account_id, guid))

    def title(self, account_id: str, guid: str) -> str:
        row = self.db.one("SELECT title FROM groups WHERE account_id=? AND guid=?", (account_id, guid))
        return row["title"] if row else guid
