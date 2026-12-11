"""Single running instance per data directory (Windows and POSIX/Termux)."""
from __future__ import annotations

import os
from pathlib import Path


def acquire(directory: Path):
    """Return an open handle holding the lock, or None if another instance has it."""
    directory.mkdir(parents=True, exist_ok=True)
    handle = open(directory / "app.lock", "a+")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle
