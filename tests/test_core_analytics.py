"""Local analytics: series, the time-saved estimate, streaks, summaries and chart helpers."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from wsm.core import analytics as an
from wsm.core import timefmt
from wsm.core.clock import FakeClock
from wsm.core.models import ActionEvent, DesktopInfo, Span, SwitchEvent, Workspace, WorkspaceDesktop

D = date(2026, 10, 14)


def span(start: datetime, minutes: float, *, idx: int = 0, name: str = "Code", seconds: int | None = None) -> Span:
    end = start + timedelta(minutes=minutes)
    return Span(0, idx, name, start, end, int(minutes * 60) if seconds is None else seconds)


def sw(at: datetime, source: str = "hotkey", to: int = 1) -> SwitchEvent:
    return SwitchEvent(0, at, 0, to, "", source)


def act(at: datetime, kind: str, name: str = "x", steps: int = 0) -> ActionEvent:
    return ActionEvent(0, at, kind, name, name, steps)


def test_split_by_day_across_midnight_shares_active_time() -> None:
    s = span(datetime(2026, 10, 13, 23, 0), 120, seconds=3600)  # 2 h wall, 1 h active
    parts = an.split_by_day(s)
    assert parts[date(2026, 10, 13)] == pytest.approx(1800)
    assert parts[date(2026, 10, 14)] == pytest.approx(1800)


def test_split_by_hour() -> None:
    parts = an.split_by_hour(span(datetime(2026, 10, 14, 9, 30), 60))
    assert parts == {(D, 9): pytest.approx(1800), (D, 10): pytest.approx(1800)}


def test_zero_length_and_empty_spans() -> None:
    assert an.split_by_day(Span(0, 0, "", datetime(2026, 1, 1), datetime(2026, 1, 1), 30)) == {date(2026, 1, 1): 30}
    assert an.split_by_day(Span(0, 0, "", datetime(2026, 1, 1), datetime(2026, 1, 2), 0)) == {}


def test_daily_series() -> None:
    spans = [span(datetime(2026, 10, 12, 10, 0), 30), span(datetime(2026, 10, 14, 10, 0), 60)]
    assert an.daily_time(spans, date(2026, 10, 12), D) == [1800.0, 0.0, 3600.0]
    switches = [sw(datetime(2026, 10, 12, 9)), sw(datetime(2026, 10, 12, 11)), sw(datetime(2026, 10, 1, 9))]
    assert an.daily_switches(switches, date(2026, 10, 12), D) == [2, 0, 0]
    assert an.date_range(D, D - timedelta(days=1)) == []


def test_time_per_desktop_groups_by_name() -> None:
    spans = [
        span(datetime(2026, 10, 14, 9), 60, idx=0, name="Code"),
        span(datetime(2026, 10, 14, 11), 30, idx=1, name=""),
        span(datetime(2026, 10, 14, 12), 30, idx=0, name="Code"),
        span(datetime(2026, 9, 1, 12), 30, idx=2, name="Old"),
    ]
    assert an.time_per_desktop(spans, D, D) == [("Code", 5400.0), ("Desktop 2", 1800.0)]
    assert an.time_per_desktop_index(spans, D, D) == [(0, 5400.0), (1, 1800.0)]


def test_switches_by_source_and_top_actions() -> None:
    t = datetime(2026, 10, 14, 9)
    switches = [sw(t, "dock"), sw(t, "hotkey"), sw(t, "hotkey"), sw(t, "external")]
    assert an.switches_by_source(switches, D, D) == [("hotkey", 2), ("dock", 1), ("external", 1)]
    acts = [act(t, "macro", "Go live"), act(t, "macro", "Go live"), act(t, "macro", "Stand-up"), act(t, "hotkey", "next")]
    assert an.top_actions(acts, "macro", D, D) == [("Go live", 2), ("Stand-up", 1)]
    assert an.top_actions(acts, "macro", D, D, limit=1) == [("Go live", 2)]


def test_time_saved_counts_assisted_switches_and_steps_once() -> None:
    t = datetime(2026, 10, 14, 9)
    switches = [sw(t, "hotkey"), sw(t, "dock"), sw(t, "external"), sw(t, "macro"), sw(t, "workspace"), sw(t - timedelta(days=3), "dock")]
    acts = [act(t, "macro", steps=4), act(t, "workspace", steps=6), act(t, "hotkey")]
    assert an.assisted_actions(switches, acts, D, D) == 2 + 4 + 6
    assert an.time_saved(switches, acts, D, D, 3) == 36
    assert an.time_saved(switches, acts, D, D, -1) == 0


def test_saved_assumption_text_states_the_assumption() -> None:
    text = an.saved_assumption_text(2)
    assert "2 seconds saved" in text
    assert "Windows' own shortcuts don't count" in text
    assert text.endswith("Settings.")
    assert "1 second saved" in an.saved_assumption_text(1, settings_hint=False)
    assert "Settings" not in an.saved_assumption_text(1, settings_hint=False)


def test_active_days_needs_a_minute_or_an_assisted_switch() -> None:
    spans = [span(datetime(2026, 10, 10, 9), 0.5), span(datetime(2026, 10, 11, 9), 2)]
    switches = [sw(datetime(2026, 10, 12, 9), "external"), sw(datetime(2026, 10, 13, 9), "dock")]
    assert an.active_days(spans, switches) == {date(2026, 10, 11), date(2026, 10, 13)}


def test_streaks() -> None:
    days = {D - timedelta(days=i) for i in (1, 2, 3)} | {D - timedelta(days=i) for i in range(10, 15)}
    assert an.streaks(days, D) == (3, 5)  # today isn't over yet: yesterday's run still counts
    assert an.streaks(days | {D}, D) == (4, 5)
    assert an.streaks({D - timedelta(days=2)}, D) == (0, 1)
    assert an.streaks(set(), D) == (0, 0)


def test_summarize_and_delta() -> None:
    t = datetime(2026, 10, 14, 9)
    s = an.summarize(
        [span(t, 90)],
        [sw(t, "hotkey"), sw(t, "external")],
        [act(t, "macro", steps=3), act(t, "workspace", steps=2), act(t, "hotkey"), act(t - timedelta(days=5), "macro", steps=9)],
        D,
        D,
        seconds_per_action=2,
    )
    assert (s.switches, s.assisted_switches, s.tracked_seconds) == (2, 1, 5400)
    assert s.saved_seconds == (1 + 3 + 2) * 2
    assert (s.macro_runs, s.workspace_launches, s.hotkey_uses, s.active_days) == (1, 1, 1, 1)
    assert an.relative_delta(150, 100) == pytest.approx(0.5)
    assert an.relative_delta(5, 0) is None


def test_hour_matrix_and_levels() -> None:
    m = an.hour_matrix([span(datetime(2026, 10, 14, 9), 60), span(datetime(2026, 10, 15, 3), 15)], D, date(2026, 10, 15))
    assert m[D.weekday()][9] == pytest.approx(3600)
    assert an.matrix_has_early_hours(m)
    levels = an.heatmap_levels(m)
    assert levels[D.weekday()][9] == 4
    assert levels[date(2026, 10, 15).weekday()][3] == 1
    assert levels[0][0] == 0
    assert an.heatmap_levels([[0.0] * 24 for _ in range(7)])[3][3] == 0


def test_nice_ticks() -> None:
    assert an.nice_ticks(0) == [0, 900, 1800, 2700]
    assert an.nice_ticks(3 * 3600) == [0, 3600, 7200, 10800]
    ticks = an.nice_ticks(200 * 3600)
    assert ticks[-1] >= 200 * 3600 and ticks[0] == 0 and len(ticks) == 4
    assert an.nice_count_ticks(7) == [0, 5, 10, 15]
    assert an.nice_count_ticks(0) == [0, 1, 2, 3]
    big = an.nice_count_ticks(1_000_000)
    assert big[-1] >= 1_000_000


# --------------------------------------------------------------------------- small pure helpers


def test_fmt_duration_and_time() -> None:
    assert timefmt.fmt_duration(0) == "0m"
    assert timefmt.fmt_duration(59.9) == "0m"
    assert timefmt.fmt_duration(45 * 60) == "45m"
    assert timefmt.fmt_duration(2 * 3600) == "2h"
    assert timefmt.fmt_duration(2 * 3600 + 15 * 60 + 30) == "2h 15m"
    assert timefmt.fmt_time(datetime(2026, 1, 1, 14, 5), True) == "14:05"
    assert timefmt.fmt_time(datetime(2026, 1, 1, 14, 5), False) == "2:05 PM"
    assert timefmt.fmt_time(datetime(2026, 1, 1, 0, 30), False) == "12:30 AM"
    assert len(timefmt.WEEKDAYS_SHORT) == 7 and timefmt.MONTHS_SHORT[0] == "Jan"


def test_models() -> None:
    assert DesktopInfo(0, "").label == "Desktop 1"
    assert DesktopInfo(2, " Music ").label == "Music"
    assert DesktopInfo(2, "x").number == 3
    ws = Workspace(1, "W", desktops=[WorkspaceDesktop("a", [{}, {}]), WorkspaceDesktop("b", [{}])])
    assert ws.item_count() == 3


def test_fake_clock() -> None:
    clock = FakeClock(datetime(2026, 10, 14, 10, 0))
    t0 = clock.time()
    clock.advance(90)
    assert clock.now() == datetime(2026, 10, 14, 10, 1, 30)
    assert clock.time() == pytest.approx(t0 + 90)
    clock.set(datetime(2026, 10, 15, 8, 0))
    assert clock.now().tzinfo is None
    assert clock.now() == datetime(2026, 10, 15, 8, 0)
