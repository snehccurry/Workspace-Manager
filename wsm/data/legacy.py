"""Bring settings over from Workspace Manager 1.x (the Tkinter dock).

1.x kept a TinyDB ``config.json`` next to the program::

    {"_default": {"1": {"type": "default_settings", ...},
                  "2": {"type": "user_settings", "animations": "False",
                        "show_labels": "True", "auto_hide": "False", ...}}}

Mapping: ``animations`` → *Animations*, ``show_labels`` (1.x's "Show numbers before Desktop")
→ *Show desktop numbers*, ``auto_hide`` → the dock's *Auto-hide* mode. ``elgato_on_startup``
was never wired up in 1.x and is ignored. The old file is only read, never changed.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

__all__ = ["LEGACY_NAME", "find_legacy_config", "read_legacy_config", "legacy_changes"]

log = logging.getLogger(__name__)

LEGACY_NAME = "config.json"
_MAX_BYTES = 256 * 1024


def _flag(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    return None


def read_legacy_config(path: Path) -> dict[str, Any] | None:
    """The 1.x ``user_settings`` record of *path*, or None when it isn't a 1.x config."""
    try:
        if not path.is_file() or path.stat().st_size > _MAX_BYTES:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    table = data.get("_default") if isinstance(data, dict) else None
    if not isinstance(table, dict):
        return None
    for record in table.values():
        if isinstance(record, dict) and record.get("type") == "user_settings":
            return record
    return None


def legacy_changes(record: dict[str, Any]) -> dict[str, Any]:
    """Settings changes for a 1.x ``user_settings`` record (pure; tested)."""
    out: dict[str, Any] = {}
    animations = _flag(record.get("animations"))
    if animations is not None:
        out["animations"] = animations
    numbers = _flag(record.get("show_labels"))
    if numbers is not None:
        out["dock_show_numbers"] = numbers
    auto_hide = _flag(record.get("auto_hide"))
    if auto_hide is not None:
        out["dock_mode"] = "autohide" if auto_hide else "pinned"
    return out


def _default_roots() -> list[Path]:
    roots = [Path.cwd(), Path(sys.executable).resolve().parent]
    home = Path.home()
    for name in ("Desktop", "Downloads", "Documents"):
        roots += [home / name / "Workspace-Manager", home / name / "Workspace Manager", home / name / "Workspace-Manager-main"]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        roots.append(Path(local) / "Programs" / "Workspace Manager")
    return roots


def find_legacy_config(roots: Iterable[Path] | None = None) -> Path | None:
    """The first 1.x ``config.json`` found in *roots* (default: the current folder, the program's
    folder and the usual download locations)."""
    for root in roots if roots is not None else _default_roots():
        candidate = Path(root) / LEGACY_NAME
        if read_legacy_config(candidate) is not None:
            return candidate
    return None
