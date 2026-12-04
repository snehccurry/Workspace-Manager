"""Pure quick-panel logic: usage maths, the focus timer and where the panel opens."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from wsm.core.quick import (
    FOCUS_MAX,
    PANEL_TABS,
    CpuTimes,
    FocusTimer,
    Rect,
    cpu_percent,
    format_countdown,
    gpu_percent,
    memory_text,
    percent,
    place_panel,
)

T0 = datetime(2026, 10, 14, 10, 0, 0)


# --------------------------------------------------------------------------- usage


def test_cpu_percent_from_two_samples() -> None:
    a = CpuTimes(idle=1000, kernel=1500, user=500)
    # 1000 more units: 750 idle → 25 % busy (kernel time includes idle time).
    b = CpuTimes(idle=1750, kernel=2400, user=600)
    assert cpu_percent(a, b) == 25


@pytest.mark.parametrize(
    ("prev", "cur"),
    [
        (None, CpuTimes(1, 2, 3)),
        (CpuTimes(1, 2, 3), None),
        (CpuTimes(5, 10, 10), CpuTimes(5, 10, 10)),  # no time passed
        (CpuTimes(9, 10, 10), CpuTimes(5, 20, 20)),  # idle went backwards
    ],
)
def test_cpu_percent_needs_two_good_samples(prev: CpuTimes | None, cur: CpuTimes | None) -> None:
    assert cpu_percent(prev, cur) is None


def test_cpu_percent_is_clamped() -> None:
    assert cpu_percent(CpuTimes(0, 0, 0), CpuTimes(0, 50, 50)) == 100
    assert percent(-3) == 0 and percent(140.2) == 100 and percent(49.5) == 50


def test_gpu_percent_sums_per_engine_and_takes_the_busiest() -> None:
    samples = [
        ("pid_10_luid_0x00000000_0x0000D1F2_phys_0_eng_0_engtype_3D", 20.0),
        ("pid_22_luid_0x00000000_0x0000D1F2_phys_0_eng_0_engtype_3D", 15.5),
        ("pid_10_luid_0x00000000_0x0000D1F2_phys_0_eng_3_engtype_VideoDecode", 40.0),
        ("pid_10_luid_0x00000000_0x0000AAAA_phys_0_eng_0_engtype_3D", 2.0),
        ("garbage", 99.0),
        ("pid_1_luid_0x00000000_0x0000D1F2_phys_0_eng_5_engtype_Copy", float("nan")),
    ]
    assert gpu_percent(samples) == 40
    samples.append(("pid_30_luid_0x00000000_0x0000D1F2_phys_0_eng_0_engtype_3D", 10.0))
    assert gpu_percent(samples) == 46  # 20 + 15.5 + 10 on engine 0
    assert gpu_percent([("pid_1_luid_0x0_0x1_phys_0_eng_0_engtype_3D", 180.0), ("pid_2_luid_0x0_0x1_phys_0_eng_0_engtype_3D", 30.0)]) == 100


def test_gpu_percent_without_engines_is_unknown() -> None:
    assert gpu_percent([]) is None
    assert gpu_percent([("_Total", 3.0)]) is None


def test_memory_text() -> None:
    gb = 1024**3
    assert memory_text(int(9.8 * gb), 16 * gb) == "9.8 of 16 GB"
    assert memory_text(8 * gb, 32 * gb) == "8 of 32 GB"
    assert memory_text(int(120.4 * gb), 128 * gb) == "120 of 128 GB"


# --------------------------------------------------------------------------- focus timer


@pytest.mark.parametrize(("seconds", "text"), [(0, "00:00"), (-5, "00:00"), (0.2, "00:01"), (59, "00:59"), (25 * 60, "25:00"), (3600, "1:00:00"), (3725, "1:02:05")])
def test_format_countdown(seconds: float, text: str) -> None:
    assert format_countdown(seconds) == text


def test_focus_timer_runs_and_expires_once() -> None:
    t = FocusTimer()
    assert not t.running and t.remaining(T0) == 0 and t.progress(T0) == 0
    t.start(25, T0)
    assert t.running and t.minutes == 25 and t.ends_at == T0 + timedelta(minutes=25)
    assert t.remaining(T0 + timedelta(minutes=10)) == 15 * 60
    assert t.progress(T0 + timedelta(minutes=10)) == pytest.approx(0.4)
    assert not t.expired(T0 + timedelta(minutes=24, seconds=59))
    assert t.expired(T0 + timedelta(minutes=25))
    assert not t.running
    assert not t.expired(T0 + timedelta(minutes=26))  # only once


def test_focus_timer_add_and_stop() -> None:
    t = FocusTimer()
    t.add(5, T0)  # idle: no-op
    assert not t.running
    t.start(25, T0)
    t.add(5, T0 + timedelta(minutes=20))
    assert t.remaining(T0 + timedelta(minutes=20)) == 10 * 60
    assert t.minutes == 30
    t.stop()
    assert not t.running and t.minutes == 0


def test_focus_timer_is_clamped() -> None:
    t = FocusTimer()
    t.start(0, T0)
    assert t.minutes == 1
    t.start(10_000, T0)
    assert t.minutes == FOCUS_MAX
    t.add(60, T0)
    assert t.remaining(T0) == FOCUS_MAX * 60  # never beyond the maximum


# --------------------------------------------------------------------------- placement

SCREEN = Rect(0, 0, 1920, 1040)
SIZE = (376, 470)


def test_panel_opens_to_the_right_of_the_dock() -> None:
    dock = Rect(700, 10, 500, 44)
    rect, side = place_panel(dock, SIZE, SCREEN, gap=8)
    assert side == "right"
    assert (rect.x, rect.y) == (1208, 10)


def test_panel_falls_back_to_the_left_then_below_then_above() -> None:
    rect, side = place_panel(Rect(1500, 10, 400, 44), SIZE, SCREEN, gap=8)
    assert side == "left" and rect.right == 1492 and rect.y == 10
    wide = Rect(100, 10, 1700, 44)
    rect, side = place_panel(wide, SIZE, SCREEN, gap=8)
    assert side == "down" and rect.y == 62 and rect.right == wide.right
    bottom = Rect(100, 990, 1700, 44)
    rect, side = place_panel(bottom, SIZE, SCREEN, gap=8)
    assert side == "up" and rect.bottom == 982


def test_panel_without_a_dock_hugs_the_right_edge() -> None:
    rect, side = place_panel(None, SIZE, SCREEN, margin=8)
    assert side == "left"
    assert rect.right == 1912 and rect.y == 8


def test_panel_stays_on_a_second_screen_and_inside_it() -> None:
    second = Rect(1920, 0, 1280, 720)
    dock = Rect(2000, 680, 300, 44)  # low on a short screen
    rect, side = place_panel(dock, SIZE, second, gap=8, margin=8)
    assert side == "right"
    assert second.x <= rect.x and rect.right <= second.right
    assert rect.bottom <= second.bottom - 8  # pushed up to fit


def test_panel_tabs_have_unique_keys() -> None:
    keys = [k for k, _label, _icon in PANEL_TABS]
    assert keys == ["controls", "performance", "focus", "desktops"]
