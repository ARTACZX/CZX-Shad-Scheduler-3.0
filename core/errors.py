"""Error taxonomy. ``maybe_executed`` means the server may have performed the action."""
from __future__ import annotations

import asyncio


class AppError(Exception):
    kind = "error"

    def __init__(self, message: str, kind: str = "", maybe_executed: bool = False):
        super().__init__(message)
        if kind:
            self.kind = kind
        self.maybe_executed = maybe_executed


class DuplicateError(AppError):
    kind = "duplicate"


def describe(exc: BaseException) -> str:
    from utils.logger import redact

    return redact(f"{type(exc).__name__}: {exc}")[:300]


def classify(exc: BaseException) -> AppError:
    """Map darkob/aiohttp exceptions (by class name, see darkob.client.exceptions)."""
    if isinstance(exc, AppError):
        return exc
    names = {cls.__name__ for cls in type(exc).__mro__}
    detail = describe(exc)

    def make(kind: str, label: str, maybe: bool = False) -> AppError:
        return AppError(f"{label} ({detail})", kind, maybe)

    if names & {"ImportError", "ModuleNotFoundError"}:
        return make("dependency", "خطای وابستگی")
    if names & {"NotRegistered", "InvalidAccess"}:
        return make("auth_expired", "نشست منقضی یا نامعتبر است")
    if "TooRequests" in names:
        return make("rate_limit", "محدودیت تعداد درخواست")
    if "NoConnection" in names:
        return make("network", "کلاینت متصل نیست")
    if names & {"ServerError", "InternalProblem", "ErrorTryAgain", "ErrorMessageTry"}:
        return make("server", "خطای سرور شاد", True)
    if names & {"InvalidInput", "MessageTooLong", "InvalidGroupLink", "InvalidChatInput", "InvalidUsername"}:
        return make("invalid_input", "ورودی نامعتبر (گروه، شناسه یا متن)")
    if "ClientError" in names and not any(c.__module__.startswith("aiohttp") for c in type(exc).__mro__):
        return make("rejected", "سرور درخواست را رد کرد")
    if isinstance(exc, (asyncio.TimeoutError, ConnectionError, OSError)) or names & {"NetworkError", "ClientError"}:
        return make("network", "خطای شبکه", True)
    return make("unexpected", "خطای غیرمنتظره", True)
