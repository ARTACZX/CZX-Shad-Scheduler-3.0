"""Terminal UI helpers: colors, banner, async-friendly numeric prompts."""
from __future__ import annotations

import asyncio
import os
import sys
import threading
from typing import Optional

from core.version import TAGLINE, VERSION

from .persian import fa, normalize_digits

_ANSI = {
    "red": "31", "green": "32", "yellow": "33", "blue": "34",
    "magenta": "35", "cyan": "36", "bold": "1", "dim": "2",
}
_colors = True


class UserAbort(Exception):
    """Raised when stdin is closed (EOF)."""


def set_colors(enabled: bool) -> None:
    global _colors
    _colors = bool(enabled)


def colors_active() -> bool:
    return _colors and sys.stdout.isatty() and "NO_COLOR" not in os.environ


def paint(text: str, color: Optional[str] = None) -> str:
    if color and colors_active():
        return f"\033[{_ANSI[color]}m{text}\033[0m"
    return text


def say(text: str = "", color: Optional[str] = None) -> None:
    print(paint(fa(text), color))


def ok(text: str) -> None:
    say("✔ " + text, "green")


def err(text: str) -> None:
    say("✖ " + text, "red")


def warn(text: str) -> None:
    say("⚠ " + text, "yellow")


def info(text: str) -> None:
    say("ℹ " + text, "cyan")


def rule() -> None:
    print(paint("─" * 44, "dim"))


def banner() -> None:
    inner = 42
    lines = [fa(TAGLINE), "CZX SHAD SCHEDULER", f"v{VERSION}"]
    print(paint("╔" + "═" * inner + "╗", "cyan"))
    for line in lines:
        pad = max(inner - len(line), 0)
        left = pad // 2
        print(paint("║", "cyan") + " " * left + paint(line, "bold")
              + " " * (pad - left) + paint("║", "cyan"))
    print(paint("╚" + "═" * inner + "╝", "cyan"))


async def aask(prompt: str = "") -> str:
    """Read one line without blocking the event loop (daemon thread: Ctrl+C exits cleanly)."""
    if prompt:
        print(paint(fa(prompt), "bold"), end=" ", flush=True)
    loop = asyncio.get_running_loop()
    fut: asyncio.Future = loop.create_future()

    def _resolve(value, exc):
        if fut.done():
            return
        if exc:
            fut.set_exception(exc)
        else:
            fut.set_result(value)

    def worker():
        try:
            loop.call_soon_threadsafe(_resolve, input(), None)
        except EOFError:
            loop.call_soon_threadsafe(_resolve, None, UserAbort())
        except Exception as exc:  # pragma: no cover
            loop.call_soon_threadsafe(_resolve, None, exc)

    threading.Thread(target=worker, daemon=True).start()
    return (await fut).strip()


async def ask_int(prompt: str, low: int, high: int, allow_cancel: bool = True) -> Optional[int]:
    """Ask for a number in [low, high]. '0' cancels (returns None) when allowed."""
    while True:
        raw = normalize_digits(await aask(prompt))
        if allow_cancel and raw == "0":
            return None
        if raw.isdigit() and low <= int(raw) <= high:
            return int(raw)
        err(f"یک عدد بین {low} تا {high} وارد کنید" + (" (۰ = بازگشت)." if allow_cancel else "."))


async def confirm(prompt: str) -> bool:
    while True:
        raw = (await aask(prompt + " [بله=y / خیر=n]:")).lower()
        if raw in ("y", "yes", "بله", "ب"):
            return True
        if raw in ("n", "no", "خیر", "خ", ""):
            return False
        err("لطفاً y یا n وارد کنید.")
