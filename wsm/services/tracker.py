"""UsageTracker: the local, private usage history behind Insights.

What it records (in ``wsm.db`` on this computer, nowhere else):

* every desktop **switch**: when, from which desktop to which, and how (dock, shortcut, …);
* **time on each desktop** while you're actually using the computer: a "span" is closed when you
  switch, when the computer has had no keyboard or mouse input for *idle minutes* (the idle
  stretch is not counted), on sleep (a gap of more than 90 s between ticks) and on quit;
* each used **shortcut**, **macro** run and **workspace** launch, by name.

It never records window titles, window contents or keystrokes. Turning *Track usage* off stops
all of it. Time is accumulated on a 5 s tick from the injected clock; the open span is written
every 30 s so a crash loses at most that much.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta

from PySide6.QtCore import QObject, QTimer, Signal

from wsm.core.clock import Clock
from wsm.data.repository import Repository
from wsm.services.desktops import DesktopService

__all__ = ["UsageTracker", "TICK_MS", "HEARTBEAT_S", "SLEEP_GAP_S"]

log = logging.getLogger(__name__)

TICK_MS = 5_000
HEARTBEAT_S = 30.0
SLEEP_GAP_S = 90.0


class UsageTracker(QObject):
    """Records switches, time per desktop and actions while tracking is on."""

    #: Something was written (Insights refreshes when visible).
    recorded = Signal()

    def __init__(
        self,
        repo: Repository,
        desktops: DesktopService,
        clock: Clock,
        *,
        idle_probe: Callable[[], float | None] | None = None,
        enabled: bool = True,
        idle_minutes: int = 5,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._repo = repo
        self._desktops = desktops
        self._clock = clock
        self._idle_probe = idle_probe or (lambda: None)
        self._enabled = bool(enabled)
        self.idle_minutes = idle_minutes
        # the open span
        self._span_id: int | None = None
        self._span_desktop = -1
        self._span_name = ""
        self._span_start: datetime | None = None
        self._span_end: datetime | None = None
        self._span_seconds = 0.0
        self._last_tick: float | None = None
        self._last_write = 0.0
        self._idle = False
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.tick)
        desktops.current_changed.connect(self._on_switch)

    # ------------------------------------------------------------------ control
    @property
    def enabled(self) -> bool:
        """True while history is being recorded."""
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        """Turn recording on or off (closing the open span)."""
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        if not enabled:
            self.close_span()
        else:
            self._last_tick = self._clock.time()

    def start(self) -> None:
        """Start ticking (and open a span on the current desktop)."""
        self._last_tick = self._clock.time()
        self._timer.start()

    def stop(self) -> None:
        """Stop ticking and close the open span (on quit)."""
        self._timer.stop()
        self.tick()
        self.close_span()

    # ------------------------------------------------------------------ switches & actions
    def _on_switch(self, old: int, new: int, source: str) -> None:
        if not self._enabled:
            return
        self.tick(old)  # the time since the last tick belongs to the desktop we left
        self.close_span()
        try:
            self._repo.add_switch(old if old >= 0 else None, new, self._desktops.names()[new] if 0 <= new < self._desktops.count() else "", source)
        except Exception:  # noqa: BLE001 - history must never break switching
            log.exception("Could not record a switch")
        self._last_tick = self._clock.time()
        self.recorded.emit()

    def record_action(self, kind: str, key: str, name: str, steps: int = 0) -> None:
        """Record a used shortcut (``hotkey``), macro run (``macro``) or workspace launch (``workspace``)."""
        if not self._enabled:
            return
        try:
            self._repo.add_action(kind, key, name, steps)
        except Exception:  # noqa: BLE001
            log.exception("Could not record an action")
        self.recorded.emit()

    # ------------------------------------------------------------------ time
    def tick(self, index: int | None = None) -> None:
        """Add the time since the last tick to the open span (when active, awake and tracking).

        *index* is the desktop the time belongs to (default: the current one)."""
        now = self._clock.time()
        last = self._last_tick
        self._last_tick = now
        if not self._enabled or last is None:
            return
        gap = now - last
        if gap <= 0:
            return
        if gap > SLEEP_GAP_S:
            # Asleep or suspended: nothing since the last tick counts.
            self.close_span()
            return
        idle = self._idle_probe()
        limit = self.idle_minutes * 60.0
        if idle is not None and idle >= limit:
            if not self._idle:
                # Became idle: the part of the idle stretch already counted is taken back.
                self._idle = True
                self._take_back(min(self._span_seconds, max(0.0, idle - gap)))
                self.close_span()
            return
        self._idle = False
        if index is None:
            index = self._desktops.current()
        if index < 0:
            return
        if self._span_start is not None and index != self._span_desktop:
            self.close_span()
        if self._span_start is None:
            self._open(index, gap)
        self._span_seconds += gap
        self._span_end = self._clock.now()
        if now - self._last_write >= HEARTBEAT_S:
            self._write()

    def _take_back(self, seconds: float) -> None:
        if self._span_start is not None and seconds > 0:
            self._span_seconds = max(0.0, self._span_seconds - seconds)
            self._span_end = (self._span_end or self._clock.now()) - timedelta(seconds=seconds)

    def _open(self, index: int, gap: float) -> None:
        self._span_desktop = index
        names = self._desktops.names()
        self._span_name = names[index] if index < len(names) else ""
        self._span_start = self._clock.now() - timedelta(seconds=gap)
        self._span_end = self._span_start
        self._span_seconds = 0.0
        self._span_id = None

    def _write(self) -> None:
        if self._span_start is None or self._span_end is None:
            return
        secs = int(round(self._span_seconds))
        try:
            if self._span_id is None:
                if secs < 1:
                    return
                self._span_id = self._repo.add_span(self._span_desktop, self._span_name, self._span_start, self._span_end, secs)
            else:
                self._repo.update_span(self._span_id, self._span_end, secs)
        except Exception:  # noqa: BLE001
            log.exception("Could not save time on desktop")
            return
        self._last_write = self._clock.time()
        self.recorded.emit()

    def close_span(self) -> None:
        """Write and forget the open span."""
        if self._span_start is not None:
            self._write()
            if self._span_id is not None and int(round(self._span_seconds)) < 1:
                self._repo.delete_span(self._span_id)
        self._span_id = None
        self._span_start = None
        self._span_end = None
        self._span_seconds = 0.0
        self._span_desktop = -1

    def open_seconds(self) -> float:
        """Seconds in the open span (tests / the Desktops page's "today")."""
        return self._span_seconds if self._span_start is not None else 0.0
