"""Pure logic behind the quick panel: usage maths, the focus timer and where the panel opens.

Nothing here touches Windows or Qt widgets, so it is all unit-tested directly:

* :func:`cpu_percent` turns two ``GetSystemTimes`` samples into a usage percentage;
* :func:`gpu_percent` reduces the per-process ``GPU Engine`` counters to one number the way Task
  Manager does (sum per engine, busiest engine wins);
* :class:`FocusTimer` is the countdown behind the Focus tab (clock-driven, no Qt timer);
* :func:`place_panel` puts the panel beside the dock (right, else left, else below or above),
  or against the right edge of the screen when the dock isn't showing.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

__all__ = [
    "CpuTimes",
    "cpu_percent",
    "gpu_percent",
    "memory_text",
    "percent",
    "FocusTimer",
    "FOCUS_PRESETS",
    "FOCUS_MIN",
    "FOCUS_MAX",
    "format_countdown",
    "Rect",
    "place_panel",
    "PANEL_TABS",
    "POWER_MODES",
    "BALANCED_SCHEME",
]

#: The quick panel's tabs, in rail order: (id, label, icon).
PANEL_TABS: tuple[tuple[str, str, str], ...] = (
    ("controls", "Controls", "sliders"),
    ("performance", "Performance", "gauge"),
    ("focus", "Focus", "clock"),
    ("desktops", "Desktops", "desktops"),
)

#: Windows 11 power modes (power-scheme *overlays*) in slider order: (GUID, label).
POWER_MODES: tuple[tuple[str, str], ...] = (
    ("961cc777-2547-4f9d-8174-7d86181b8a7a", "Efficiency"),
    ("00000000-0000-0000-0000-000000000000", "Balanced"),
    ("ded574b5-45a0-4f42-8737-46345c09c238", "Performance"),
)

#: The built-in Balanced power plan: Windows offers power modes only while it is active.
BALANCED_SCHEME = "381b4222-f694-41f0-9685-ff5bb260df2e"

FOCUS_PRESETS: tuple[int, ...] = (15, 25, 45, 60, 90)
FOCUS_MIN = 1
FOCUS_MAX = 240


# =========================================================================== usage maths


def percent(value: float) -> int:
    """Round and clamp to 0–100."""
    return int(max(0.0, min(100.0, round(value))))


@dataclass(frozen=True)
class CpuTimes:
    """One ``GetSystemTimes`` sample (100 ns units). Kernel time *includes* idle time."""

    idle: int
    kernel: int
    user: int


def cpu_percent(prev: CpuTimes | None, cur: CpuTimes | None) -> int | None:
    """Share of CPU time spent busy between two samples (None without two good samples)."""
    if prev is None or cur is None:
        return None
    idle = cur.idle - prev.idle
    total = (cur.kernel - prev.kernel) + (cur.user - prev.user)
    if total <= 0 or idle < 0:
        return None
    return percent(100.0 * (total - idle) / total)


_ENGINE = re.compile(r"(luid_0x[0-9a-f]+_0x[0-9a-f]+_phys_\d+_eng_\d+)", re.IGNORECASE)


def gpu_percent(samples: Iterable[tuple[str, float]]) -> int | None:
    """Task Manager's GPU figure from ``\\GPU Engine(*)\\Utilization Percentage`` instances.

    Instance names look like ``pid_1234_luid_0x0_0xD1F2_phys_0_eng_3_engtype_3D``: utilisation
    is summed per engine (``luid…_eng_N``) across processes and the busiest engine is reported.
    None when there were no readable instances."""
    engines: dict[str, float] = {}
    for name, value in samples:
        m = _ENGINE.search(name or "")
        if m is None or value != value:  # NaN
            continue
        key = m.group(1).lower()
        engines[key] = engines.get(key, 0.0) + max(0.0, float(value))
    if not engines:
        return None
    return percent(max(engines.values()))


def memory_text(used: int, total: int) -> str:
    """``"9.8 of 16 GB"`` (GB = 1024³ bytes, as Task Manager counts)."""
    gb = 1024**3

    def fmt(v: float) -> str:
        return f"{v:.0f}" if v >= 100 or abs(v - round(v)) < 0.05 else f"{v:.1f}"

    return f"{fmt(used / gb)} of {fmt(total / gb)} GB"


# =========================================================================== focus timer


def format_countdown(seconds: float) -> str:
    """``"24:59"``, ``"1:05:00"``; never negative."""
    s = max(0, int(seconds + 0.999))  # 0.2 s left still reads "0:01"
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


class FocusTimer:
    """A countdown driven by the caller's clock: ``start(minutes, now)``, ``remaining(now)``,
    ``add(minutes, now)``, ``stop()``. :meth:`expired` is True once, at the end."""

    def __init__(self) -> None:
        self._ends: datetime | None = None
        self._minutes = 0
        self._fired = False

    @property
    def running(self) -> bool:
        """True while counting down (until :meth:`stop` or the end is collected)."""
        return self._ends is not None

    @property
    def minutes(self) -> int:
        """Length of the current run, including added time."""
        return self._minutes

    @property
    def ends_at(self) -> datetime | None:
        """When the run ends (None when idle)."""
        return self._ends

    def start(self, minutes: int, now: datetime) -> None:
        """Start (or restart) a run of *minutes* (clamped to 1–240)."""
        minutes = max(FOCUS_MIN, min(FOCUS_MAX, int(minutes)))
        self._minutes = minutes
        self._ends = now + timedelta(minutes=minutes)
        self._fired = False

    def add(self, minutes: int, now: datetime) -> None:
        """Extend a running timer (no-op when idle); the total stays within 240 minutes."""
        if self._ends is None:
            return
        left = max(0.0, (self._ends - now).total_seconds())
        allowed = FOCUS_MAX * 60 - left
        extra = max(0.0, min(minutes * 60.0, allowed))
        self._ends += timedelta(seconds=extra)
        self._minutes += round(extra / 60)

    def stop(self) -> None:
        """Cancel the run."""
        self._ends = None
        self._minutes = 0
        self._fired = False

    def remaining(self, now: datetime) -> float:
        """Seconds left (0 when idle or over)."""
        if self._ends is None:
            return 0.0
        return max(0.0, (self._ends - now).total_seconds())

    def progress(self, now: datetime) -> float:
        """Fraction done, 0–1."""
        if self._ends is None or self._minutes <= 0:
            return 0.0
        total = self._minutes * 60.0
        return max(0.0, min(1.0, 1.0 - self.remaining(now) / total))

    def expired(self, now: datetime) -> bool:
        """True exactly once when the run reaches its end; the timer is then idle."""
        if self._ends is None or self._fired or now < self._ends:
            return False
        self._fired = True
        self._ends = None
        return True


# =========================================================================== placement


@dataclass(frozen=True)
class Rect:
    """Plain rectangle (x, y = top-left), so placement is testable without Qt."""

    x: int
    y: int
    w: int
    h: int

    @property
    def right(self) -> int:
        """One past the last column."""
        return self.x + self.w

    @property
    def bottom(self) -> int:
        """One past the last row."""
        return self.y + self.h


def _clamp(v: int, lo: int, hi: int) -> int:
    return max(lo, min(v, max(lo, hi)))


def place_panel(dock: Rect | None, size: tuple[int, int], area: Rect, *, gap: int = 8, margin: int = 8) -> tuple[Rect, str]:
    """Where the panel's card goes and the side it slides out towards.

    Beside a showing *dock*: to its right (top edges aligned), else to its left, else below it
    (right edges aligned), else above it. Without a dock: against the right edge of *area*, a
    *margin* from the top, sliding in from the edge like a console's quick menu. The result
    always lies inside *area* when it fits. Sides: ``"right"``, ``"left"``, ``"down"``, ``"up"``.
    """
    w, h = size
    lo_x, hi_x = area.x + margin, area.right - margin - w
    lo_y, hi_y = area.y + margin, area.bottom - margin - h
    if dock is None:
        return Rect(_clamp(area.right - margin - w, lo_x, hi_x), _clamp(area.y + margin, lo_y, hi_y), w, h), "left"
    y_side = _clamp(dock.y, lo_y, hi_y)
    if dock.right + gap + w <= area.right - margin:
        return Rect(dock.right + gap, y_side, w, h), "right"
    if dock.x - gap - w >= area.x + margin:
        return Rect(dock.x - gap - w, y_side, w, h), "left"
    x = _clamp(dock.right - w, lo_x, hi_x)
    if dock.bottom + gap + h <= area.bottom - margin:
        return Rect(x, dock.bottom + gap, w, h), "down"
    return Rect(x, _clamp(dock.y - gap - h, lo_y, hi_y), w, h), "up"
