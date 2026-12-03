"""The virtual-desktop backend: an interface, the real DLL implementation and an in-memory fake.

:class:`VdaBackend` wraps **VirtualDesktopAccessor.dll** by Jari Pennanen (Ciantic,
https://github.com/Ciantic/VirtualDesktopAccessor, MIT). The bundled build exports, and this
module uses:

=============================  ================================================================
``GetDesktopCount``            number of desktops
``GetCurrentDesktopNumber``    0-based current desktop
``GetDesktopName``             UTF-8 name ("" for desktops you never renamed)
``GoToDesktopNumber``          switch
``CreateDesktop``              add a desktop at the end
``RemoveDesktop``              remove a desktop, moving its windows to a fallback desktop
``SetDesktopName``             rename
``MoveWindowToDesktopNumber``  move a window
``GetWindowDesktopNumber``     which desktop a window is on
``PinWindow`` / ``UnPinWindow`` / ``IsPinnedWindow``  show one window on every desktop
``PinApp`` / ``UnPinApp`` / ``IsPinnedApp``           show all of an app's windows on every desktop
=============================  ================================================================

It does **not** export anything for per-desktop wallpapers, so Workspace Manager doesn't offer
that. Every call is guarded: failures return ``False``/``None`` and are logged, never raised.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable

from wsm.core.models import DesktopInfo

__all__ = ["DesktopBackend", "BackendError", "VdaBackend", "FakeBackend", "FakeWindow", "load_backend"]

log = logging.getLogger(__name__)

_NAME_BUF = 512


class BackendError(RuntimeError):
    """The backend can't be used (DLL missing, wrong Windows version)."""


@runtime_checkable
class DesktopBackend(Protocol):
    """What Workspace Manager needs from the OS. Indexes are 0-based."""

    name: str

    def count(self) -> int:
        """Number of desktops (0 when unavailable)."""
        ...

    def current(self) -> int:
        """Index of the current desktop (-1 when unavailable)."""
        ...

    def desktops(self) -> list[DesktopInfo]:
        """Every desktop with its name."""
        ...

    def switch(self, index: int) -> bool:
        """Go to desktop *index*."""
        ...

    def create(self) -> int | None:
        """Add a desktop at the end; returns its index."""
        ...

    def remove(self, index: int, fallback: int) -> bool:
        """Remove desktop *index*; its windows move to *fallback*."""
        ...

    def rename(self, index: int, name: str) -> bool:
        """Rename desktop *index* ("" restores the default "Desktop N")."""
        ...

    def move_window(self, hwnd: int, index: int) -> bool:
        """Move window *hwnd* to desktop *index*."""
        ...

    def window_desktop(self, hwnd: int) -> int | None:
        """Index of the desktop *hwnd* is on (None when unknown / pinned)."""
        ...

    def is_window_pinned(self, hwnd: int) -> bool:
        """True when *hwnd* shows on all desktops."""
        ...

    def set_window_pinned(self, hwnd: int, pinned: bool) -> bool:
        """Pin or unpin *hwnd* on all desktops."""
        ...

    def is_app_pinned(self, hwnd: int) -> bool:
        """True when the app owning *hwnd* shows on all desktops."""
        ...

    def set_app_pinned(self, hwnd: int, pinned: bool) -> bool:
        """Pin or unpin every window of the app owning *hwnd*."""
        ...


# =========================================================================== the real DLL


