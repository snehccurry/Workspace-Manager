"""CSV and JSON exports of the usage history (Insights → Export).

CSV files are UTF-8 with a BOM (so Excel opens them correctly) and guarded against formula
injection: a cell starting with ``= + - @`` gets a leading apostrophe.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import date
from pathlib import Path
from typing import Any

from wsm import __version__
from wsm.core.models import SOURCE_LABELS
from wsm.data.repository import Repository, iso

__all__ = ["switches_csv", "time_csv", "everything_json", "write_text", "safe_cell"]


def safe_cell(value: Any) -> Any:
    """Neutralize spreadsheet formulas in text cells."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _csv(header: list[str], rows: list[list[Any]]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(header)
    for r in rows:
        w.writerow([safe_cell(v) for v in r])
    return "﻿" + buf.getvalue()


def switches_csv(repo: Repository, start: date, end: date) -> str:
    """Every switch in the range: time, from, to, desktop name, how."""
    rows = [
        [
            iso(ev.at),
            "" if ev.from_index is None else ev.from_index + 1,
            ev.to_index + 1,
            ev.to_name,
            SOURCE_LABELS.get(ev.source, ev.source),
        ]
        for ev in repo.switches(start, end)
    ]
    return _csv(["time", "from_desktop", "to_desktop", "desktop_name", "how"], rows)


def time_csv(repo: Repository, start: date, end: date) -> str:
    """Time spent on each desktop: one row per stretch of activity."""
    rows = [
        [s.desktop_index + 1, s.desktop_name, iso(s.started_at), iso(s.ended_at), s.seconds, round(s.seconds / 60, 1)]
        for s in repo.spans(start, end)
    ]
    return _csv(["desktop", "desktop_name", "started", "ended", "active_seconds", "active_minutes"], rows)


def everything_json(repo: Repository, exported_at: str) -> str:
    """All history, macros and workspaces as one JSON document."""
    payload = {"app": "Workspace Manager", "version": __version__, "exported_at": exported_at, **repo.export_dict()}
    return json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n"


def write_text(path: str | Path, text: str) -> None:
    """Write an export (UTF-8, no newline translation)."""
    Path(path).write_text(text, encoding="utf-8", newline="")
