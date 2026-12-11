#!/usr/bin/env python3
"""CZX Shad Scheduler — entry point (CLI)."""
from __future__ import annotations

import asyncio
import importlib
import os
import sys
import traceback

REQUIRED = {"darkob": "darkob", "aiohttp": "aiohttp", "aiofiles": "aiofiles", "Crypto": "pycryptodome"}


def check_dependencies() -> bool:
    """Show the ORIGINAL import error and which interpreter produced it."""
    ok = True
    if sys.version_info < (3, 10):
        print(f"Python 3.10+ is required (darkob 1.20.0). Found {sys.version.split()[0]}.")
        return False
    for module, package in REQUIRED.items():
        try:
            importlib.import_module(module)
        except Exception as exc:
            ok = False
            missing = isinstance(exc, ModuleNotFoundError) and exc.name == module
            print(f"\n[dependency] {package}: " + ("not installed" if missing else "installed but failed to import"))
            print(f"Interpreter: {sys.executable}")
            traceback.print_exc()
            print(f'Fix: "{sys.executable}" -m pip install -r requirements.txt')
    return ok


async def amain() -> int:
    from cli.app import run
    from cli.common import Context
    from core.application import Application
    from core.legacy import import_legacy
    from database.db import MigrationError
    from utils import persian, terminal as t
    from utils.config import data_dir
    from utils.lock import acquire
    from utils.logger import log, setup_logging

    directory = data_dir()
    lock = acquire(directory)
    if lock is None:
        print("Another CZX Shad Scheduler is already using this data folder.")
        return 1
    setup_logging(directory / "logs")
    try:
        app = Application.build(directory)
    except MigrationError as exc:
        log.error("database upgrade refused", extra={"fields": {"detail": str(exc)}})
        print(f"\n[database] {exc}\nYour data was not modified. The application will now exit.")
        lock.close()
        return 1
    if app.db.last_backup:
        t.info(f"پایگاه داده ارتقا یافت؛ نسخهٔ پشتیبان تأییدشده: {app.db.last_backup.name}")
    db, accounts, messages, engine = app.db, app.accounts, app.messages, app.engine
    ctx = Context(db, accounts, app.groups, messages, app.auto_poll, engine)
    persian.set_enabled(db.get_setting("persian_shaping", True))
    t.set_colors(db.get_setting("colors", True))
    try:
        note = import_legacy(db, accounts, directory)
        if note:
            t.info(note)
        interrupted = messages.recover_interrupted()
        if interrupted:
            t.warn(f"{interrupted} ثبت ناتمام به وضعیت unknown رفت؛ همگام‌سازی کنید.")
        pending = len(messages.list(status="queued"))
        if pending:
            t.info(f"{pending} پیام در صف است؛ برای ثبت، Start All Services را بزنید.")
        await run(ctx)
    except t.UserAbort:
        pass
    finally:
        await app.shutdown()
        lock.close()
        t.info("خداحافظ!")
    return 0


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    if os.name == "nt":
        os.system("")  # enables ANSI colors in the Windows 10 console
    if not check_dependencies():
        return 1
    if "--check" in sys.argv:
        print("Dependencies OK.")
        return 0
    try:
        return asyncio.run(amain())
    except KeyboardInterrupt:
        print()
        return 130


if __name__ == "__main__":
    sys.exit(main())
