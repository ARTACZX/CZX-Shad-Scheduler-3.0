"""Single and bulk scheduling, filters, reconcile, cancel, send now, history."""
from __future__ import annotations

from datetime import datetime, timedelta

from core import message_manager as mm
from core.errors import AppError, DuplicateError
from utils import terminal as t
from utils.jalali import jalali_to_gregorian, parse_jalali_date
from utils.terminal import aask, confirm, say
from utils.timezones import get_zone

from .common import Context, ask_text, ask_when, menu, need_active, pick, pick_account


def describe(ctx: Context, row) -> str:
    text = row["text"].replace("\n", " ")
    text = text if len(text) <= 45 else text[:42] + "..."
    note = f"\n     ⚠ {row['error']}" if row["error"] else ""
    return (f"#{row['id']} | {ctx.account_name(row['account_id'])} | "
            f"{ctx.groups.title(row['account_id'], row['group_guid'])}\n"
            f"     {ctx.when_text(row['scheduled_at'])} | {row['status']} | id={row['message_id'] or '—'}\n"
            f"     {text}{note}")


def show(ctx: Context, rows: list) -> None:
    if not rows:
        t.info("هیچ پیامی پیدا نشد.")
    for row in rows:
        say(describe(ctx, row))


async def pick_group(ctx: Context, account_id: str):
    rows = ctx.groups.list(account_id, "selected") or ctx.groups.list(account_id)
    if not rows:
        t.info("در حال دریافت گروه‌ها...")
        await ctx.groups.refresh(account_id)
        rows = ctx.groups.list(account_id)
    say("گروه مقصد:", "cyan")
    row = await pick([g for g in rows if g["can_send"]], lambda g: g["title"])
    return row["guid"] if row else None


async def build_item(ctx: Context, account_id: str):
    """Collect one message and store it as a draft."""
    guid = await pick_group(ctx, account_id)
    if not guid:
        return None
    text = await ask_text()
    if text is None:
        return None
    when = await ask_when(ctx)
    if when is None:
        return None
    try:
        return ctx.messages.create(account_id, guid, text, when)
    except DuplicateError as exc:
        t.warn(str(exc))
        if await confirm("باز هم اضافه شود؟"):
            return ctx.messages.create(account_id, guid, text, when, allow_duplicate=True)
    return None


async def submit(ctx: Context, refs: list) -> None:
    ctx.messages.queue(refs)
    t.info("در حال ثبت در شاد... (هر پیام جداگانه)")
    results = await ctx.messages.register_many(refs)
    for ref in refs:
        row = ctx.messages.get(ref)
        status = results.get(ref, row["status"])
        line = f"#{ref} {ctx.when_text(row['scheduled_at'])}: {status} {row['error'] or ''}"
        (t.ok if status == mm.REGISTERED else t.warn)(line)
    if any(results.get(r) == mm.QUEUED for r in refs):
        t.info("پیام‌های queued ذخیره‌اند؛ با Start All Services دوباره تلاش می‌شود.")
    if any(results.get(r) == mm.UNKNOWN for r in refs):
        t.warn("برای پیام‌های unknown اول «Refresh & reconcile» را بزنید؛ خودکار دوباره ارسال نمی‌شوند.")


async def new_message(ctx: Context) -> None:
    account_id = need_active(ctx)
    if not account_id:
        return
    ref = await build_item(ctx, account_id)
    if ref is None:
        return
    show(ctx, [ctx.messages.get(ref)])
    say(ctx.messages.get(ref)["text"])
    if await confirm("پیام زمان‌بندی شود؟"):
        await submit(ctx, [ref])
    else:
        await ctx.messages.cancel(ref)


async def bulk(ctx: Context) -> None:
    while True:
        drafts = ctx.messages.list(status=mm.DRAFT)
        choice = await menu(f"BULK SCHEDULER — پیش‌نویس‌ها: {len(drafts)}", [
            "Add messages — افزودن", "Preview — پیش‌نمایش", "Edit — ویرایش",
            "Remove — حذف پیش‌نویس", "Confirm & register all — ثبت همه"])
        if choice == 0:
            return
        if choice == 1:
            while True:
                account_id = await pick_account(ctx, "این پیام از کدام حساب؟")
                if not account_id or await build_item(ctx, account_id) is None:
                    break
                if not await confirm("پیام دیگری اضافه شود؟"):
                    break
        elif choice == 2:
            show(ctx, drafts)
        elif choice in (3, 4):
            row = await pick(drafts, lambda r: describe(ctx, r))
            if not row:
                continue
            if choice == 4:
                await ctx.messages.cancel(row["id"])
                continue
            field = await menu("کدام بخش؟", ["متن", "تاریخ و ساعت", "گروه"])
            value = None
            if field == 1:
                value = {"text": await ask_text()}
            elif field == 2:
                value = {"when_ts": await ask_when(ctx)}
            elif field == 3:
                value = {"guid": await pick_group(ctx, row["account_id"])}
            if value and None not in value.values():
                ctx.messages.edit(row["id"], **value)
        elif choice == 5 and drafts:
            show(ctx, drafts)
            if await confirm(f"{len(drafts)} پیام ثبت شود؟"):
                await submit(ctx, [r["id"] for r in drafts])


