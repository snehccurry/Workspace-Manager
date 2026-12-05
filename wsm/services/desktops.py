"""DesktopService: the app's single view of the virtual desktops.

It polls the backend (the current desktop every 300 ms, names and count every 2 s — cheap COM
calls inside the DLL) so it also notices switches made with Windows' own Ctrl+Win+Arrow or Task
View, and it is the only code that changes desktops. Every switch is announced once through
:attr:`current_changed` with its *source* (``dock``, ``hotkey``, ``mouse``, ``tray``, ``cli``,
``macro``, ``workspace``, ``app`` or ``external``); the usage tracker records it from there.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QTimer, Signal

from wsm.core import targets
from wsm.core.models import DesktopInfo
from wsm.platform.desktops import DesktopBackend

__all__ = ["DesktopService", "DesktopError", "CURRENT_POLL_MS", "NAMES_POLL_MS"]

log = logging.getLogger(__name__)

CURRENT_POLL_MS = 300
NAMES_POLL_MS = 2000


class DesktopError(RuntimeError):
    """A desktop operation failed; ``str(err)`` is user-facing."""


class DesktopService(QObject):
    """Desktops, the current one, and every operation on them."""

    #: The list of desktops (count or names) changed.
    desktops_changed = Signal()
    #: (old index, new index, source)
    current_changed = Signal(int, int, str)
    #: A window was pinned (True) or unpinned on all desktops.
    pin_changed = Signal(bool)

    def __init__(self, backend: DesktopBackend | None, parent: QObject | None = None, *, wrap: bool = True) -> None:
        super().__init__(parent)
        self._backend = backend
        self._desktops: list[DesktopInfo] = []
        self._current = -1
        self._previous: int | None = None
        self.wrap = wrap
        self._timer = QTimer(self)
        self._timer.setInterval(CURRENT_POLL_MS)
        self._timer.timeout.connect(self._poll_current)
        self._names_timer = QTimer(self)
        self._names_timer.setInterval(NAMES_POLL_MS)
        self._names_timer.timeout.connect(self.refresh)
        self.refresh()
        self._current = self._read_current()

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        """Begin polling (the app calls this once everything is connected)."""
        self._timer.start()
        self._names_timer.start()

    def stop(self) -> None:
        """Stop polling."""
        self._timer.stop()
        self._names_timer.stop()

    @property
    def backend(self) -> DesktopBackend | None:
        """The backend (None when virtual desktops are unavailable)."""
        return self._backend

    @property
    def available(self) -> bool:
        """True when desktops can be read and switched."""
        return self._backend is not None and bool(self._desktops)

    # ------------------------------------------------------------------ state
    def desktops(self) -> list[DesktopInfo]:
        """Every desktop (cached; refreshed every 2 s and after each change)."""
        return list(self._desktops)

    def count(self) -> int:
        """Number of desktops."""
        return len(self._desktops)

    def current(self) -> int:
        """0-based current desktop (-1 when unknown)."""
        return self._current

    def previous(self) -> int | None:
        """The desktop you were on before the current one."""
        return self._previous

    def names(self) -> list[str]:
        """Raw names ("" for unnamed desktops)."""
        return [d.name for d in self._desktops]

    def label(self, index: int) -> str:
        """Display name of desktop *index*."""
        if 0 <= index < len(self._desktops):
            return self._desktops[index].label
        return f"Desktop {index + 1}"

    def resolve(self, target: str | int) -> int:
        """0-based index for a target (number, name, next/prev/last); raises TargetError."""
        return targets.resolve(target, self.names(), max(0, self._current), previous=self._previous, wrap=self.wrap)

    # ------------------------------------------------------------------ polling
    def _read_current(self) -> int:
        if self._backend is None:
            return -1
        try:
            return int(self._backend.current())
        except Exception:  # noqa: BLE001 - never let the backend break the app
            log.exception("Reading the current desktop failed")
            return -1

    def refresh(self) -> None:
        """Re-read the desktops (names, count) and emit desktops_changed when they changed."""
        if self._backend is None:
            return
        try:
            fresh = self._backend.desktops()
        except Exception:  # noqa: BLE001
            log.exception("Reading the desktops failed")
            return
        if fresh != self._desktops:
            self._desktops = fresh
            if self._previous is not None and self._previous >= len(fresh):
                self._previous = None
            self.desktops_changed.emit()

    def _poll_current(self) -> None:
        now = self._read_current()
        if now < 0 or now == self._current:
            return
        if now >= len(self._desktops):
            self.refresh()
        self._set_current(now, "external")

    def _set_current(self, new: int, source: str) -> None:
        old = self._current
        if new == old:
            return
        if old >= 0:
            self._previous = old
        self._current = new
        self.current_changed.emit(old, new, source)

    # ------------------------------------------------------------------ operations
    def _require(self) -> DesktopBackend:
        if self._backend is None:
            raise DesktopError("Virtual desktops aren't available on this computer")
        return self._backend

    def switch(self, index: int, source: str = "app") -> bool:
        """Go to desktop *index* (0-based). Returns False when it didn't happen."""
        backend = self._require()
        if not 0 <= index < len(self._desktops):
            raise DesktopError(f"There is no desktop {index + 1}")
        if index == self._current:
            return True
        if not backend.switch(index):
            raise DesktopError(f"Windows didn't switch to {self.label(index)}")
        self._set_current(index, source)
        return True

    def switch_to(self, target: str | int, source: str = "app") -> int:
        """Switch by target text; returns the index (raises TargetError / DesktopError)."""
        index = self.resolve(target)
        self.switch(index, source)
        return index

    def step(self, delta: int, source: str = "app") -> int:
        """Go *delta* desktops left/right (wrapping per the setting)."""
        index = targets.step_index(max(0, self._current), len(self._desktops), delta, self.wrap)
        self.switch(index, source)
        return index

    def back(self, source: str = "app") -> int:
        """Return to the previous desktop."""
        return self.switch_to("last", source)

    def create(self, name: str = "") -> int:
        """Add a desktop at the end (named *name*); returns its index."""
        backend = self._require()
        index = backend.create()
        if index is None:
            raise DesktopError("Windows didn't create a desktop")
        if name.strip():
            backend.rename(index, name.strip())
        self.refresh()
        return index

    def rename(self, index: int, name: str) -> None:
        """Rename desktop *index* ("" restores Windows' default name)."""
        backend = self._require()
        if not backend.rename(index, name.strip()):
            raise DesktopError(f"Windows didn't rename {self.label(index)}")
        self.refresh()

    def remove(self, index: int) -> None:
        """Remove desktop *index*; its windows move to the desktop on its left (or right)."""
        backend = self._require()
        if len(self._desktops) <= 1:
            raise DesktopError("You need at least one desktop")
        fallback = index - 1 if index > 0 else 1
        was_current = index == self._current
        if not backend.remove(index, fallback):
            raise DesktopError(f"Windows didn't remove {self.label(index)}")
        self._previous = None
        self.refresh()
        now = self._read_current()
        if now >= 0 and (was_current or now != self._current):
            self._current = now
            self.current_changed.emit(-1, now, "app")

    def move_window(self, hwnd: int, target: str | int, *, follow: bool = False, source: str = "app") -> int:
        """Move window *hwnd* to a target desktop (and go with it when *follow*)."""
        backend = self._require()
        index = self.resolve(target)
        if not backend.move_window(hwnd, index):
            raise DesktopError("Windows didn't move that window (some system windows can't be moved)")
        if follow:
            self.switch(index, source)
        return index

    def toggle_pin(self, hwnd: int) -> bool:
        """Pin *hwnd* on every desktop, or unpin it; returns the new state."""
        backend = self._require()
        pinned = not backend.is_window_pinned(hwnd)
        if not backend.set_window_pinned(hwnd, pinned):
            raise DesktopError("Windows didn't pin that window")
        self.pin_changed.emit(pinned)
        return pinned

    def toggle_app_pin(self, hwnd: int) -> bool:
        """Pin every window of the app owning *hwnd* on every desktop, or unpin; returns the new state."""
        backend = self._require()
        pinned = not backend.is_app_pinned(hwnd)
        self.set_app_pinned(hwnd, pinned)
        return pinned

    def set_app_pinned(self, hwnd: int, pinned: bool) -> None:
        """Pin (or unpin) every window of the app owning *hwnd*."""
        backend = self._require()
        if not backend.set_app_pinned(hwnd, pinned):
            raise DesktopError("Windows didn't pin that app")
        self.pin_changed.emit(pinned)
