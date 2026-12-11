"""Data directory location and read-only access to the v1 JSON configuration."""
from __future__ import annotations

import json
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    return Path(os.environ.get("CZX_DATA_DIR") or PROJECT_ROOT / "data").resolve()


def load_legacy_config(path: Path) -> dict:
    """v1 data/config.json, or {} when absent. A broken file raises ValueError."""
    if not path.exists():
        return {}
    loaded = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(loaded, dict):
        raise ValueError("config.json root is not an object")
    return loaded
