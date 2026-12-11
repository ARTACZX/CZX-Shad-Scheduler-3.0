"""In-process event bus.

Publishers never fail because of subscribers: every handler error is caught and
logged. Coroutine handlers are scheduled on the running loop (and logged if
there is none). Events are immutable; payloads must hold plain, non-secret data.
"""
from __future__ import annotations

import asyncio
import inspect
import time
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Callable, Dict, List, Mapping, Optional, Set

WILDCARD = "*"
Handler = Callable[["Event"], Any]


@dataclass(frozen=True)
class Event:
    type: str
    account_id: Optional[str] = None
    entity: Optional[str] = None
    entity_id: Optional[str] = None
    payload: Mapping[str, Any] = field(default_factory=dict)
    at: int = field(default_factory=lambda: int(time.time()))


class EventBus:
    def __init__(self) -> None:
        self._handlers: Dict[str, List[Handler]] = {}
        self._tasks: Set[asyncio.Task] = set()
        self.errors = 0  # handler failures since start (shown in diagnostics)

    def subscribe(self, event_type: str, handler: Handler) -> Callable[[], None]:
        """Register ``handler`` for one type, or ``"*"`` for all. Returns an unsubscribe function."""
        self._handlers.setdefault(event_type, []).append(handler)

        def unsubscribe() -> None:
            handlers = self._handlers.get(event_type, [])
            if handler in handlers:
                handlers.remove(handler)

        return unsubscribe

    def publish(self, event_type: str, *, account_id: Optional[str] = None, entity: Optional[str] = None,
                entity_id: Any = None, **payload: Any) -> Event:
        event = Event(event_type, account_id, entity, None if entity_id is None else str(entity_id),
                      MappingProxyType(dict(payload)))
        for handler in [*self._handlers.get(event_type, []), *self._handlers.get(WILDCARD, [])]:
            try:
                result = handler(event)
                if inspect.isawaitable(result):
                    self._schedule(result, event)
            except Exception:
                self._failed(event, handler)
        return event

    def _schedule(self, awaitable, event: Event) -> None:
        try:
            task = asyncio.get_running_loop().create_task(awaitable)
        except RuntimeError:
            awaitable.close()
            self._failed(event, None, "async handler needs a running event loop")
            return
        self._tasks.add(task)

        def done(t: asyncio.Task) -> None:
            self._tasks.discard(t)
            if not t.cancelled() and t.exception() is not None:
                self._failed(event, None, repr(t.exception()))

        task.add_done_callback(done)

    def _failed(self, event: Event, handler, detail: str = "") -> None:
        from utils.logger import log

        self.errors += 1
        name = getattr(handler, "__qualname__", repr(handler)) if handler else "async handler"
        fields = {"event": event.type, "handler": name}
        if detail:
            log.error("event handler failed", extra={"fields": {**fields, "detail": detail}})
        else:
            log.exception("event handler failed", extra={"fields": fields})

    async def drain(self) -> None:
        """Wait for scheduled async handlers (used at shutdown and in tests)."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)