class VdaBackend:
    """VirtualDesktopAccessor.dll through ctypes (Windows 11)."""

    name = "VirtualDesktopAccessor"

    def __init__(self, dll_path: Path) -> None:
        if sys.platform != "win32":
            raise BackendError("Virtual desktops are only available on Windows")
        if not Path(dll_path).is_file():
            raise BackendError(f"{dll_path.name} is missing")
        try:
            self._dll = ctypes.WinDLL(str(dll_path))
        except OSError as err:
            raise BackendError(f"Could not load {dll_path.name}: {err}") from err
        self._lock = threading.Lock()
        d = self._dll
        i32, hwnd = ctypes.c_int32, ctypes.c_void_p
        for fn, args in (
            ("GetDesktopCount", []),
            ("GetCurrentDesktopNumber", []),
            ("GoToDesktopNumber", [i32]),
            ("CreateDesktop", []),
            ("RemoveDesktop", [i32, i32]),
            ("SetDesktopName", [i32, ctypes.c_char_p]),
            ("GetDesktopName", [i32, ctypes.c_char_p, ctypes.c_size_t]),
            ("MoveWindowToDesktopNumber", [hwnd, i32]),
            ("GetWindowDesktopNumber", [hwnd]),
            ("IsPinnedWindow", [hwnd]),
            ("PinWindow", [hwnd]),
            ("UnPinWindow", [hwnd]),
            ("IsPinnedApp", [hwnd]),
            ("PinApp", [hwnd]),
            ("UnPinApp", [hwnd]),
        ):
            f = getattr(d, fn)
            f.argtypes = args
            f.restype = i32
        if self.count() <= 0:
            raise BackendError("VirtualDesktopAccessor couldn't read your desktops (is this Windows 11?)")

    def _call(self, fn: str, *args: object) -> int:
        try:
            with self._lock:
                return int(getattr(self._dll, fn)(*args))
        except OSError:
            log.exception("%s failed", fn)
            return -1

    def count(self) -> int:
        return max(0, self._call("GetDesktopCount"))

    def current(self) -> int:
        return self._call("GetCurrentDesktopNumber")

    def _name(self, index: int) -> str:
        buf = ctypes.create_string_buffer(_NAME_BUF)
        try:
            with self._lock:
                ok = self._dll.GetDesktopName(index, buf, _NAME_BUF)
        except OSError:
            log.exception("GetDesktopName failed")
            return ""
        if not ok:
            return ""
        return buf.value.decode("utf-8", "replace")

    def desktops(self) -> list[DesktopInfo]:
        return [DesktopInfo(i, self._name(i)) for i in range(self.count())]

    def switch(self, index: int) -> bool:
        if not 0 <= index < self.count():
            return False
        return self._call("GoToDesktopNumber", index) >= 0

    def create(self) -> int | None:
        r = self._call("CreateDesktop")
        return r if r >= 0 else None

    def remove(self, index: int, fallback: int) -> bool:
        n = self.count()
        if n <= 1 or not 0 <= index < n or not 0 <= fallback < n or index == fallback:
            return False
        return self._call("RemoveDesktop", index, fallback) >= 0

    def rename(self, index: int, name: str) -> bool:
        if not 0 <= index < self.count():
            return False
        return self._call("SetDesktopName", index, name.encode("utf-8")) >= 0

    def move_window(self, hwnd: int, index: int) -> bool:
        if not hwnd or not 0 <= index < self.count():
            return False
        return self._call("MoveWindowToDesktopNumber", hwnd, index) >= 0

    def window_desktop(self, hwnd: int) -> int | None:
        r = self._call("GetWindowDesktopNumber", hwnd) if hwnd else -1
        return r if r >= 0 else None

    def is_window_pinned(self, hwnd: int) -> bool:
        return bool(hwnd) and self._call("IsPinnedWindow", hwnd) == 1

    def set_window_pinned(self, hwnd: int, pinned: bool) -> bool:
        if not hwnd:
            return False
        return self._call("PinWindow" if pinned else "UnPinWindow", hwnd) >= 0

    def is_app_pinned(self, hwnd: int) -> bool:
        return bool(hwnd) and self._call("IsPinnedApp", hwnd) == 1

    def set_app_pinned(self, hwnd: int, pinned: bool) -> bool:
        if not hwnd:
            return False
        return self._call("PinApp" if pinned else "UnPinApp", hwnd) >= 0


# =========================================================================== fake


