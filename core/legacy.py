"""One-time import of a v1 installation (session + data/config.json). Copies only."""
from __future__ import annotations

import os
import time
from pathlib import Path

from utils.config import load_legacy_config


def legacy_session(data: Path) -> Path | None:
    name = os.environ.get("CZX_SESSION_NAME", "shad_scheduler")
    home = Path(os.environ.get("DARKOB_SESSION_DIR") or Path.home() / ".darkob" / "sessions")
    # v1 used a bare name: darkob preferred a file in data/ (its cwd), else ~/.darkob/sessions.
    for path in (data / f"{name}.max", home / f"{name}.max"):
        if path.is_file():
            return path
    return None


def import_legacy(db, accounts, data: Path) -> str:
    if accounts.list() or db.get_setting("legacy_imported"):
        return ""
    source = legacy_session(data)
    if source is None:
        return ""
    account_id = accounts.adopt_session("حساب اصلی", source)
    note = "نشست نسخهٔ قبلی به «حساب اصلی» کپی شد."
    try:
        old = load_legacy_config(data / "config.json")
    except (OSError, ValueError) as exc:
        db.log_error(account_id, "legacy_import", "invalid_input", str(exc))
        old, note = {}, note + " فایل config.json قابل خواندن نبود."
    group = old.get("selected_group") or {}
    if group.get("guid"):
        db.execute("INSERT INTO groups(account_id,guid,title,can_send,selected,updated_at) VALUES(?,?,?,?,1,?)",
                   (account_id, group["guid"], group.get("title") or group["guid"],
                    int(bool(group.get("can_send", True))), int(time.time())))
    for entry in old.get("scheduled_history") or []:
        if not isinstance(entry, dict) or not entry.get("group_guid"):
            continue
        db.execute(
            "INSERT OR IGNORE INTO scheduled_messages(account_id,group_guid,message_id,text,scheduled_at,"
            "created_at,status,origin) VALUES(?,?,?,?,?,?,'registered','legacy')",
            (account_id, entry["group_guid"], entry.get("message_id"), entry.get("preview", ""),
             int(entry.get("when_ts") or 0), int(time.time())))
    db.set_setting("legacy_imported", True)
    return note
