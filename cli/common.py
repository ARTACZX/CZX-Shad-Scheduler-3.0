"""Shared prompts and the application context."""
from __future__ import annotations

from datetime import datetime

from utils import terminal as t
from utils.jalali import build_schedule_datetime, format_datetime
from utils.terminal import aask, ask_int, say
from utils.timezones import get_zone


class Context:
    def __init__(self, db, accounts, groups, messages, auto_poll, engine):
        self.db, self.accounts, self.groups = db, accounts, groups
        self.messages, self.auto_poll, self.engine = messages, auto_poll, engine

    @property
    def zone_name(self) -> str:
        return self.db.get_setting("timezone", "Asia/Tehran")

    def when_text(self, ts) -> str:
        if not ts:
            return "نامشخص"
        zone = get_zone(self.zone_name)
        return format_datetime(datetime.fromtimestamp(ts, zone), zone)

    def account_name(self, account_id: str) -> str:
        return self.accounts.get(account_id)["name"]


async def menu(title: str, options: list) -> int:
    """Numbered menu. Returns 1-based choice, or 0 for back."""
    t.rule()
    say(title, "bold")
    for number, label in enumerate(options, 1):
        say(f"[{number}] {label}")
    say("[0] Back — بازگشت", "dim")
    return await ask_int("گزینه:", 1, len(options)) or 0


async def pick(items: list, label, prompt: str = "شماره (۰ = بازگشت):"):
    if not items:
        t.warn("موردی وجود ندارد.")
        return None
    for number, item in enumerate(items, 1):
        say(f"{number}. {label(item)}")
    index = await ask_int(prompt, 1, len(items))
    return None if index is None else items[index - 1]


async def pick_account(ctx: Context, prompt: str = "حساب:"):
    say(prompt, "cyan")
    row = await pick(ctx.accounts.list(), lambda a: f"{a['name']}  [{ctx.accounts.status(a['id'])}]")
    return row["id"] if row else None


def need_active(ctx: Context):
    account_id = ctx.accounts.active_id
    if account_id is None:
        t.warn("ابتدا یک حساب اضافه کنید (Account Manager).")
    return account_id


async def ask_text():
    say("متن پیام را بنویسید. پایان: یک خط خالی (۰ در خط اول = لغو).")
    lines = []
    while True:
        line = await aask(">")
        if not lines and line.strip() == "0":
            return None
        if line == "":
            if lines:
                return "\n".join(lines)
            continue
        lines.append(line)


async def ask_when(ctx: Context):
    while True:
        date_s = await aask("تاریخ شمسی (YYYY/MM/DD) [۰ = لغو]:")
        if date_s == "0":
            return None
        time_s = await aask(f"ساعت (HH:MM) به وقت {ctx.zone_name} [۰ = لغو]:")
        if time_s == "0":
            return None
        try:
            return int(build_schedule_datetime(date_s, time_s, tz=get_zone(ctx.zone_name)).timestamp())
        except ValueError as exc:
            t.err(str(exc))
