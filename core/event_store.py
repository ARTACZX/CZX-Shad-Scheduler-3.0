"""Persists every bus event to ``app_events`` (sanitized). Analytics, recovery
reports and the notification center read from this table in later phases."""
from __future__ import annotations

import json

from utils.logger import sanitize

from .event_bus import WILDCARD, Event, EventBus

MAX_PAYLOAD = 2000


class EventStore:
    def __init__(self, db, bus: EventBus):
        self.db = db
        self._unsubscribe = bus.subscribe(WILDCARD, self.record)

    def record(self, event: Event) -> None:
        payload = json.dumps(sanitize(dict(event.payload)), ensure_ascii=False)
        if len(payload) > MAX_PAYLOAD:
            payload = json.dumps({"truncated": True})
        account = event.account_id
        if account is not None and not self.db.one("SELECT 1 FROM accounts WHERE id=?", (account,)):
            account = None  # e.g. the event that reports an account's removal
        self.db.execute(
            "INSERT INTO app_events(at,type,account_id,entity,entity_id,payload) VALUES(?,?,?,?,?,?)",
            (event.at, event.type, account, event.entity, event.entity_id, payload))

    def recent(self, limit: int = 50, event_type: str = None, account_id: str = None) -> list:
        clauses, params = [], []
        for clause, value in (("type=?", event_type), ("account_id=?", account_id)):
            if value is not None:
                clauses.append(clause)
                params.append(value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return self.db.all(f"SELECT * FROM app_events {where} ORDER BY id DESC LIMIT ?", (*params, limit))

    def close(self) -> None:
        self._unsubscribe()
