"""Group Manager."""
from __future__ import annotations

from core.errors import AppError
from utils import terminal as t
from utils.terminal import ask_int, say

from .common import Context, menu, need_active


async def toggle_groups(ctx: Context, account_id: str, flag: str) -> None:
    if not ctx.groups.list(account_id):
        await ctx.groups.refresh(account_id)
    while True:
        rows = ctx.groups.list(account_id)
        if not rows:
            return t.warn("هیچ گروهی پیدا نشد (ممکن است خطای شبکه باشد).")
        for number, g in enumerate(rows, 1):
            mark = "✔" if g[flag] else " "
            say(f"{number}. [{mark}] {g['title']}" + ("" if g["can_send"] else "  (بدون دسترسی ارسال)"))
        index = await ask_int("شماره برای انتخاب/لغو انتخاب (۰ = پایان):", 1, len(rows))
        if index is None:
            return
        ctx.groups.toggle(account_id, rows[index - 1]["guid"], flag)


async def group_menu(ctx: Context) -> None:
    account_id = need_active(ctx)
    if not account_id:
        return
    while True:
        choice = await menu(f"GROUP MANAGER — {ctx.account_name(account_id)}", [
            "Refresh from Shad — دریافت گروه‌ها", "Select groups — انتخاب گروه‌ها",
            "Show selected — نمایش انتخاب‌شده‌ها"])
        if choice == 0:
            return
        try:
            if choice == 1:
                t.ok(f"{len(await ctx.groups.refresh(account_id))} گروه دریافت شد.")
            elif choice == 2:
                await toggle_groups(ctx, account_id, "selected")
            else:
                for g in ctx.groups.list(account_id, "selected"):
                    say(g["title"])
        except AppError as exc:
            t.err(str(exc))
