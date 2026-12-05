"""Pure aggregations for the Insights page, ``wsm stats`` and the exports.

Everything here works on the plain records from :mod:`wsm.core.models` and calendar dates; no
Qt, no database, no clock (callers pass ``today``).

**Time saved is an estimate, not a measurement.** :func:`time_saved` counts the actions
Workspace Manager did for you (desktop switches made with the dock, a shortcut, the mouse
button, the tray or the command line, plus each step a macro or a workspace ran) and multiplies
them by a per-action assumption the user can change (2 seconds by default). Switches you made
with Windows' own Task View or Ctrl+Win+Arrow are never counted as saved.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from wsm.core.models import ASSISTED_SOURCES, ActionEvent, Span, SwitchEvent

__all__ = [
    "DEFAULT_SECONDS_PER_ACTION",
    "PeriodSummary",
    "date_range",
    "split_by_day",
    "split_by_hour",
    "daily_time",
    "daily_switches",
    "time_per_desktop",
    "switches_by_source",
    "top_actions",
    "assisted_actions",
    "time_saved",
    "active_days",
    "streaks",
    "summarize",
    "relative_delta",
    "hour_matrix",
    "nice_ticks",
    "nice_count_ticks",
    "heatmap_levels",
    "matrix_has_early_hours",
    "saved_assumption_text",
]

#: Seconds an action done for you is assumed to save (user-adjustable in Settings).
DEFAULT_SECONDS_PER_ACTION = 2


def date_range(start: date, end: date) -> list[date]:
    """Every date from *start* to *end*, inclusive."""
    days = (end - start).days
    return [start + timedelta(days=i) for i in range(max(0, days + 1))]


# --------------------------------------------------------------------------- splitting spans


def _pieces(span: Span, boundary_of) -> list[tuple[datetime, datetime, float]]:  # type: ignore[no-untyped-def]
    """Cut *span* at the boundaries produced by ``boundary_of(dt)`` (the next boundary after dt),
    sharing its active seconds out in proportion to wall time (idle time is already excluded
    from ``seconds``, so a span can be shorter than its wall interval)."""
    start, end = span.started_at, span.ended_at
    wall = (end - start).total_seconds()
    if span.seconds <= 0:
        return []
    if wall <= 0:
        return [(start, start, float(span.seconds))]
    out: list[tuple[datetime, datetime, float]] = []
    cur = start
    while cur < end:
        nxt = min(boundary_of(cur), end)
        share = (nxt - cur).total_seconds() / wall * span.seconds
        out.append((cur, nxt, share))
        cur = nxt
    return out


def _next_midnight(dt: datetime) -> datetime:
    return datetime.combine(dt.date() + timedelta(days=1), datetime.min.time())


def _next_hour(dt: datetime) -> datetime:
    return dt.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)


def split_by_day(span: Span) -> dict[date, float]:
    """Active seconds of *span* per calendar date."""
    out: dict[date, float] = {}
    for a, _b, secs in _pieces(span, _next_midnight):
        out[a.date()] = out.get(a.date(), 0.0) + secs
    return out


def split_by_hour(span: Span) -> dict[tuple[date, int], float]:
    """Active seconds of *span* per (date, hour)."""
    out: dict[tuple[date, int], float] = {}
    for a, _b, secs in _pieces(span, _next_hour):
        key = (a.date(), a.hour)
        out[key] = out.get(key, 0.0) + secs
    return out


# --------------------------------------------------------------------------- series


def daily_time(spans: Iterable[Span], start: date, end: date) -> list[float]:
    """Tracked seconds for each date in ``[start, end]``."""
    days = date_range(start, end)
    index = {d: i for i, d in enumerate(days)}
    out = [0.0] * len(days)
    for span in spans:
        for d, secs in split_by_day(span).items():
            i = index.get(d)
            if i is not None:
                out[i] += secs
    return out


def daily_switches(switches: Iterable[SwitchEvent], start: date, end: date) -> list[int]:
    """Number of desktop switches for each date in ``[start, end]``."""
    days = date_range(start, end)
    index = {d: i for i, d in enumerate(days)}
    out = [0] * len(days)
    for ev in switches:
        i = index.get(ev.at.date())
        if i is not None:
            out[i] += 1
    return out


def _in(d: date, start: date, end: date) -> bool:
    return start <= d <= end


def time_per_desktop(spans: Iterable[Span], start: date, end: date) -> list[tuple[str, float]]:
    """``[(desktop label, seconds)]`` within the range, largest first. Desktops are grouped by
    the name they had at the time ("Desktop 3" when unnamed)."""
    totals: dict[str, float] = {}
    for span in spans:
        label = span.desktop_name.strip() or f"Desktop {span.desktop_index + 1}"
        for d, secs in split_by_day(span).items():
            if _in(d, start, end):
                totals[label] = totals.get(label, 0.0) + secs
    return sorted(((k, v) for k, v in totals.items() if v >= 1), key=lambda kv: (-kv[1], kv[0]))


def time_per_desktop_index(spans: Iterable[Span], start: date, end: date) -> list[tuple[int, float]]:
    """``[(0-based desktop index, seconds)]`` within the range, by index."""
    totals: dict[int, float] = {}
    for span in spans:
        for d, secs in split_by_day(span).items():
            if _in(d, start, end):
                totals[span.desktop_index] = totals.get(span.desktop_index, 0.0) + secs
    return sorted(totals.items())


def switches_by_source(switches: Iterable[SwitchEvent], start: date, end: date) -> list[tuple[str, int]]:
    """``[(source, count)]`` within the range, most first."""
    c = Counter(ev.source for ev in switches if _in(ev.at.date(), start, end))
    return sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))


def top_actions(actions: Iterable[ActionEvent], kind: str, start: date, end: date, limit: int = 5) -> list[tuple[str, int]]:
    """Most used ``kind`` actions (``hotkey`` · ``macro`` · ``workspace``) as ``[(name, count)]``."""
    c = Counter(a.name for a in actions if a.kind == kind and _in(a.at.date(), start, end))
    return sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]


# --------------------------------------------------------------------------- estimate


def assisted_actions(switches: Iterable[SwitchEvent], actions: Iterable[ActionEvent], start: date, end: date) -> int:
    """Actions done for you in the range: switches from the dock, shortcuts, mouse, tray, command
    line or main window, plus every step run by a macro or workspace (switches *they* make are
    part of their steps, so they are not counted twice)."""
    n = sum(
        1
        for ev in switches
        if ev.source in ASSISTED_SOURCES and ev.source not in ("macro", "workspace") and _in(ev.at.date(), start, end)
    )
    n += sum(max(0, a.steps) for a in actions if a.kind in ("macro", "workspace") and _in(a.at.date(), start, end))
    return n


def time_saved(
    switches: Iterable[SwitchEvent],
    actions: Iterable[ActionEvent],
    start: date,
    end: date,
    seconds_per_action: float = DEFAULT_SECONDS_PER_ACTION,
) -> float:
    """Estimated seconds saved: :func:`assisted_actions` × *seconds_per_action*."""
    return assisted_actions(switches, actions, start, end) * max(0.0, float(seconds_per_action))


def saved_assumption_text(seconds_per_action: float, *, settings_hint: bool = True) -> str:
    """The sentence shown next to every time-saved number."""
    s = f"{seconds_per_action:g} second" + ("" if seconds_per_action == 1 else "s")
    return (
        f"An estimate: each switch made with Workspace Manager and each step a macro or workspace "
        f"runs counts as {s} saved, compared with doing it by hand. Switches made with Windows' "
        f"own shortcuts don't count." + (" Change the assumption in Settings." if settings_hint else "")
    )


# --------------------------------------------------------------------------- streaks


def active_days(spans: Iterable[Span], switches: Iterable[SwitchEvent]) -> set[date]:
    """Dates with at least a minute of tracked time or one switch made with Workspace Manager."""
    days: set[date] = set()
    per_day: dict[date, float] = {}
    for span in spans:
        for d, secs in split_by_day(span).items():
            per_day[d] = per_day.get(d, 0.0) + secs
    days.update(d for d, secs in per_day.items() if secs >= 60)
    days.update(ev.at.date() for ev in switches if ev.source in ASSISTED_SOURCES)
    return days


def streaks(days: set[date], today: date) -> tuple[int, int]:
    """``(current, best)`` runs of consecutive active days. The current streak may end today or
    yesterday (today isn't over yet)."""
    if not days:
        return 0, 0
    best = run = 0
    prev: date | None = None
    for d in sorted(days):
        run = run + 1 if prev is not None and d - prev == timedelta(days=1) else 1
        best = max(best, run)
        prev = d
    anchor = today if today in days else today - timedelta(days=1)
    current = 0
    while anchor in days:
        current += 1
        anchor -= timedelta(days=1)
    return current, best


# --------------------------------------------------------------------------- summary


@dataclass(frozen=True)
class PeriodSummary:
    """Totals for one period."""

    start: date
    end: date
    switches: int
    assisted_switches: int
    tracked_seconds: float
    saved_seconds: float
    macro_runs: int
    workspace_launches: int
    hotkey_uses: int
    active_days: int


def summarize(
    spans: Sequence[Span],
    switches: Sequence[SwitchEvent],
    actions: Sequence[ActionEvent],
    start: date,
    end: date,
    seconds_per_action: float = DEFAULT_SECONDS_PER_ACTION,
) -> PeriodSummary:
    """Totals for ``[start, end]``."""
    sw = [ev for ev in switches if _in(ev.at.date(), start, end)]
    acts = [a for a in actions if _in(a.at.date(), start, end)]
    tracked = sum(daily_time(spans, start, end))
    days = {d for d in active_days(spans, sw) if _in(d, start, end)}
    return PeriodSummary(
        start=start,
        end=end,
        switches=len(sw),
        assisted_switches=sum(1 for ev in sw if ev.source in ASSISTED_SOURCES),
        tracked_seconds=tracked,
        saved_seconds=time_saved(sw, acts, start, end, seconds_per_action),
        macro_runs=sum(1 for a in acts if a.kind == "macro"),
        workspace_launches=sum(1 for a in acts if a.kind == "workspace"),
        hotkey_uses=sum(1 for a in acts if a.kind == "hotkey"),
        active_days=len(days),
    )


def relative_delta(current: float, previous: float) -> float | None:
    """``(current - previous) / previous``; None when there is nothing to compare with."""
    if previous <= 0:
        return None
    return (current - previous) / previous


# --------------------------------------------------------------------------- heatmap & ticks


def hour_matrix(spans: Iterable[Span], start: date, end: date) -> list[list[float]]:
    """7 × 24 matrix (Mon..Sun × hour) of tracked seconds in the range."""
    m = [[0.0] * 24 for _ in range(7)]
    for span in spans:
        for (d, hour), secs in split_by_hour(span).items():
            if _in(d, start, end):
                m[d.weekday()][hour] += secs
    return m


def matrix_has_early_hours(matrix: Sequence[Sequence[float]], min_seconds: float = 60.0) -> bool:
    """True when at least a minute falls in 00:00–05:59 (the heatmap then shows all 24 hours)."""
    return sum(row[h] for row in matrix for h in range(min(6, len(row)))) >= min_seconds


def heatmap_levels(matrix: Sequence[Sequence[float]]) -> list[list[int]]:
    """Quantize to levels 0..4: 0 = nothing, 1..4 = quarters of the busiest cell (ceil)."""
    peak = max((v for row in matrix for v in row), default=0.0)
    out: list[list[int]] = []
    for row in matrix:
        levels = []
        for v in row:
            if v <= 0 or peak <= 0:
                levels.append(0)
            else:
                levels.append(max(1, min(4, int(-(-4 * v // peak)))))
        out.append(levels)
    return out


_TICK_STEPS_MIN: tuple[int, ...] = (
    15, 20, 30, 60, 90, 120, 180, 240, 300, 360, 480, 600, 720, 900, 1200, 1800, 2400, 3000, 3600,
)


def nice_ticks(max_seconds: float, count: int = 4) -> list[int]:
    """*count* evenly spaced "nice" tick values in seconds, starting at 0, whose top is ≥ the max.

    Steps are friendly durations (15 min, 30 min, 1 h, 2 h, …); at least 15 minutes per step.
    """
    count = max(2, int(count))
    top = max(0.0, float(max_seconds))
    for step_min in _TICK_STEPS_MIN:
        if step_min * 60 * (count - 1) >= top:
            return [i * step_min * 60 for i in range(count)]
    step = _TICK_STEPS_MIN[-1] * 60
    while step * (count - 1) < top:
        step *= 2
    return [i * step for i in range(count)]


_COUNT_STEPS: tuple[int, ...] = (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000)


def nice_count_ticks(max_value: float, count: int = 4) -> list[int]:
    """*count* evenly spaced whole-number ticks starting at 0 whose top is ≥ *max_value*."""
    count = max(2, int(count))
    top = max(0.0, float(max_value))
    for step in _COUNT_STEPS:
        if step * (count - 1) >= top:
            return [i * step for i in range(count)]
    step = _COUNT_STEPS[-1]
    while step * (count - 1) < top:
        step *= 2
    return [i * step for i in range(count)]
