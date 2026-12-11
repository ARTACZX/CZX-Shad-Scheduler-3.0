"""Structured (JSON-lines) file logging with redaction of secrets.

Every record is one JSON object: ts, level, logger, msg, plus any ``fields``
passed as ``log.info("msg", extra={"fields": {...}})``. Redaction runs on the
message, on every field and on tracebacks, so phone numbers, auth tokens,
private keys and ``key=value`` secrets never reach the log file.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

log = logging.getLogger("czx")
log.addHandler(logging.NullHandler())

_PATTERNS = [
    (re.compile(r"-----BEGIN[^-]*PRIVATE KEY-----.*?(-----END[^-]*PRIVATE KEY-----|$)", re.S), "[key]"),
    (re.compile(r"\b[a-z]{32}\b"), "[auth]"),
    (re.compile(r"(?<![\w])(\+?98|0)9\d{9}(?!\d)"), "[phone]"),
    (re.compile(r"((auth|private_key|pass_key|phone_code|password)['\"]?\s*[:=]\s*)['\"]?[^'\",}\s]+", re.I),
     r"\1[hidden]"),
]

# Keys whose values are dropped entirely from logs, events and notifications.
SENSITIVE_KEYS = frozenset({
    "auth", "private_key", "pass_key", "phone_code", "phone_code_hash", "password", "session",
    "string_session", "phone", "phone_number", "code", "token", "key",
})
MAX_FIELD = 500


def redact(text: str) -> str:
    text = str(text)
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def sanitize(value: Any, depth: int = 0) -> Any:
    """Plain, JSON-safe, secret-free copy of ``value`` (for logs, events, notifications)."""
    if depth > 4:
        return "…"
    if isinstance(value, dict):
        return {str(k): sanitize(v, depth + 1) for k, v in value.items()
                if str(k).lower() not in SENSITIVE_KEYS}
    if isinstance(value, (list, tuple, set)):
        return [sanitize(v, depth + 1) for v in list(value)[:50]]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return redact(value)[:MAX_FIELD]


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": redact(record.getMessage()),
        }
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            entry.update({k: v for k, v in sanitize(fields).items() if k not in entry})
        if record.exc_info:
            entry["exc"] = redact(self.formatException(record.exc_info))
        return json.dumps(entry, ensure_ascii=False)


def setup_logging(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(directory / "app.log", maxBytes=1_000_000, backupCount=3,
                                  encoding="utf-8")
    handler.setFormatter(JsonFormatter())
    for name in ("czx", "darkob"):
        logger = logging.getLogger(name)
        logger.handlers = [handler]
        logger.setLevel(logging.INFO if name == "czx" else logging.WARNING)
        logger.propagate = False
