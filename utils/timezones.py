"""Configurable time zones and daily activity windows."""
from __future__ import annotations

from datetime import datetime, timedelta, tzinfo

from .jalali import TEHRAN, parse_time


def get_zone(name: str) -> tzinfo:
    if name == "Asia/Tehran":
        return TEHRAN
    from zoneinfo import ZoneInfo

    try:
        return ZoneInfo(name)
    except Exception as exc:
        raise ValueError(f"منطقهٔ زمانی ناشناخته: {name}") from exc


def window_start(now: datetime, start: str, end: str, zone: str):
    """Start of the daily window containing ``now`` (or None). start > end spans midnight."""
    local = now.astimezone(get_zone(zone))
    sh, sm = parse_time(start)
    eh, em = parse_time(end)
    for offset in (0, 1):
        begin = (local - timedelta(days=offset)).replace(hour=sh, minute=sm, second=0, microsecond=0)
        finish = begin.replace(hour=eh, minute=em)
        if finish <= begin:
            finish += timedelta(days=1)
        if begin <= local < finish:
            return begin
    return None
