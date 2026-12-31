"""
Safe JSON storage shared by the duck races (bot.py) and Fireball (fireball.py).

Every save writes two identical copies: the main file, then <name>.json.bak.
Only one is being replaced at any moment, so at least one is always readable.
If the main file is damaged or missing, loading restores it from the backup.
Damaged files are kept as <name>.json.corrupt instead of being overwritten.

Both copies live in the same folder. This does not protect against the whole
folder being wiped, so on Railway the data/ folder still needs a volume.
"""

import json
import logging
import os
from pathlib import Path

log = logging.getLogger("duckbot.storage")


def _with_extra(path: Path, extra: str) -> Path:
    return path.with_name(path.name + extra)


def _read(path: Path) -> dict | None:
    """The file's contents, or None if it's missing or damaged. A damaged file is
    set aside. Other read errors (permissions, disk) are raised: treating those as
    "no data" would let the next save wipe a perfectly good file."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except FileNotFoundError:
        return None
    except ValueError:      # bad JSON or bad text encoding
        pass
    aside = _with_extra(path, ".corrupt")
    log.error("%s is damaged; keeping it as %s", path, aside.name)
    path.replace(aside)
    return None


def _write(path: Path, text: str) -> None:
    tmp = _with_extra(path, ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def load_json(path: Path) -> dict:
    data = _read(path)
    if data is not None:
        return data
    backup = _with_extra(path, ".bak")
    data = _read(backup)
    if data is None:
        return {}
    log.warning("Restored %s from %s", path, backup.name)
    _write(path, json.dumps(data, indent=2))
    return data


def save_json(path: Path, data: dict) -> None:
    text = json.dumps(data, indent=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    _write(path, text)
    try:
        _write(_with_extra(path, ".bak"), text)
    except OSError:
        log.exception("Saved %s but could not update its backup", path)
