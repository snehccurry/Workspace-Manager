"""QuickControls: the live state behind the quick panel.

* **Usage** — CPU, memory, GPU and battery, sampled once a second only while the panel is open
  (:meth:`start_sampling` / :meth:`stop_sampling`), with a short CPU history for the sparkline.
* **Keep awake** — the PC and display stay on while the ``keep_awake`` setting is on, or while a
  focus session runs with ``focus_keep_awake``. Re-applied at startup, released at shutdown.
* **Focus timer** — a countdown (:class:`~wsm.core.quick.FocusTimer`) that tells you when it's
  over through the usual toast / on-screen message.
* **Volume, brightness, power plan / mode, Windows dark mode** — thin, cached wrappers over
  :mod:`wsm.platform.system`. Brightness goes through PowerShell, so it is read and written on a
  worker thread (latest value wins) and reported back with :attr:`brightness_changed`.

A control the PC doesn't support reports ``None`` and the panel hides it.
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QTimer, Signal

from wsm.core.quick import BALANCED_SCHEME, POWER_MODES, CpuTimes, FocusTimer, cpu_percent
from wsm.platform.system import FakeSystem, SystemControls

if TYPE_CHECKING:
    from wsm.core.clock import Clock
    from wsm.data.settings import SettingsStore

__all__ = ["QuickControls", "Usage", "PowerChoice", "SAMPLE_MS", "HISTORY"]

log = logging.getLogger(__name__)

SAMPLE_MS = 1000
FOCUS_TICK_MS = 1000
HISTORY = 40
GPU_EVERY = 2  # GPU counters are the expensive read: every other sample


@dataclass(frozen=True)
class Usage:
    """One sample. ``None`` = not available on this PC (or not known yet)."""

    cpu: int | None = None
    memory: tuple[int, int] | None = None  # used, total bytes
    gpu: int | None = None
    battery: tuple[int, bool] | None = None  # percent, plugged in


@dataclass(frozen=True)
class PowerChoice:
    """What the power row offers: ``kind`` is ``"mode"`` (Windows 11 power mode) or ``"plan"``."""

    kind: str
    options: tuple[tuple[str, str], ...]
    current: str | None


class QuickControls(QObject):
    """See the module docstring. *notify(text, kind)* tells the user something."""

    usage_changed = Signal()
    audio_changed = Signal()
    brightness_changed = Signal()
    power_changed = Signal()
    focus_changed = Signal()
    focus_finished = Signal()
    dark_mode_changed = Signal()
    _deliver = Signal(object)  # worker thread → GUI thread

    def __init__(
        self,
        settings: SettingsStore,
        system: SystemControls,
        clock: Clock,
        *,
        notify: Callable[[str, str], None] | None = None,
        threaded: bool | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.system = system
        self.clock = clock
        self._notify = notify or (lambda text, kind: log.info("%s: %s", kind, text))
        self.threaded = not isinstance(system, FakeSystem) if threaded is None else threaded
        self.usage = Usage()
        self.cpu_history: deque[int] = deque(maxlen=HISTORY)
        self._cpu_prev: CpuTimes | None = None
        self._ticks = 0
        self._gpu_last: int | None = None
        self._audio: tuple[int, bool] | None = None
        self._brightness: int | None = None
        self._brightness_known = False
        self._brightness_busy = False
        self._brightness_pending: int | None = None
        self._awake_applied: bool | None = None
        self.timer = FocusTimer()
        self._sampler = QTimer(self)
        self._sampler.setInterval(SAMPLE_MS)
        self._sampler.timeout.connect(self.sample)
        self._focus_tick = QTimer(self)
        self._focus_tick.setInterval(FOCUS_TICK_MS)
        self._focus_tick.timeout.connect(self._on_focus_tick)
        self._deliver.connect(lambda fn: fn())
        settings.changed.connect(self._on_setting)
        # A baseline, so the first sample when the panel opens already has a CPU figure.
        self._cpu_prev = _safe(system.cpu_times)

    # ================================================================== usage
    def start_sampling(self) -> None:
        """Sample now and then every second (while the panel is open)."""
        self.sample()
        if not self._sampler.isActive():
            self._sampler.start()

    def stop_sampling(self) -> None:
        """Stop the once-a-second sampling."""
        self._sampler.stop()

    @property
    def sampling(self) -> bool:
        """True while the sampler runs."""
        return self._sampler.isActive()

    def sample(self) -> Usage:
        """Read everything once; emits ``usage_changed``."""
        s = self.system
        cur = _safe(s.cpu_times)
        cpu = cpu_percent(self._cpu_prev, cur)
        self._cpu_prev = cur
        if cpu is not None:
            self.cpu_history.append(cpu)
        if self._ticks % GPU_EVERY == 0:
            self._gpu_last = _safe(s.gpu)
        self._ticks += 1
        self.usage = Usage(cpu=cpu, memory=_safe(s.memory), gpu=self._gpu_last, battery=_safe(s.battery))
        self.usage_changed.emit()
        return self.usage

    # ================================================================== keep awake
    def keep_awake_effective(self) -> bool:
        """Should the PC stay awake right now?"""
        st = self.settings
        return bool(st.keep_awake or (self.timer.running and st.focus_keep_awake))

    def apply_keep_awake(self) -> bool:
        """Tell Windows (only when the wanted state changed); returns the wanted state."""
        want = self.keep_awake_effective()
        if want != self._awake_applied:
            if self.system.set_keep_awake(want):
                self._awake_applied = want
                log.info("Keep awake %s", "on" if want else "off")
        return want

    def set_keep_awake(self, on: bool) -> None:
        """The *Keep awake* switch (remembered across restarts)."""
        self.settings.update(keep_awake=bool(on))

    def _on_setting(self, key: str) -> None:
        if key in ("keep_awake", "focus_keep_awake"):
            self.apply_keep_awake()

    # ================================================================== focus timer
    def start_focus(self, minutes: int | None = None) -> None:
        """Start a session (default: the last length used, remembered in settings)."""
        if minutes is not None:
            self.settings.update(focus_minutes=max(1, min(240, int(minutes))))
        self.timer.start(self.settings.focus_minutes, self.clock.now())
        self._focus_tick.start()
        self.apply_keep_awake()
        self.focus_changed.emit()

    def add_focus(self, minutes: int = 5) -> None:
        """Add time to a running session."""
        self.timer.add(minutes, self.clock.now())
        self.focus_changed.emit()

    def stop_focus(self) -> None:
        """End the session early."""
        self.timer.stop()
        self._focus_tick.stop()
        self.apply_keep_awake()
        self.focus_changed.emit()

    def focus_remaining(self) -> float:
        """Seconds left in the session (0 when idle)."""
        return self.timer.remaining(self.clock.now())

    def focus_progress(self) -> float:
        """Fraction of the session done."""
        return self.timer.progress(self.clock.now())

    def _on_focus_tick(self) -> None:
        if self.timer.expired(self.clock.now()):
            self._focus_tick.stop()
            self.apply_keep_awake()
            self._notify("Focus session complete. Time for a break.", "success")
            self.focus_finished.emit()
        self.focus_changed.emit()

    # ================================================================== volume
    def audio(self, refresh: bool = False) -> tuple[int, bool] | None:
        """(level 0–100, muted) of the default output, None without one."""
        if refresh or self._audio is None:
            self._audio = _safe(self.system.volume)
        return self._audio

    def set_volume(self, level: int) -> bool:
        """Set the master volume; moving it up from 0 unmutes, like the Windows flyout."""
        level = max(0, min(100, int(level)))
        if not self.system.set_volume(level):
            return False
        cur = self._audio or (level, False)
        muted = cur[1]
        if muted and level > 0:
            muted = not self.system.set_mute(False)
        self._audio = (level, muted)
        self.audio_changed.emit()
        return True

    def toggle_mute(self) -> bool:
        """Mute or unmute; returns the new muted state (unchanged when it failed)."""
        cur = self.audio()
        if cur is None:
            return False
        want = not cur[1]
        if self.system.set_mute(want):
            self._audio = (cur[0], want)
            self.audio_changed.emit()
        return self._audio[1] if self._audio else want

    # ================================================================== brightness
    def brightness(self) -> int | None:
        """Last known brightness (None: unknown or unsupported; see :attr:`brightness_known`)."""
        return self._brightness

    @property
    def brightness_known(self) -> bool:
        """True once brightness has been read (whatever the answer)."""
        return self._brightness_known

    def refresh_brightness(self) -> None:
        """Read the brightness (on a worker thread for the real system); emits ``brightness_changed``."""

        def done(value: int | None) -> None:
            self._brightness = value
            self._brightness_known = True
            self.brightness_changed.emit()

        self._run(lambda: _safe(self.system.brightness), done)

    def set_brightness(self, level: int) -> None:
        """Ask for *level*; while a change is being applied only the newest request is kept."""
        level = max(0, min(100, int(level)))
        self._brightness = level
        if self._brightness_busy:
            self._brightness_pending = level
            return
        self._brightness_busy = True

        def work() -> bool:
            return bool(_safe(lambda: self.system.set_brightness(level)))

        def done(ok: bool) -> None:
            self._brightness_busy = False
            if not ok:
                log.info("Brightness change to %s%% failed", level)
            pending, self._brightness_pending = self._brightness_pending, None
            if pending is not None and pending != level:
                self.set_brightness(pending)
            else:
                self.brightness_changed.emit()

        self._run(work, done)

    # ================================================================== power
    def power_choice(self) -> PowerChoice | None:
        """Windows 11 power modes while the Balanced plan is active and they're available,
        else the PC's power plans (when there are at least two); None for neither."""
        mode = _safe(self.system.power_mode)
        if mode is not None:
            return PowerChoice("mode", POWER_MODES, mode)
        plans = _safe(self.system.power_plans) or []
        if len(plans) < 2:
            return None
        ordered = sorted(plans, key=lambda p: (p.guid != BALANCED_SCHEME, p.name.lower()))
        return PowerChoice("plan", tuple((p.guid, p.name) for p in ordered), _safe(self.system.active_power_plan))

    def set_power(self, kind: str, guid: str) -> bool:
        """Switch the power mode (``kind="mode"``) or plan (``"plan"``)."""
        fn = self.system.set_power_mode if kind == "mode" else self.system.set_power_plan
        ok = bool(_safe(lambda: fn(guid)))
        if not ok:
            self._notify("Windows didn't accept that power setting", "warning")
        self.power_changed.emit()
        return ok

    # ================================================================== dark mode
    def dark_mode(self) -> bool | None:
        """Windows' app colour mode: True = dark, None = unknown."""
        return _safe(self.system.dark_mode)

    def set_dark_mode(self, dark: bool) -> bool:
        """Switch Windows between dark and light mode."""
        ok = bool(_safe(lambda: self.system.set_dark_mode(dark)))
        if ok:
            self.dark_mode_changed.emit()
        return ok

    # ================================================================== lifecycle
    def shutdown(self) -> None:
        """Stop timers and let the PC sleep again."""
        self._sampler.stop()
        self._focus_tick.stop()
        if self._awake_applied:
            self.system.set_keep_awake(False)
            self._awake_applied = False

    def _run(self, work: Callable[[], object], done: Callable[[object], None]) -> None:
        if not self.threaded:
            done(work())
            return

        def body() -> None:
            result = work()
            try:
                self._deliver.emit(lambda: done(result))
            except RuntimeError:  # the app is shutting down
                pass

        threading.Thread(target=body, name="wsm-quick", daemon=True).start()


def _safe(fn: Callable[[], object]) -> object:
    try:
        return fn()
    except Exception:  # noqa: BLE001 - a system probe must never take the panel down
        log.debug("System control call failed", exc_info=True)
        return None
