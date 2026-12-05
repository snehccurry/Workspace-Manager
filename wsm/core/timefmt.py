"""Human-facing time formatting (locale-independent English)."""

from __future__ import annotations

from datetime import datetime

__all__ = [
    "fmt_duration",
    "fmt_time",
    "WEEKDAYS_LONG",
    "WEEKDAYS_SHORT",
    "MONTHS_LONG",
    "MONTHS_SHORT",
]

WEEKDAYS_LONG = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
WEEKDAYS_SHORT = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MONTHS_LONG = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
MONTHS_SHORT = tuple(m[:3] for m in MONTHS_LONG)

_EPS = 1e-6


def fmt_duration(secs: float) -> str:
    """Accumulated duration, floored to minutes: ``"2h 15m"``, ``"2h"``, ``"45m"``, ``"0m"``."""
    minutes = max(0, int(float(secs) + _EPS) // 60)
    hours, mins = divmod(minutes, 60)
    if hours and mins:
        return f"{hours}h {mins}m"
    if hours:
        return f"{hours}h"
    return f"{mins}m"


def fmt_time(dt: datetime, use_24h: bool) -> str:
    """Clock time: ``"14:35"`` (24 h) or ``"2:35 PM"`` (12 h)."""
    if use_24h:
        return f"{dt.hour:02d}:{dt.minute:02d}"
    hour = dt.hour % 12 or 12
    suffix = "AM" if dt.hour < 12 else "PM"
    return f"{hour}:{dt.minute:02d} {suffix}"