async def filtered(ctx: Context) -> None:
    filters: dict = {}
    choice = await menu("FILTER", ["همه", "بر اساس حساب", "بر اساس گروه", "بر اساس تاریخ", "بر اساس وضعیت"])
    if choice == 0:
        return
    if choice in (2, 3):
        filters["account_id"] = await pick_account(ctx)
        if not filters["account_id"]:
            return
    if choice == 3:
        row = await pick(ctx.groups.list(filters["account_id"]), lambda g: g["title"])
        if not row:
            return
        filters["guid"] = row["guid"]
    if choice == 4:
        y, m, d = jalali_to_gregorian(*parse_jalali_date(await aask("تاریخ (YYYY/MM/DD):")))
        day = datetime(y, m, d, tzinfo=get_zone(ctx.zone_name))
        filters["since"] = int(day.timestamp())
        filters["until"] = int((day + timedelta(days=1)).timestamp())
    if choice == 5:
        status = await pick(list(mm.STATUSES), str)
        if not status:
            return
        filters["status"] = status
    show(ctx, ctx.messages.list(**filters))


async def reconcile(ctx: Context) -> None:
    account_id = need_active(ctx)
    if not account_id:
        return
    results = await ctx.messages.sync_account(account_id)
    if not results:
        t.info("گروهی برای همگام‌سازی نیست. ابتدا در Group Manager گروه انتخاب کنید.")
    for guid, result in results.items():
        title = ctx.groups.title(account_id, guid)
        if isinstance(result, Exception):
            t.err(f"{title}: {result} (هیچ رکوردی تغییر نکرد)")
        else:
            t.ok(f"{title}: server={result['server']} imported={result['imported']} "
                 f"missing={result['missing']}" + ("" if result["complete"] else " (پاسخ ناقص)"))


async def act(ctx: Context, action: str) -> None:
    account_id = need_active(ctx)
    if not account_id:
        return
    allowed = {"cancel": mm.ON_SERVER + (mm.QUEUED,), "send_now": mm.ON_SERVER,
               "retry": (mm.FAILED, mm.UNKNOWN, mm.MISSED)}[action]
    rows = [r for r in ctx.messages.list(account_id) if r["status"] in allowed]
    row = await pick(rows, lambda r: describe(ctx, r))
    if not row:
        return
    if action == "cancel":
        if await confirm("این پیام لغو (حذف) شود؟ قابل بازگشت نیست."):
            await ctx.messages.cancel(row["id"])
            t.ok("لغو شد.")
    elif action == "send_now":
        if await confirm("همین حالا ارسال شود؟"):
            await ctx.messages.send_now(row["id"])
            t.ok("سرور درخواست ارسال فوری را پذیرفت.")
    else:
        if row["status"] == mm.UNKNOWN:
            t.warn("ممکن است پیام قبلاً ثبت شده باشد؛ ثبت دوباره می‌تواند پیام تکراری بسازد.")
        if await confirm("دوباره ثبت شود؟"):
            ctx.messages.retry(row["id"])
            await submit(ctx, [row["id"]])


async def scheduled_menu(ctx: Context) -> None:
    while True:
        account_id = ctx.accounts.active_id
        name = ctx.account_name(account_id) if account_id else "—"
        choice = await menu(f"SCHEDULED MESSAGES — حساب فعال: {name}", [
            "New message — پیام جدید", "Bulk Scheduler — زمان‌بندی گروهی", "View & filter — مشاهده",
            "Refresh & reconcile — همگام‌سازی", "Cancel — لغو", "Send now — ارسال فوری",
            "Retry — تلاش دوباره"])
        if choice == 0:
            return
        actions = {1: new_message, 2: bulk, 3: filtered, 4: reconcile}
        try:
            if choice in actions:
                await actions[choice](ctx)
            else:
                await act(ctx, {5: "cancel", 6: "send_now", 7: "retry"}[choice])
        except (AppError, ValueError) as exc:
            t.err(str(exc))


async def history(ctx: Context) -> None:
    rows = ctx.messages.list()[-50:]
    row = await pick(rows, lambda r: describe(ctx, r), "شماره برای دیدن تاریخچه (۰ = بازگشت):")
    if row:
        for event in ctx.messages.events(row["id"]):
            say(f"{ctx.when_text(event['at'])}  {event['status']}  {event['note'] or ''}")
