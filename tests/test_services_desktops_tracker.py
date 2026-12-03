"""DesktopService on the fake backend, and the usage tracker."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from conftest import FAKE_NOW
from wsm.core.clock import FakeClock
from wsm.core.targets import TargetError
from wsm.data.repository import Repository
from wsm.platform.desktops import FakeBackend, FakeWindow
from wsm.services.desktops import DesktopError, DesktopService
from wsm.services.tracker import UsageTracker

TODAY = FAKE_NOW.date()


@pytest.fixture
def service(qapp: Any, backend: FakeBackend) -> DesktopService:
    return DesktopService(backend)


def _record(service: DesktopService) -> list[tuple[int, int, str]]:
    seen: list[tuple[int, int, str]] = []
    service.current_changed.connect(lambda a, b, c: seen.append((a, b, c)))
    return seen


# --------------------------------------------------------------------------- desktops


def test_reads_state(service: DesktopService) -> None:
    assert service.available
    assert service.count() == 3 and service.current() == 0
    assert service.names() == ["Code", "Browser", "Music"]
    assert service.label(5) == "Desktop 6"


def test_switching_emits_with_source(service: DesktopService, backend: FakeBackend) -> None:
    seen = _record(service)
    assert service.switch_to("music", "cli") == 2
    assert service.step(1, "hotkey") == 0  # wraps
    assert service.back("dock") == 2
    assert seen == [(0, 2, "cli"), (2, 0, "hotkey"), (0, 2, "dock")]
    assert backend.current() == 2
    assert service.switch(2) is True  # already there: no event
    assert len(seen) == 3


def test_no_wrap(service: DesktopService) -> None:
    service.wrap = False
    assert service.step(-1) == 0


def test_errors(service: DesktopService, backend: FakeBackend) -> None:
    with pytest.raises(DesktopError, match="no desktop 9"):
        service.switch(8)
    with pytest.raises(TargetError):
        service.switch_to("nope")
    backend.fail.add("switch")
    with pytest.raises(DesktopError, match="didn't switch"):
        service.switch(1)
    unavailable = DesktopService(None)
    assert not unavailable.available and unavailable.current() == -1
    with pytest.raises(DesktopError, match="aren't available"):
        unavailable.create()


def test_external_switch_is_polled(service: DesktopService, backend: FakeBackend) -> None:
    seen = _record(service)
    backend.current_index = 1
    service._poll_current()
    assert seen == [(0, 1, "external")]
    assert service.previous() == 0


def test_create_rename_remove(service: DesktopService, backend: FakeBackend) -> None:
    changes: list[int] = []
    service.desktops_changed.connect(lambda: changes.append(1))
    assert service.create("Chat") == 3
    assert service.names()[-1] == "Chat"
    service.rename(3, "  Talk ")
    assert service.names()[3] == "Talk"
    service.switch(3)
    seen = _record(service)
    service.remove(3)
    assert service.count() == 3
    assert seen == [(-1, 2, "app")]  # the current desktop went away: Windows moved us left
    assert changes
    single = DesktopService(FakeBackend(names=["Only"]))
    with pytest.raises(DesktopError, match="at least one"):
        single.remove(0)


def test_move_window_and_pin(service: DesktopService, backend: FakeBackend) -> None:
    backend.windows[42] = FakeWindow(42, 0, app="code.exe")
    pins: list[bool] = []
    service.pin_changed.connect(pins.append)
    assert service.move_window(42, "browser") == 1
    assert backend.window_desktop(42) == 1 and service.current() == 0
    assert service.move_window(42, "next", follow=True, source="hotkey") == 1
    assert service.current() == 1
    assert service.toggle_pin(42) is True and service.toggle_pin(42) is False
    service.set_app_pinned(42, True)
    assert backend.is_app_pinned(42)
    assert service.toggle_app_pin(42) is False and not backend.is_app_pinned(42)
    assert pins == [True, False, True, False]
    with pytest.raises(DesktopError, match="didn't move"):
        service.move_window(999, "1")


# --------------------------------------------------------------------------- tracker


@pytest.fixture
def tracker_setup(qapp: Any, repo: Repository, fake_clock: FakeClock, backend: FakeBackend):  # type: ignore[no-untyped-def]
    service = DesktopService(backend)
    idle: list[float | None] = [0.0]
    tracker = UsageTracker(repo, service, fake_clock, idle_probe=lambda: idle[0], idle_minutes=5)
    tracker.start()
    yield tracker, service, idle
    tracker.stop()


def _tick(tracker: UsageTracker, clock: FakeClock, seconds: int, step: int = 5) -> None:
    for _ in range(seconds // step):
        clock.advance(step)
        tracker.tick()


def test_tracker_records_switches_and_time(tracker_setup, repo: Repository, fake_clock: FakeClock) -> None:  # type: ignore[no-untyped-def]
    tracker, service, _idle = tracker_setup
    _tick(tracker, fake_clock, 120)
    service.switch(1, "dock")
    _tick(tracker, fake_clock, 60)
    tracker.stop()
    switches = repo.switches(TODAY, TODAY)
    assert [(s.from_index, s.to_index, s.to_name, s.source) for s in switches] == [(0, 1, "Browser", "dock")]
    spans = repo.spans(TODAY, TODAY)
    assert [(s.desktop_name, s.seconds) for s in spans] == [("Code", 120), ("Browser", 60)]
    assert spans[0].started_at == FAKE_NOW


def test_tracker_skips_idle_time(tracker_setup, repo: Repository, fake_clock: FakeClock) -> None:  # type: ignore[no-untyped-def]
    tracker, _service, idle = tracker_setup
    _tick(tracker, fake_clock, 600)  # 10 active minutes
    idle[0] = 300.0  # the user has just been away for 5 minutes …
    fake_clock.advance(5)
    tracker.tick()
    _tick(tracker, fake_clock, 120)  # … and stays away
    idle[0] = 0.0
    _tick(tracker, fake_clock, 60)
    tracker.stop()
    spans = repo.spans(TODAY, TODAY)
    # The 5 idle minutes already counted are taken back; the minute after returning is a new span.
    assert [s.seconds for s in spans] == [305, 60]


def test_tracker_treats_a_long_gap_as_sleep(tracker_setup, repo: Repository, fake_clock: FakeClock) -> None:  # type: ignore[no-untyped-def]
    tracker, _service, _idle = tracker_setup
    _tick(tracker, fake_clock, 60)
    fake_clock.advance(3600)
    tracker.tick()
    _tick(tracker, fake_clock, 30)
    tracker.stop()
    assert [s.seconds for s in repo.spans(TODAY, TODAY)] == [60, 30]


def test_tracker_off_records_nothing(tracker_setup, repo: Repository, fake_clock: FakeClock) -> None:  # type: ignore[no-untyped-def]
    tracker, service, _idle = tracker_setup
    tracker.set_enabled(False)
    _tick(tracker, fake_clock, 120)
    service.switch(2, "hotkey")
    tracker.record_action("macro", "macro:1", "M", 3)
    assert repo.switch_count() == 0
    assert repo.actions(TODAY, TODAY) == []
    tracker.set_enabled(True)
    tracker.record_action("hotkey", "next", "Next desktop")
    assert len(repo.actions(TODAY, TODAY)) == 1


def test_tracker_heartbeat_writes_open_span(tracker_setup, repo: Repository, fake_clock: FakeClock) -> None:  # type: ignore[no-untyped-def]
    tracker, _service, _idle = tracker_setup
    _tick(tracker, fake_clock, 70)
    spans = repo.spans(TODAY, TODAY)
    assert len(spans) == 1 and spans[0].seconds >= 30  # survives a crash
    fake_clock.advance(5)
    tracker.tick()
    assert spans[0].ended_at <= FAKE_NOW + timedelta(seconds=75)
