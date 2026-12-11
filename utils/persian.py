"""Persian terminal display helpers.

IMPORTANT: ``fa`` is for *terminal output only*. Never pass its result to Shad.
It does not fix the direction of text the user types into the terminal.
"""
from __future__ import annotations

try:  # graceful degradation when dependencies are missing
    import arabic_reshaper
    from bidi.algorithm import get_display

    AVAILABLE = True
except Exception:  # pragma: no cover - depends on environment
    arabic_reshaper = None  # type: ignore
    get_display = None  # type: ignore
    AVAILABLE = False

_enabled = True

_TO_ASCII = {ord(p): str(i) for i, p in enumerate("۰۱۲۳۴۵۶۷۸۹")}
_TO_ASCII.update({ord(a): str(i) for i, a in enumerate("٠١٢٣٤٥٦٧٨٩")})
_TO_FA = {ord(str(i)): p for i, p in enumerate("۰۱۲۳۴۵۶۷۸۹")}


def set_enabled(value: bool) -> None:
    """Turn terminal shaping on/off (setting for terminals that already render Persian)."""
    global _enabled
    _enabled = bool(value)


def is_active() -> bool:
    return _enabled and AVAILABLE


def fa(text) -> str:
    """Return ``text`` shaped for display in a terminal without RTL support."""
    s = str(text)
    if not is_active():
        return s
    try:
        return "\n".join(get_display(arabic_reshaper.reshape(line)) for line in s.split("\n"))
    except Exception:
        return s


def normalize_digits(text: str) -> str:
    """Convert Persian/Arabic-Indic digits to ASCII (for parsing user input)."""
    return str(text).translate(_TO_ASCII)


def to_persian_digits(text) -> str:
    return str(text).translate(_TO_FA)
