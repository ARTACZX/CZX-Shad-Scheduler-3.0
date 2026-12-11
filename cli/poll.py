"""CZX Auto Poll menu (acts on the active account)."""
from __future__ import annotations

import json

from core.errors import AppError
from utils import terminal as t
from utils.jalali import parse_time
from utils.persian import normalize_digits
from utils.terminal import aask, confirm, say
from utils.timezones import get_zone

from .common import Context, menu, need_active
from .groups import toggle_groups


async def poll_menu(ctx: Context) -> None:
    account_id = need_active(ctx)
    if not account_id:
        return
    t.warn("آزمایشی: ساختار نظرسنجی در شاد روی حساب واقعی تأیید نشده است. اول بدون رأی خودکار امتحان کنید.")
    while True:
        cfg = ctx.auto_poll.config(account_id)
        choice = await menu(
            f"CZX AUTO POLL — {ctx.account_name(account_id)}\n"
            f"enabled={bool(cfg['enabled'])} auto_vote={bool(cfg['auto_vote'])} keyword={cfg['keyword']}\n"
            f"window={cfg['start_time']}-{cfg['end_time']} {cfg['timezone']}", [
                "Enable / disable — روشن/خاموش", "Automatic voting — ارسال خودکار رأی",
                "Select groups — انتخاب گروه‌ها", "Keyword — کلیدواژه", "Time window — بازهٔ زمانی",
                "Timezone — منطقهٔ زمانی", "History — نظرسنجی‌ها و رأی‌ها", "Check now — بررسی اکنون"])
        if choice == 0:
            return
        try:
            if choice == 1:
                ctx.auto_poll.set_config(account_id, enabled=int(not cfg["enabled"]))
            elif choice == 2:
                if cfg["auto_vote"]:
                    ctx.auto_poll.set_config(account_id, auto_vote=0)
                elif await confirm("اجازه می‌دهید برنامه به نام این حساب رأی ثبت کند؟"):
                    ctx.auto_poll.set_config(account_id, auto_vote=1)
            elif choice == 3:
                await toggle_groups(ctx, account_id, "poll_selected")
            elif choice == 4:
                keyword = await aask("کلیدواژه:")
                if keyword:
                    ctx.auto_poll.set_config(account_id, keyword=keyword)
            elif choice == 5:
                start = normalize_digits(await aask("شروع (HH:MM):"))
                end = normalize_digits(await aask("پایان (HH:MM):"))
                parse_time(start), parse_time(end)
                ctx.auto_poll.set_config(account_id, start_time=start, end_time=end)
            elif choice == 6:
                zone = await aask("Timezone (مثال Asia/Tehran):")
                get_zone(zone)
                ctx.auto_poll.set_config(account_id, timezone=zone)
            elif choice == 7:
                for row in ctx.auto_poll.history(account_id):
                    options = json.loads(row["options"])
                    index = row["selected_index"]
                    chosen = options[index] if index is not None and 0 <= index < len(options) else "—"
                    say(f"{ctx.when_text(row['updated_at'])} | {row['status']} | {row['question']}\n"
                        f"     گزینه: {chosen}  {row['detail'] or ''}")
            elif choice == 8:
                votes = await ctx.auto_poll.tick(account_id)
                t.info(f"رأی‌های تأییدشده: {votes} (فقط داخل بازهٔ زمانی). History را ببینید.")
        except (AppError, ValueError) as exc:
            t.err(str(exc))
