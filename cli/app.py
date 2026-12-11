"""Main menu, Account Manager, status and settings."""
from __future__ import annotations

from core.errors import AppError, classify
from utils import persian, terminal as t
from utils.terminal import UserAbort, aask, ask_int, confirm, say
from utils.timezones import get_zone

from .common import Context, menu, pick_account
from .groups import group_menu
from .messages import history, scheduled_menu
from .poll import poll_menu


def show_status(ctx: Context) -> None:
    accounts = ctx.accounts.list()
    if not accounts:
        t.info("هنوز حسابی اضافه نشده است.")
    for a in accounts:
        active = "*" if a["id"] == ctx.accounts.active_id else " "
        service = "running" if ctx.engine.running(a["id"]) else "stopped"
        say(f"{active} {a['name']}: {ctx.accounts.status(a['id'])} | service: {service}")


async def account_menu(ctx: Context) -> None:
    while True:
        choice = await menu("ACCOUNT MANAGER", [
            "Add Account — افزودن", "Login — ورود", "List Accounts — فهرست", "Rename — تغییر نام",
            "Remove — حذف دائمی", "Reconnect — اتصال دوباره", "Switch Active — حساب فعال",
            "Start All Accounts — شروع همه", "Stop individual — توقف سرویس یک حساب",
            "Connection Status — وضعیت", "Start individual — شروع سرویس یک حساب",
            "Disconnect — قطع اتصال (نشست حفظ می‌شود)", "Logout — خروج از سرور"])
        if choice == 0:
            return
        try:
            await account_action(ctx, choice)
        except AppError as exc:
            t.err(str(exc))


async def account_action(ctx: Context, choice: int) -> None:
    accounts = ctx.accounts
    if choice == 1:
        account_id = accounts.add(await aask("نام نمایشی حساب:"))
        if await confirm("اکنون وارد شوید؟"):
            await accounts.login(account_id)
            t.ok("وارد شدید.")
        return
    if choice in (3, 10):
        return show_status(ctx)
    if choice == 8:
        for account_id, error in (await accounts.connect_all()).items():
            name = ctx.account_name(account_id)
            t.err(f"{name}: {error}") if error else t.ok(f"{name}: connected")
        ctx.engine.start_all()
        return
    account_id = await pick_account(ctx)
    if not account_id:
        return
    if choice == 2:
        await accounts.login(account_id)
        t.ok("وارد شدید.")
    elif choice == 4:
        accounts.rename(account_id, await aask("نام جدید:"))
    elif choice == 5:
        t.warn("همهٔ داده‌های محلی این حساب حذف می‌شود. نشست سرور باطل نمی‌شود (اول Logout کنید) "
               "و پیام‌های زمان‌بندی‌شدهٔ روی سرور باقی می‌مانند.")
        typed = await aask("برای تأیید، نام حساب را تایپ کنید:")
        await ctx.engine.stop(account_id)
        await accounts.remove(account_id, typed)
        t.ok("حذف شد.")
    elif choice == 6:
        await accounts.reconnect(account_id)
        t.ok("متصل شد.")
    elif choice == 7:
        accounts.switch(account_id)
    elif choice == 9:
        await ctx.engine.stop(account_id)
        t.ok("سرویس متوقف شد.")
    elif choice == 11:
        ctx.engine.start(account_id)
        t.ok("سرویس شروع شد.")
    elif choice == 12:
        await ctx.engine.stop(account_id)
        await accounts.disconnect(account_id)
        t.ok("اتصال محلی بسته شد. نشست حذف یا باطل نشده است.")
    elif choice == 13:
        if not await confirm("از این حساب خارج شوید؟"):
            return
        await ctx.engine.stop(account_id)
        result = await accounts.logout(account_id)
        if result.server_revoked:
            return t.ok(result.message)
        t.err(result.message)
        if await confirm("فقط نشست محلی حذف شود؟ (روی سرور فعال می‌ماند)"):
            await accounts.forget_session(account_id)
            t.warn("نشست محلی حذف شد. از «دستگاه‌های فعال» در شاد آن را ببندید.")


async def settings(ctx: Context) -> None:
    while True:
        shaping = ctx.db.get_setting("persian_shaping", True)
        colors = ctx.db.get_setting("colors", True)
        choice = await menu("SETTINGS", [
            f"اصلاح نمایش فارسی: {'روشن' if shaping else 'خاموش'}", f"رنگ‌ها: {'روشن' if colors else 'خاموش'}",
            f"Timezone: {ctx.zone_name}", f"فاصلهٔ بین ثبت‌ها (ثانیه): {ctx.messages.interval}",
            "Recent errors — خطاهای اخیر"])
        if choice == 0:
            return
        if choice == 1:
            ctx.db.set_setting("persian_shaping", not shaping)
            persian.set_enabled(not shaping)
        elif choice == 2:
            ctx.db.set_setting("colors", not colors)
            t.set_colors(not colors)
        elif choice == 3:
            zone = await aask("Timezone:")
            try:
                get_zone(zone)
                ctx.db.set_setting("timezone", zone)
            except ValueError as exc:
                t.err(str(exc))
        elif choice == 4:
            value = await ask_int("۱ تا ۶۰ (۰ = بازگشت):", 1, 60)
            if value:
                ctx.messages.interval = value
                ctx.db.set_setting("interval", value)
        else:
            for row in ctx.db.all("SELECT * FROM error_logs ORDER BY id DESC LIMIT 20"):
                say(f"{ctx.when_text(row['at'])} | {row['operation']} | {row['kind']} | {row['detail']}")


async def run(ctx: Context) -> None:
    options = ["Account Manager — حساب‌ها", "Scheduled Messages — پیام‌های زمان‌بندی",
               "Group Manager — گروه‌ها", "CZX Auto Poll — نظرسنجی", "Start All Services — شروع سرویس‌ها",
               "Stop Services — توقف سرویس‌ها", "Connection Status — وضعیت اتصال",
               "Scheduling History — تاریخچه", "Application Settings — تنظیمات"]
    while True:
        print()
        t.banner()
        t.rule()
        active = ctx.accounts.active_id
        say(f"حساب فعال: {ctx.account_name(active) if active else '—'}", "dim")
        for number, label in enumerate(options, 1):
            say(f"[{number}] {label}")
        say("[0] Exit — خروج")
        choice = await ask_int("گزینه:", 1, len(options))
        if choice is None:
            return
        try:
            if choice == 1:
                await account_menu(ctx)
            elif choice == 2:
                await scheduled_menu(ctx)
            elif choice == 3:
                await group_menu(ctx)
            elif choice == 4:
                await poll_menu(ctx)
            elif choice == 5:
                t.ok(f"سرویس {ctx.engine.start_all()} حساب شروع شد.")
            elif choice == 6:
                await ctx.engine.stop_all()
                t.ok("همهٔ سرویس‌ها متوقف شدند.")
            elif choice == 7:
                show_status(ctx)
            elif choice == 8:
                await history(ctx)
            else:
                await settings(ctx)
        except UserAbort:
            raise
        except Exception as exc:  # report, log with details, keep the app running
            error = classify(exc)
            ctx.db.log_error(ctx.accounts.active_id, "menu", error.kind, str(error))
            t.err(str(error))
