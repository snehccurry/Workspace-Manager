"""All SQL lives here. Methods take and return the plain types from :mod:`wsm.core.models`.

Datetimes are stored as naive local ISO strings (``YYYY-MM-DDTHH:MM:SS``) from the injected
clock, so tests are deterministic and nothing here reads the wall clock.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from wsm.core.clock import Clock, SystemClock
from wsm.core.models import ActionEvent, Macro, Span, SwitchEvent, Workspace, WorkspaceDesktop
from wsm.data.db import open_database

__all__ = ["Repository", "iso"]

log = logging.getLogger(__name__)


def iso(dt: datetime) -> str:
    """Storage format for datetimes (seconds precision)."""
    return dt.replace(microsecond=0).isoformat(timespec="seconds")


def _dt(text: str) -> datetime:
    return datetime.fromisoformat(text)


def _day_bounds(start: date, end: date) -> tuple[str, str]:
    lo = datetime.combine(start, datetime.min.time())
    hi = datetime.combine(end + timedelta(days=1), datetime.min.time())
    return iso(lo), iso(hi)


class Repository:
    """The app's SQLite store: usage history (switches, spans, actions), macros, workspaces, kv."""

    def __init__(self, path: Path | str, clock: Clock | None = None) -> None:
        self.path = Path(path)
        self.clock: Clock = clock or SystemClock()
        self.conn, self.recovered_from = open_database(self.path)
        self._depth = 0
        self.closed = False

    # ------------------------------------------------------------------ plumbing
    def close(self) -> None:
        """Checkpoint the WAL and close (idempotent)."""
        if self.closed:
            return
        self.closed = True
        try:
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.DatabaseError:
            pass
        self.conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """``BEGIN IMMEDIATE`` … ``COMMIT`` (nested calls join the outer transaction)."""
        if self._depth:
            self._depth += 1
            try:
                yield self.conn
            finally:
                self._depth -= 1
            return
        self.conn.execute("BEGIN IMMEDIATE")
        self._depth = 1
        try:
            yield self.conn
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        finally:
            self._depth = 0

    def _now(self) -> str:
        return iso(self.clock.now())

    # ------------------------------------------------------------------ kv
    def kv_get(self, key: str, default: Any = None) -> Any:
        """JSON value stored under *key* (``default`` when missing or unreadable)."""
        row = self.conn.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except ValueError:
            return default

    def kv_set(self, key: str, value: Any) -> None:
        """Store *value* (JSON-serializable) under *key*; ``None`` deletes it."""
        if value is None:
            self.conn.execute("DELETE FROM kv WHERE key=?", (key,))
            return
        self.conn.execute(
            "INSERT INTO kv(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value)),
        )

    # ------------------------------------------------------------------ switches
    def add_switch(self, from_index: int | None, to_index: int, to_name: str, source: str, at: datetime | None = None) -> int:
        """Record a desktop switch; returns its id."""
        cur = self.conn.execute(
            "INSERT INTO switches(at, from_index, to_index, to_name, source) VALUES(?,?,?,?,?)",
            (iso(at) if at else self._now(), from_index, to_index, to_name or "", source),
        )
        return int(cur.lastrowid or 0)

    def switches(self, start: date, end: date) -> list[SwitchEvent]:
        """Switches on dates ``[start, end]``, oldest first."""
        lo, hi = _day_bounds(start, end)
        rows = self.conn.execute(
            "SELECT * FROM switches WHERE at >= ? AND at < ? ORDER BY at, id", (lo, hi)
        ).fetchall()
        return [
            SwitchEvent(r["id"], _dt(r["at"]), r["from_index"], r["to_index"], r["to_name"], r["source"]) for r in rows
        ]

    def switch_count(self) -> int:
        """All switches ever recorded."""
        return int(self.conn.execute("SELECT COUNT(*) FROM switches").fetchone()[0])

    # ------------------------------------------------------------------ spans
    def add_span(self, desktop_index: int, desktop_name: str, started_at: datetime, ended_at: datetime, seconds: int) -> int:
        """Record *seconds* of activity on a desktop."""
        cur = self.conn.execute(
            "INSERT INTO spans(desktop_index, desktop_name, started_at, ended_at, seconds) VALUES(?,?,?,?,?)",
            (desktop_index, desktop_name or "", iso(started_at), iso(ended_at), max(0, int(seconds))),
        )
        return int(cur.lastrowid or 0)

    def update_span(self, span_id: int, ended_at: datetime, seconds: int) -> None:
        """Extend an open span (heartbeat checkpoint)."""
        self.conn.execute(
            "UPDATE spans SET ended_at=?, seconds=? WHERE id=?", (iso(ended_at), max(0, int(seconds)), span_id)
        )

    def delete_span(self, span_id: int) -> None:
        """Drop a span (e.g. one that ended up shorter than a second)."""
        self.conn.execute("DELETE FROM spans WHERE id=?", (span_id,))

    def spans(self, start: date, end: date) -> list[Span]:
        """Spans overlapping dates ``[start, end]``, oldest first."""
        lo, hi = _day_bounds(start, end)
        rows = self.conn.execute(
            "SELECT * FROM spans WHERE ended_at >= ? AND started_at < ? ORDER BY started_at, id", (lo, hi)
        ).fetchall()
        return [
            Span(r["id"], r["desktop_index"], r["desktop_name"], _dt(r["started_at"]), _dt(r["ended_at"]), r["seconds"])
            for r in rows
        ]

    # ------------------------------------------------------------------ actions
    def add_action(self, kind: str, key: str, name: str, steps: int = 0, at: datetime | None = None) -> int:
        """Record a used shortcut / macro run / workspace launch."""
        cur = self.conn.execute(
            "INSERT INTO actions(at, kind, key, name, steps) VALUES(?,?,?,?,?)",
            (iso(at) if at else self._now(), kind, key, name or key, max(0, int(steps))),
        )
        return int(cur.lastrowid or 0)

    def actions(self, start: date, end: date) -> list[ActionEvent]:
        """Actions on dates ``[start, end]``, oldest first."""
        lo, hi = _day_bounds(start, end)
        rows = self.conn.execute(
            "SELECT * FROM actions WHERE at >= ? AND at < ? ORDER BY at, id", (lo, hi)
        ).fetchall()
        return [ActionEvent(r["id"], _dt(r["at"]), r["kind"], r["key"], r["name"], r["steps"]) for r in rows]

    def first_activity(self) -> date | None:
        """Date of the oldest record (None when there is no history)."""
        found: list[str] = []
        for table, col in (("switches", "at"), ("spans", "started_at"), ("actions", "at")):
            row = self.conn.execute(f"SELECT MIN({col}) FROM {table}").fetchone()  # noqa: S608 - fixed names
            if row and row[0]:
                found.append(row[0])
        return _dt(min(found)).date() if found else None

    def clear_history(self) -> None:
        """Delete all usage history (switches, spans, actions). Macros and workspaces stay."""
        with self.transaction():
            for table in ("switches", "spans", "actions"):
                self.conn.execute(f"DELETE FROM {table}")  # noqa: S608 - fixed names

    # ------------------------------------------------------------------ macros
    @staticmethod
    def _macro(r: sqlite3.Row) -> Macro:
        try:
            steps = json.loads(r["steps"])
        except ValueError:
            steps = []
        return Macro(
            id=r["id"],
            name=r["name"],
            icon=r["icon"],
            color=r["color"],
            steps=steps if isinstance(steps, list) else [],
            position=r["position"],
            stop_on_error=bool(r["stop_on_error"]),
        )

    def macros(self) -> list[Macro]:
        """All macros in deck order."""
        rows = self.conn.execute("SELECT * FROM macros ORDER BY position, id").fetchall()
        return [self._macro(r) for r in rows]

    def macro(self, macro_id: int) -> Macro | None:
        """One macro (None when gone)."""
        r = self.conn.execute("SELECT * FROM macros WHERE id=?", (macro_id,)).fetchone()
        return self._macro(r) if r else None

    def save_macro(self, macro: Macro) -> int:
        """Insert (``id == 0``) or update *macro*; returns its id."""
        values = (macro.name, macro.icon, macro.color, json.dumps(macro.steps), macro.position, int(macro.stop_on_error))
        if macro.id:
            self.conn.execute(
                "UPDATE macros SET name=?, icon=?, color=?, steps=?, position=?, stop_on_error=? WHERE id=?",
                (*values, macro.id),
            )
            return macro.id
        cur = self.conn.execute(
            "INSERT INTO macros(name, icon, color, steps, position, stop_on_error) VALUES(?,?,?,?,?,?)", values
        )
        return int(cur.lastrowid or 0)

    def delete_macro(self, macro_id: int) -> None:
        """Remove a macro."""
        self.conn.execute("DELETE FROM macros WHERE id=?", (macro_id,))

    def free_macro_position(self, slots: int) -> int | None:
        """First empty deck slot below *slots* (None when the deck is full)."""
        used = {m.position for m in self.macros()}
        for pos in range(slots):
            if pos not in used:
                return pos
        return None

    # ------------------------------------------------------------------ workspaces
    @staticmethod
    def _workspace(r: sqlite3.Row) -> Workspace:
        try:
            raw = json.loads(r["desktops"])
        except ValueError:
            raw = []
        desktops = [
            WorkspaceDesktop(str(d.get("name", "")), list(d.get("items", [])))
            for d in raw
            if isinstance(d, dict)
        ]
        return Workspace(
            id=r["id"],
            name=r["name"],
            icon=r["icon"],
            desktops=desktops,
            create_missing=bool(r["create_missing"]),
            rename_desktops=bool(r["rename_desktops"]),
            settle_ms=r["settle_ms"],
            return_to=r["return_to"],
            position=r["position"],
        )

    def workspaces(self) -> list[Workspace]:
        """All workspaces in display order."""
        rows = self.conn.execute("SELECT * FROM workspaces ORDER BY position, id").fetchall()
        return [self._workspace(r) for r in rows]

    def workspace(self, workspace_id: int) -> Workspace | None:
        """One workspace (None when gone)."""
        r = self.conn.execute("SELECT * FROM workspaces WHERE id=?", (workspace_id,)).fetchone()
        return self._workspace(r) if r else None

    def workspace_by_name(self, name: str) -> Workspace | None:
        """Case-insensitive lookup by name."""
        for ws in self.workspaces():
            if ws.name.strip().lower() == name.strip().lower():
                return ws
        return None

    def save_workspace(self, ws: Workspace) -> int:
        """Insert (``id == 0``) or update *ws*; returns its id."""
        desktops = json.dumps([{"name": d.name, "items": d.items} for d in ws.desktops])
        values = (
            ws.name,
            ws.icon,
            desktops,
            int(ws.create_missing),
            int(ws.rename_desktops),
            int(ws.settle_ms),
            int(ws.return_to),
            int(ws.position),
        )
        if ws.id:
            self.conn.execute(
                "UPDATE workspaces SET name=?, icon=?, desktops=?, create_missing=?, rename_desktops=?, "
                "settle_ms=?, return_to=?, position=? WHERE id=?",
                (*values, ws.id),
            )
            return ws.id
        if not ws.position:
            row = self.conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM workspaces").fetchone()
            values = (*values[:-1], int(row[0]))
        cur = self.conn.execute(
            "INSERT INTO workspaces(name, icon, desktops, create_missing, rename_desktops, settle_ms, return_to, position) "
            "VALUES(?,?,?,?,?,?,?,?)",
            values,
        )
        return int(cur.lastrowid or 0)

    def delete_workspace(self, workspace_id: int) -> None:
        """Remove a workspace."""
        self.conn.execute("DELETE FROM workspaces WHERE id=?", (workspace_id,))

    # ------------------------------------------------------------------ export
    def export_dict(self) -> dict[str, Any]:
        """Everything as plain JSON-ready data."""
        def rows(sql: str) -> list[dict[str, Any]]:
            return [dict(r) for r in self.conn.execute(sql).fetchall()]

        macros = [dict(m.__dict__) for m in self.macros()]
        workspaces = [
            {**{k: v for k, v in w.__dict__.items() if k != "desktops"}, "desktops": [d.__dict__ for d in w.desktops]}
            for w in self.workspaces()
        ]
        return {
            "switches": rows("SELECT at, from_index, to_index, to_name, source FROM switches ORDER BY at, id"),
            "time_on_desktops": rows(
                "SELECT desktop_index, desktop_name, started_at, ended_at, seconds FROM spans ORDER BY started_at, id"
            ),
            "actions": rows("SELECT at, kind, key, name, steps FROM actions ORDER BY at, id"),
            "macros": macros,
            "workspaces": workspaces,
        }
