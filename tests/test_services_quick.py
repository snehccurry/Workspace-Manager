"""QuickControls (the quick panel's state) and the system-controls layer, on FakeSystem."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from typing import Any

import pytest

from wsm.core.clock import FakeClock
from wsm.core.quick import BALANCED_SCHEME, POWER_MODES
from wsm.platform.system import GUID, FakeSystem, PowerPlan, create_system, parse_brightness
from wsm.services.quick import QuickControls

HIGH = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"


@pytest.fixture
def system() -> FakeSystem:
    return FakeSystem()


@pytest.fixture
def notes() -> list[tuple[str, str]]:
    return []


@pytest.fixture
def quick(settings_store: Any, system: FakeSystem, fake_clock: FakeClock, notes: list[tuple[str, str]]) -> Iterator[QuickControls]:
    q = QuickControls(settings_store, system, fake_clock, notify=lambda text, kind: notes.append((text, kind)))
    yield q
    q.shutdown()


# --------------------------------------------------------------------------- platform layer


def test_guid_round_trip() -> None:
    for text in (BALANCED_SCHEME, POWER_MODES[0][0], "00000000-0000-0000-0000-000000000000"):
        assert GUID.parse(text).text() == text
    assert GUID.parse("{381B4222-F694-41F0-9685-FF5BB260DF2E}").text() == BALANCED_SCHEME


@pytest.mark.parametrize(("raw", "level"), [("70", 70), (" 100\r\n", 100), ("", None), (None, None), ("abc", None), ("150", 100)])
def test_parse_brightness(raw: str | None, level: int | None) -> None:
    assert parse_brightness(raw) == level


def test_create_system_fake_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    assert isinstance(create_system("fake"), FakeSystem)
    import wsm.platform.system as sysmod

    monkeypatch.setattr(sysmod, "_WIN", False)
    off = create_system(None)
    # Off Windows nothing is claimed: every control reports "not available".
    assert off.cpu_times() is None and off.memory() is None and off.volume() is None
    assert off.brightness() is None and off.dark_mode() is None and off.power_plans() == []


def test_fake_cpu_times_give_the_configured_load(system: FakeSystem) -> None:
    from wsm.core.quick import cpu_percent

    a = system.cpu_times()
    system.cpu_busy = 64
    assert cpu_percent(a, system.cpu_times()) == 64


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_real_system_reads_are_sane() -> None:
    """Read-only probes of the real controls (nothing is changed)."""
    from wsm.platform.system import WindowsSystem

    s = WindowsSystem()
    times = s.cpu_times()
    assert times is not None and times.kernel >= times.idle
    mem = s.memory()
    assert mem is not None and 0 < mem[0] < mem[1]
    plans = s.power_plans()
    active = s.active_power_plan()
    if plans and active:
        assert active in {p.guid for p in plans}
    vol = s.volume()
    assert vol is None or 0 <= vol[0] <= 100
    assert s.dark_mode() in (True, False, None)


# --------------------------------------------------------------------------- usage


def test_sampling_reads_everything(quick: QuickControls, system: FakeSystem, qtbot: Any) -> None:
    with qtbot.waitSignal(quick.usage_changed):
        u = quick.sample()
    assert u.cpu == 23  # the constructor took a baseline
    assert u.memory == system.mem and u.gpu == 14 and u.battery == (76, True)
    system.cpu_busy = 50
    quick.sample()
    assert list(quick.cpu_history) == [23, 50]
    quick.start_sampling()
    assert quick.sampling
    quick.stop_sampling()
    assert not quick.sampling


def test_unsupported_usage_stays_unknown(quick: QuickControls, system: FakeSystem) -> None:
    system.gpu_busy = None
    system.batt = None
    u = quick.sample()
    assert u.gpu is None and u.battery is None


def test_gpu_is_read_every_other_sample(quick: QuickControls, system: FakeSystem) -> None:
    calls: list[int] = []
    real = system.gpu
    system.gpu = lambda: calls.append(1) or real()  # type: ignore[method-assign]
    for _ in range(4):
        quick.sample()
    assert len(calls) == 2
    assert quick.usage.gpu == 14  # the last reading is kept in between


def test_a_failing_probe_does_not_raise(quick: QuickControls, system: FakeSystem) -> None:
    def boom() -> None:
        raise OSError("driver went away")

    system.memory = boom  # type: ignore[method-assign]
    assert quick.sample().memory is None


# --------------------------------------------------------------------------- keep awake & focus


def test_keep_awake_follows_the_setting(quick: QuickControls, system: FakeSystem, settings_store: Any) -> None:
    quick.apply_keep_awake()
    assert system.awake is False
    quick.set_keep_awake(True)
    assert settings_store.keep_awake is True and system.awake is True
    quick.set_keep_awake(False)
    assert system.awake is False
    quick.shutdown()
    assert system.awake is False


def test_focus_session_keeps_awake_and_finishes(quick: QuickControls, system: FakeSystem, fake_clock: FakeClock, settings_store: Any, notes: list[tuple[str, str]], qtbot: Any) -> None:
    quick.start_focus(15)
    assert settings_store.focus_minutes == 15
    assert quick.timer.running and system.awake is True
    fake_clock.advance(10 * 60)
    assert quick.focus_remaining() == 5 * 60
    assert quick.focus_progress() == pytest.approx(10 / 15)
    quick.add_focus(5)
    fake_clock.advance(10 * 60)
    with qtbot.waitSignal(quick.focus_finished):
        quick._on_focus_tick()  # noqa: SLF001 - the 1 s tick, driven by hand
    assert not quick.timer.running
    assert system.awake is False
    assert notes and notes[-1][1] == "success"


def test_focus_without_keep_awake(quick: QuickControls, system: FakeSystem, settings_store: Any) -> None:
    settings_store.update(focus_keep_awake=False)
    quick.start_focus()
    assert quick.timer.minutes == settings_store.focus_minutes == 25
    assert system.awake is False
    settings_store.update(focus_keep_awake=True)
    assert system.awake is True
    quick.stop_focus()
    assert system.awake is False


def test_keep_awake_survives_a_finished_focus_session(quick: QuickControls, system: FakeSystem, fake_clock: FakeClock) -> None:
    quick.set_keep_awake(True)
    quick.start_focus(1)
    fake_clock.advance(61)
    quick._on_focus_tick()  # noqa: SLF001
    assert system.awake is True  # the switch is still on


# --------------------------------------------------------------------------- sound, display, power


def test_volume_and_mute(quick: QuickControls, system: FakeSystem) -> None:
    assert quick.audio() == (42, False)
    assert quick.toggle_mute() is True
    assert system.vol == (42, True)
    assert quick.set_volume(60)
    assert system.vol == (60, False)  # raising the volume unmutes, like the Windows flyout
    assert quick.audio() == (60, False)
    assert quick.set_volume(300) and system.vol[0] == 100


def test_no_audio_output(quick: QuickControls, system: FakeSystem) -> None:
    system.vol = None
    assert quick.audio(refresh=True) is None
    assert quick.toggle_mute() is False
    assert not quick.set_volume(10)


def test_brightness_read_and_set(quick: QuickControls, system: FakeSystem, qtbot: Any) -> None:
    assert not quick.brightness_known
    with qtbot.waitSignal(quick.brightness_changed):
        quick.refresh_brightness()
    assert quick.brightness_known and quick.brightness() == 70
    quick.set_brightness(35)
    assert system.bright == 35 and quick.brightness() == 35


def test_brightness_unsupported(quick: QuickControls, system: FakeSystem) -> None:
    system.bright = None
    quick.refresh_brightness()
    assert quick.brightness_known and quick.brightness() is None


def test_brightness_requests_coalesce_while_one_runs(quick: QuickControls, system: FakeSystem) -> None:
    # Simulate a slow PowerShell call: queue the work instead of running it.
    queued: list[tuple[Any, Any]] = []
    quick._run = lambda work, done: queued.append((work, done))  # type: ignore[method-assign]  # noqa: SLF001
    for level in (10, 20, 30, 40):
        quick.set_brightness(level)
    assert len(queued) == 1  # one in flight, the newest (40) waits
    work, done = queued.pop()
    done(work())
    assert system.bright == 10 and len(queued) == 1
    work, done = queued.pop()
    done(work())
    assert system.bright == 40 and not queued


def test_brightness_on_a_worker_thread(settings_store: Any, fake_clock: FakeClock, qtbot: Any) -> None:
    system = FakeSystem(bright=55)
    q = QuickControls(settings_store, system, fake_clock, threaded=True)
    with qtbot.waitSignal(q.brightness_changed, timeout=5000):
        q.refresh_brightness()
    assert q.brightness() == 55
    with qtbot.waitSignal(q.brightness_changed, timeout=5000):
        q.set_brightness(80)
    assert system.bright == 80


def test_power_modes_on_balanced(quick: QuickControls, system: FakeSystem) -> None:
    choice = quick.power_choice()
    assert choice is not None and choice.kind == "mode"
    assert [g for g, _l in choice.options] == [g for g, _l in POWER_MODES]
    assert choice.current == POWER_MODES[1][0]
    assert quick.set_power("mode", POWER_MODES[2][0])
    assert system.mode == POWER_MODES[2][0]


def test_power_plans_when_modes_are_unavailable(quick: QuickControls, system: FakeSystem, notes: list[tuple[str, str]]) -> None:
    system.plan = HIGH  # power modes only exist on Balanced
    choice = quick.power_choice()
    assert choice is not None and choice.kind == "plan"
    assert choice.options[0][0] == BALANCED_SCHEME  # Balanced first, then by name
    assert [n for _g, n in choice.options[1:]] == ["High performance", "Power saver"]
    assert choice.current == HIGH
    assert quick.set_power("plan", BALANCED_SCHEME) and system.plan == BALANCED_SCHEME
    assert not quick.set_power("plan", "00000000-1111-2222-3333-444444444444")
    assert notes[-1][1] == "warning"


def test_no_power_choice_with_a_single_plan(quick: QuickControls, system: FakeSystem) -> None:
    system.mode = None
    system.plans = [PowerPlan(BALANCED_SCHEME, "Balanced")]
    assert quick.power_choice() is None


def test_dark_mode(quick: QuickControls, system: FakeSystem, qtbot: Any) -> None:
    assert quick.dark_mode() is True
    with qtbot.waitSignal(quick.dark_mode_changed):
        assert quick.set_dark_mode(False)
    assert system.dark is False
    system.dark = None
    assert quick.dark_mode() is None
    assert not quick.set_dark_mode(True)
