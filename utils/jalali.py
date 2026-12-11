"""Jalali (Persian) calendar conversion and Tehran-time scheduling helpers."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Optional, Tuple

from .persian import normalize_digits


def _load_tehran():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("Asia/Tehran")
    except Exception:
        # Iran abolished DST in 2022; fixed +03:30 is a safe fallback.
        return timezone(timedelta(hours=3, minutes=30), "Asia/Tehran")


TEHRAN = _load_tehran()

MONTHS = [
    "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
    "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
]

_G_DAYS = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]


def gregorian_to_jalali(gy: int, gm: int, gd: int) -> Tuple[int, int, int]:
    gy2 = gy + 1 if gm > 2 else gy
    days = (355666 + 365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100
            + (gy2 + 399) // 400 + gd + _G_DAYS[gm - 1])
    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm, jd = 1 + days // 31, 1 + days % 31
    else:
        jm, jd = 7 + (days - 186) // 30, 1 + (days - 186) % 30
    return jy, jm, jd


def jalali_to_gregorian(jy: int, jm: int, jd: int) -> Tuple[int, int, int]:
    jy += 1595
    days = (-355668 + 365 * jy + (jy // 33) * 8 + ((jy % 33) + 3) // 4 + jd
            + ((jm - 1) * 31 if jm < 7 else ((jm - 7) * 30 + 186)))
    gy = 400 * (days // 146097)
    days %= 146097
    if days > 36524:
        days -= 1
        gy += 100 * (days // 36524)
        days %= 36524
        if days >= 365:
            days += 1
    gy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        gy += (days - 1) // 365
        days = (days - 1) % 365
    gd = days + 1
    leap = (gy % 4 == 0 and gy % 100 != 0) or gy % 400 == 0
    month_days = [0, 31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    gm = 0
    while gm < 13 and gd > month_days[gm]:
        gd -= month_days[gm]
        gm += 1
    return gy, gm, gd


def is_valid_jalali(jy: int, jm: int, jd: int) -> bool:
    if not (1300 <= jy <= 1600 and 1 <= jm <= 12 and 1 <= jd <= 31):
        return False
    if jm >= 7 and jd > 30:
        return False
    # Round trip catches Esfand 30 in non-leap years.
    try:
        g = jalali_to_gregorian(jy, jm, jd)
        return gregorian_to_jalali(*g) == (jy, jm, jd)
    except Exception:
        return False


_DATE_RE = re.compile(r"^(\d{4})/(\d{1,2})/(\d{1,2})$")
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")


def parse_jalali_date(text: str) -> Tuple[int, int, int]:
    """Parse ``YYYY/MM/DD`` (Persian or ASCII digits). Raises ValueError (Persian message)."""
    m = _DATE_RE.match(normalize_digits(text).strip())
    if not m:
        raise ValueError("فرمت تاریخ نادرست است. نمونه صحیح: 1405/09/20")
    jy, jm, jd = (int(x) for x in m.groups())
    if not is_valid_jalali(jy, jm, jd):
        raise ValueError("این تاریخ در تقویم جلالی وجود ندارد.")
    return jy, jm, jd


def parse_time(text: str) -> Tuple[int, int]:
    """Parse ``HH:MM`` (24h). Raises ValueError (Persian message)."""
    m = _TIME_RE.match(normalize_digits(text).strip())
    if not m:
        raise ValueError("فرمت ساعت نادرست است. نمونه صحیح: 21:30")
    h, mi = int(m.group(1)), int(m.group(2))
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        raise ValueError("ساعت یا دقیقه معتبر نیست.")
    return h, mi


def now_tehran() -> datetime:
    return datetime.now(TEHRAN)


def build_schedule_datetime(date_text: str, time_text: str,
                            now: Optional[datetime] = None, tz: tzinfo = TEHRAN) -> datetime:
    """Return an aware datetime in ``tz`` (default Tehran); reject past or current times."""
    jy, jm, jd = parse_jalali_date(date_text)
    h, mi = parse_time(time_text)
    gy, gm, gd = jalali_to_gregorian(jy, jm, jd)
    when = datetime(gy, gm, gd, h, mi, tzinfo=tz)
    ref = now or datetime.now(tz)
    if when <= ref:
        raise ValueError("زمان انتخاب‌شده گذشته است. یک زمان آینده وارد کنید.")
    return when


def format_date(dt: datetime, tz: tzinfo = TEHRAN) -> str:
    d = dt.astimezone(tz)
    jy, jm, jd = gregorian_to_jalali(d.year, d.month, d.day)
    return f"{jy:04d}/{jm:02d}/{jd:02d}"


def format_datetime(dt: datetime, tz: tzinfo = TEHRAN) -> str:
    return f"{format_date(dt, tz)} - {dt.astimezone(tz):%H:%M}"


def format_long(dt: datetime, tz: tzinfo = TEHRAN) -> str:
    d = dt.astimezone(tz)
    jy, jm, jd = gregorian_to_jalali(d.year, d.month, d.day)
    return f"{jd} {MONTHS[jm - 1]} {jy} ساعت {d:%H:%M}"


def timestamp_to_datetime(ts) -> Optional[datetime]:
    """Unix timestamp (seconds or milliseconds) -> aware Tehran datetime, or None."""
    try:
        value = float(ts)
    except (TypeError, ValueError):
        return None
    if value > 1e11:  # milliseconds
        value /= 1000.0
    try:
        return datetime.fromtimestamp(value, TEHRAN)
    except (OverflowError, OSError, ValueError):
        return None