@dataclass
class FakeWindow:
    """A window in :class:`FakeBackend`."""

    hwnd: int
    desktop: int
    app: str = "app"
    pinned: bool = False


@dataclass
class FakeBackend:
    """In-memory desktops for tests, screenshots and ``WSM_BACKEND=fake`` demos."""

    names: list[str] = field(default_factory=lambda: ["", "", ""])
    current_index: int = 0
    windows: dict[int, FakeWindow] = field(default_factory=dict)
    pinned_apps: set[str] = field(default_factory=set)
    calls: list[tuple[object, ...]] = field(default_factory=list)
    fail: set[str] = field(default_factory=set)
    name: str = "fake"

    def count(self) -> int:
        return len(self.names)

    def current(self) -> int:
        return self.current_index

    def desktops(self) -> list[DesktopInfo]:
        return [DesktopInfo(i, n) for i, n in enumerate(self.names)]

    def switch(self, index: int) -> bool:
        self.calls.append(("switch", index))
        if "switch" in self.fail or not 0 <= index < len(self.names):
            return False
        self.current_index = index
        return True

    def create(self) -> int | None:
        self.calls.append(("create",))
        if "create" in self.fail:
            return None
        self.names.append("")
        return len(self.names) - 1

    def remove(self, index: int, fallback: int) -> bool:
        self.calls.append(("remove", index, fallback))
        n = len(self.names)
        if "remove" in self.fail or n <= 1 or not 0 <= index < n or not 0 <= fallback < n or index == fallback:
            return False
        for w in self.windows.values():
            if w.desktop == index:
                w.desktop = fallback
        for w in self.windows.values():
            if w.desktop > index:
                w.desktop -= 1
        del self.names[index]
        if self.current_index == index:
            self.current_index = fallback if fallback < index else fallback - 1
        elif self.current_index > index:
            self.current_index -= 1
        return True

    def rename(self, index: int, name: str) -> bool:
        self.calls.append(("rename", index, name))
        if "rename" in self.fail or not 0 <= index < len(self.names):
            return False
        self.names[index] = name
        return True

    def move_window(self, hwnd: int, index: int) -> bool:
        self.calls.append(("move_window", hwnd, index))
        w = self.windows.get(hwnd)
        if w is None or not 0 <= index < len(self.names):
            return False
        w.desktop = index
        return True

    def window_desktop(self, hwnd: int) -> int | None:
        w = self.windows.get(hwnd)
        return None if w is None else w.desktop

    def is_window_pinned(self, hwnd: int) -> bool:
        w = self.windows.get(hwnd)
        return bool(w and w.pinned)

    def set_window_pinned(self, hwnd: int, pinned: bool) -> bool:
        self.calls.append(("pin_window", hwnd, pinned))
        w = self.windows.get(hwnd)
        if w is None:
            return False
        w.pinned = pinned
        return True

    def is_app_pinned(self, hwnd: int) -> bool:
        w = self.windows.get(hwnd)
        return bool(w and w.app in self.pinned_apps)

    def set_app_pinned(self, hwnd: int, pinned: bool) -> bool:
        self.calls.append(("pin_app", hwnd, pinned))
        w = self.windows.get(hwnd)
        if w is None:
            return False
        (self.pinned_apps.add if pinned else self.pinned_apps.discard)(w.app)
        return True


def load_backend(kind: str | None = None) -> tuple[DesktopBackend | None, str | None]:
    """``(backend, error)``: the DLL backend (or the fake for ``kind == "fake"`` /
    ``WSM_BACKEND=fake``). On failure the backend is None and *error* says why."""
    import os

    from wsm import paths

    kind = (kind or os.environ.get(paths.ENV_BACKEND, "")).strip().lower()
    if kind == "fake":
        return FakeBackend(names=["Code", "Browser", "Music"]), None
    try:
        return VdaBackend(paths.dll_path()), None
    except BackendError as err:
        log.warning("Virtual desktops unavailable: %s", err)
        return None, str(err)
