"""Builds and owns every service. Entry points (CLI now, GUI in Phase 5) call
``Application.build`` instead of wiring classes themselves."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable, Optional

from database.db import Database
from modules.auto_poll import AutoPoll
from modules.group_manager import GroupManager

from .account_manager import AccountManager
from .event_bus import EventBus
from .event_store import EventStore
from .message_manager import MessageManager
from .scheduler import TICK, ServiceEngine
from .service_registry import ServiceRegistry


@dataclass
class Application:
    directory: Path
    registry: ServiceRegistry
    db: Database
    bus: EventBus
    events: EventStore
    accounts: AccountManager
    groups: GroupManager
    messages: MessageManager
    auto_poll: AutoPoll
    engine: ServiceEngine

    @classmethod
    def build(cls, directory: Path, *, connector: Optional[Callable[[Path], Awaitable]] = None,
              login_func: Optional[Callable[[Path], Awaitable]] = None, tick: float = TICK) -> "Application":
        directory = Path(directory)
        db = Database(directory / "scheduler.db")  # may raise MigrationError; nothing else is created then
        bus = EventBus()
        events = EventStore(db, bus)
        accounts = AccountManager(db, directory, connector, login_func, bus=bus)
        messages = MessageManager(db, accounts, db.get_setting("interval", 1.5), bus=bus)
        groups = GroupManager(db, accounts)
        auto_poll = AutoPoll(db, accounts)
        engine = ServiceEngine(db, accounts, messages, auto_poll, tick, bus=bus)
        registry = ServiceRegistry()
        app = cls(directory, registry, db, bus, events, accounts, groups, messages, auto_poll, engine)
        for name in ("db", "bus", "events", "accounts", "groups", "messages", "auto_poll", "engine"):
            registry.register(name, getattr(app, name))
        return app

    async def shutdown(self) -> None:
        """Stop services, close connections, flush async listeners, close the database."""
        try:
            await self.engine.stop_all()
            await self.accounts.close_all()
            await self.bus.drain()
        finally:
            self.events.close()
            self.db.close()
