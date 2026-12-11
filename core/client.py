"""The only module that talks to darkob 1.20.0.

Verified in the installed library (source inspection): start, close, logout,
register_device, get_me, get_chats, send_message(schedule_time=), get_scheduled_messages
(start_id=), delete_message(type="Scheduled"), send_now_scheduled_message,
get_last_messages, get_poll_status, vote_poll.

NOT verifiable from the library: the field names inside *server responses* for
scheduled messages and polls. Parsing here is defensive and fails closed.
Run tools/diagnose_shad.py against a real account to confirm them.
"""
from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional, Tuple

from .errors import AppError, classify

TIMEOUT = 90
MAX_PAGES = 50


@dataclass
class ServerMessage:
    message_id: str
    text: str
    scheduled_at: Optional[int]


def load_shad_class():
    try:
        from darkob import Shad
    except Exception as exc:  # keep the ORIGINAL error: it may be an inner dependency
        raise AppError(f"وارد کردن darkob ناموفق بود: {type(exc).__name__}: {exc}", "dependency") from exc
    return Shad


def plain(obj: Any) -> Any:
    """darkob Data/Event -> plain structures, dropping the embedded client object."""
    if hasattr(obj, "to_dict"):
        obj = obj.to_dict()
    if isinstance(obj, dict):
        return {k: plain(v) for k, v in obj.items() if k not in ("client", "auth", "private_key")}
    if isinstance(obj, list):
        return [plain(v) for v in obj]
    return obj


def find_key(obj: Any, key: str) -> Any:
    if isinstance(obj, dict):
        if obj.get(key) not in (None, ""):
            return obj[key]
        obj = list(obj.values())
    if isinstance(obj, list):
        for value in obj:
            found = find_key(value, key)
            if found is not None:
                return found
    return None


def to_epoch(value: Any) -> Optional[int]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number / 1000 if number > 1e11 else number) or None


def wire_text(text: str) -> str:
    """The text darkob really sends: it converts markdown to metadata and strips."""
    try:
        from darkob.client.core import to_metadata

        text = to_metadata(text)["text"]
    except Exception:
        pass
    return text.strip()


def parse_scheduled_item(item: dict) -> Optional[ServerMessage]:
    nested = item.get("message") if isinstance(item.get("message"), dict) else {}
    message_id = item.get("message_id") or nested.get("message_id")
    if message_id is None:
        return None
    text = item.get("text", nested.get("text"))
    # "scheduled_time" is the name darkob uses in the request. "time" is deliberately
    # last: on ordinary messages it is the creation time, not the schedule.
    when = None
    for key in ("scheduled_time", "schedule_time", "send_time", "time"):
        when = to_epoch(item.get(key) or find_key(item, key))
        if when:
            break
    return ServerMessage(str(message_id), str(text or ""), when)


def created_message_id(response: dict) -> Optional[str]:
    """Only trusted locations: never recurse into chat_update (it holds OTHER message ids)."""
    for key in ("scheduled_message_update", "scheduled_message", "message_update", "message"):
        node = response.get(key)
        if isinstance(node, dict) and node.get("message_id") is not None:
            return str(node["message_id"])
    value = response.get("message_id")
    return None if value is None else str(value)


class ShadAdapter:
    """One adapter per account; wraps one darkob client."""

    def __init__(self, raw: Any):
        self.raw = raw

    async def _call(self, name: str, *args: Any, **kwargs: Any) -> Any:
        method = getattr(self.raw, name, None)
        if method is None:
            raise AppError(f"این متد در darkob وجود ندارد: {name}", "unsupported")
        try:
            response = await asyncio.wait_for(method(*args, **kwargs), TIMEOUT)
        except Exception as exc:
            raise classify(exc) from exc
        if response is None:  # darkob returns None after exhausting its retries
            raise AppError(f"پاسخی از سرور نرسید ({name}).", "network", True)
        response = plain(response)
        if isinstance(response, dict):
            status = response.get("status")
            if isinstance(status, str) and status.upper().startswith(("ERROR", "INVALID", "TOO_")):
                raise AppError(f"سرور درخواست را رد کرد (status={status}).", "rejected")
        return response

    async def my_guid(self) -> Optional[str]:
        return find_key(await self._call("get_me", refresh=True), "user_guid")

    async def chats(self) -> list:
        response = await self._call("get_chats", all_pages=True)
        chats = response.get("chats") if isinstance(response, dict) else response
        if not isinstance(chats, list):
            raise AppError("پاسخ نامعتبر هنگام دریافت گروه‌ها.", "invalid_response")
        return chats

    async def list_scheduled(self, guid: str) -> Tuple[List[ServerMessage], bool]:
        """All pages. Returns (messages, complete)."""
        found: dict = {}
        start_id = None
        seen_ids = set()
        for _ in range(MAX_PAGES):
            response = await self._call("get_scheduled_messages", chat=guid, start_id=start_id)
            if not isinstance(response, dict):
                raise AppError("پاسخ نامعتبر برای پیام‌های زمان‌بندی‌شده.", "invalid_response")
            items = response.get("messages", [])
            if not isinstance(items, list):
                raise AppError("ساختار پیام‌های زمان‌بندی‌شده نامعتبر است.", "invalid_response")
            complete = True
            for item in items:
                parsed = parse_scheduled_item(item) if isinstance(item, dict) else None
                if parsed is None:
                    complete = False  # something is there that we cannot read
                else:
                    found[parsed.message_id] = parsed
            if not response.get("has_continue"):
                return list(found.values()), complete
            start_id = response.get("next_start_id")
            if not start_id or start_id in seen_ids:
                break
            start_id = str(start_id)
            seen_ids.add(start_id)
        return list(found.values()), False

    async def schedule_text(self, guid: str, text: str, when_ts: int) -> Optional[str]:
        response = await self._call("send_message", chat=guid, text=text, schedule_time=int(when_ts))
        if not isinstance(response, dict) or not response:
            raise AppError("پاسخ سرور خالی بود؛ ثبت تأیید نشد.", "invalid_response", True)
        return created_message_id(response)

    async def delete_scheduled(self, guid: str, message_id: str) -> None:
        await self._call("delete_message", chat=guid, message_id=message_id, type="Scheduled")

    async def send_now(self, guid: str, message_id: str) -> None:
        await self._call("send_now_scheduled_message", chat=guid, message_id=message_id)

    async def recent_messages(self, guid: str, limit: int = 25) -> list:
        response = await self._call("get_last_messages", chat=guid, limit=limit)
        return response.get("messages", []) if isinstance(response, dict) else []

    async def poll_status(self, poll_id: str) -> dict:
        response = await self._call("get_poll_status", poll_id=poll_id)
        status = response.get("poll_status", response) if isinstance(response, dict) else None
        return status if isinstance(status, dict) else {}

    async def vote(self, poll_id: str, index: int) -> None:
        await self._call("vote_poll", poll_id=poll_id, selection_index=index)

    async def logout(self) -> None:
        # confirm=False is essential: the default calls input() and sys.exit().
        await self._call("logout", confirm=False)

    async def close(self) -> None:
        """Local disconnect only. The saved session stays on disk."""
        from utils.logger import log

        if getattr(self.raw, "connection", None) is not None:
            try:
                await self.raw.close()
            except Exception as exc:
                log.warning("close failed: %s", classify(exc))
        session = getattr(self.raw, "session", None)
        if session is not None:
            session.close()


def _new_client(session_base: Path, **extra: Any) -> Any:
    Shad = load_shad_class()
    return Shad(session=str(session_base), platform="shad_web", api_version=6,
                show_welcome=False, **extra)


async def connect_saved(session_base: Path) -> ShadAdapter:
    """Non-interactive connect using a saved session; never prompts."""
    if not Path(f"{session_base}.max").exists():
        raise AppError("نشستی ذخیره نشده است؛ ابتدا وارد شوید.", "auth_expired")
    adapter = None
    try:
        adapter = ShadAdapter(_new_client(session_base, continue_on_error=False))
        await asyncio.wait_for(adapter.raw.start(), TIMEOUT)
    except Exception as exc:
        if adapter:
            await adapter.close()
        error = classify(exc)
        if error.kind == "unexpected":  # darkob raises TypeError when get_me gets no reply
            error = AppError(str(error), "network")
        raise error from exc
    return adapter


async def interactive_login(session_base: Path) -> None:
    """Run darkob's own phone/OTP prompts in a separate thread and event loop,
    so other accounts' services keep running while the user types."""
    async def flow() -> None:
        client = _new_client(session_base)
        try:
            await client.start()
            if not client.session.is_logged_in:
                raise AppError("ورود کامل نشد.", "auth_failed")
        finally:
            await ShadAdapter(client).close()

    loop = asyncio.get_running_loop()
    future: asyncio.Future = loop.create_future()

    def finish(error: Optional[BaseException]) -> None:
        if not future.done():
            future.set_exception(error) if error else future.set_result(None)

    def worker() -> None:
        try:
            asyncio.run(flow())
            loop.call_soon_threadsafe(finish, None)
        except BaseException as exc:
            error = classify(exc)
            loop.call_soon_threadsafe(finish, AppError(f"ورود ناموفق بود: {error}", "auth_failed"))

    threading.Thread(target=worker, daemon=True).start()
    await future
