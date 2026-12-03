"""Global hotkeys and the "summon" mouse button, delivered through Qt's own event loop.

* **Hotkeys** use ``RegisterHotKey`` on a hidden window owned by Workspace Manager. Windows posts
  ``WM_HOTKEY`` to that window, a Qt native event filter picks it up, and :attr:`hotkey_pressed`
  fires on the main thread. ``MOD_NOREPEAT`` is always set, so holding a shortcut fires once.
  ``RegisterHotKey`` fails when another program already owns the shortcut; that is reported back
  so the Shortcuts page can say "Taken by another app".
* **The mouse button** uses Raw Input (``RegisterRawInputDevices`` with ``RIDEV_INPUTSINK``):
  Windows *copies* mouse input to our window. Unlike a low-level mouse hook this never sits in
  the input path, so a busy Workspace Manager can never make your mouse lag, and the button keeps
  doing what it normally does (e.g. Back in a browser).

No threads and no polling. :class:`FakeInput` has the same API for tests.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, Signal

from wsm.core.hotkeys import Hotkey

__all__ = ["InputBackend", "WinInput", "FakeInput", "create_input"]

log = logging.getLogger(__name__)

WM_HOTKEY = 0x0312
WM_INPUT = 0x00FF
RID_INPUT = 0x10000003
RIDEV_REMOVE = 0x00000001
RIDEV_INPUTSINK = 0x00000100
RIM_TYPEMOUSE = 0
RI_MOUSE_MIDDLE_BUTTON_DOWN = 0x0010
RI_MOUSE_BUTTON_4_DOWN = 0x0040
RI_MOUSE_BUTTON_5_DOWN = 0x0100
VK_CONTROL = 0x11

_MSG_MESSAGE_OFFSET = ctypes.sizeof(ctypes.c_void_p)  # MSG.hwnd, then MSG.message


class InputBackend(QObject):
    """Interface: register global hotkeys and listen for a mouse button."""

    #: A registered hotkey id was pressed.
    hotkey_pressed = Signal(int)
    #: The watched mouse button went down ("x1", "x2" or "ctrl_middle").
    mouse_button = Signal(str)

    def register_hotkey(self, hid: int, hotkey: Hotkey) -> bool:  # pragma: no cover - interface
        """Register *hotkey* under *hid*; False when the OS refused (taken by another program)."""
        raise NotImplementedError

    def unregister_hotkey(self, hid: int) -> None:  # pragma: no cover - interface
        """Forget *hid*."""
        raise NotImplementedError

    def unregister_all(self) -> None:
        """Forget every hotkey."""
        for hid in list(self.registered()):
            self.unregister_hotkey(hid)

    def registered(self) -> dict[int, Hotkey]:  # pragma: no cover - interface
        """Currently registered hotkeys."""
        raise NotImplementedError

    def set_mouse_button(self, button: str) -> bool:  # pragma: no cover - interface
        """Watch *button* ("off", "x1", "x2", "ctrl_middle"); False when listening failed."""
        raise NotImplementedError

    def close(self) -> None:
        """Release everything (on quit)."""
        self.unregister_all()
        self.set_mouse_button("off")


# =========================================================================== fake


class FakeInput(InputBackend):
    """Records registrations; tests call :meth:`press` / :meth:`click`."""

    def __init__(self, parent: QObject | None = None, *, taken: set[str] | None = None) -> None:
        super().__init__(parent)
        self._hotkeys: dict[int, Hotkey] = {}
        self.taken = set(taken or ())  # shortcut texts "another program" owns
        self.button = "off"

    def register_hotkey(self, hid: int, hotkey: Hotkey) -> bool:
        if hotkey.text() in self.taken or any(h.text() == hotkey.text() for h in self._hotkeys.values()):
            return False
        self._hotkeys[hid] = hotkey
        return True

    def unregister_hotkey(self, hid: int) -> None:
        self._hotkeys.pop(hid, None)

    def registered(self) -> dict[int, Hotkey]:
        return dict(self._hotkeys)

    def set_mouse_button(self, button: str) -> bool:
        self.button = button
        return True

    def press(self, text: str) -> bool:
        """Simulate pressing shortcut *text*; True when something was registered for it."""
        for hid, hk in self._hotkeys.items():
            if hk.text() == text:
                self.hotkey_pressed.emit(hid)
                return True
        return False

    def click(self, button: str | None = None) -> None:
        """Simulate the watched mouse button."""
        b = button or self.button
        if b != "off" and b == self.button:
            self.mouse_button.emit(b)


# =========================================================================== Windows


class _RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", wintypes.USHORT),
        ("usUsage", wintypes.USHORT),
        ("dwFlags", wintypes.DWORD),
        ("hwndTarget", wintypes.HWND),
    ]


class _RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [
        ("dwType", wintypes.DWORD),
        ("dwSize", wintypes.DWORD),
        ("hDevice", wintypes.HANDLE),
        ("wParam", wintypes.WPARAM),
    ]


class _BUTTONS(ctypes.Structure):
    _fields_ = [("usButtonFlags", wintypes.USHORT), ("usButtonData", wintypes.USHORT)]


class _BUTTONS_UNION(ctypes.Union):
    _fields_ = [("ulButtons", wintypes.ULONG), ("s", _BUTTONS)]


class _RAWMOUSE(ctypes.Structure):
    _fields_ = [
        ("usFlags", wintypes.USHORT),
        ("u", _BUTTONS_UNION),
        ("ulRawButtons", wintypes.ULONG),
        ("lLastX", wintypes.LONG),
        ("lLastY", wintypes.LONG),
        ("ulExtraInformation", wintypes.ULONG),
    ]


class _RAWINPUT(ctypes.Structure):
    _fields_ = [("header", _RAWINPUTHEADER), ("mouse", _RAWMOUSE), ("_pad", ctypes.c_byte * 32)]


def decode_buttons(flags: int, button: str, ctrl_down: bool) -> bool:
    """True when raw button *flags* contain the press of the watched *button* (pure; tested)."""
    if button == "x1":
        return bool(flags & RI_MOUSE_BUTTON_4_DOWN)
    if button == "x2":
        return bool(flags & RI_MOUSE_BUTTON_5_DOWN)
    if button == "ctrl_middle":
        return bool(flags & RI_MOUSE_MIDDLE_BUTTON_DOWN) and ctrl_down
    return False


class _Filter(QAbstractNativeEventFilter):
    def __init__(self, owner: "WinInput") -> None:
        super().__init__()
        self._owner = owner

    def nativeEventFilter(self, _event_type, message):  # noqa: N802, ANN001, ANN201 - Qt signature
        try:
            addr = int(message)
            msg_id = ctypes.c_uint.from_address(addr + _MSG_MESSAGE_OFFSET).value
            if msg_id == WM_HOTKEY or msg_id == WM_INPUT:
                # Qt offers a posted message twice (event dispatcher, then window procedure):
                # a consumed WM_HOTKEY stops at the first; WM_INPUT is de-duplicated by handle.
                return self._owner._on_message(wintypes.MSG.from_address(addr)), 0  # noqa: SLF001
        except Exception:  # noqa: BLE001 - a filter must never raise into Qt
            log.debug("native event filter failed", exc_info=True)
        return False, 0


class WinInput(InputBackend):
    """The real thing: ``RegisterHotKey`` + Raw Input on a hidden native window."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QWidget

        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        u = self._user32
        u.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        u.RegisterHotKey.restype = wintypes.BOOL
        u.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        u.RegisterRawInputDevices.argtypes = [ctypes.POINTER(_RAWINPUTDEVICE), wintypes.UINT, wintypes.UINT]
        u.GetRawInputData.argtypes = [
            wintypes.HANDLE,
            wintypes.UINT,
            ctypes.c_void_p,
            ctypes.POINTER(wintypes.UINT),
            wintypes.UINT,
        ]
        u.GetRawInputData.restype = wintypes.UINT
        u.GetAsyncKeyState.argtypes = [ctypes.c_int]
        u.GetAsyncKeyState.restype = ctypes.c_short
        self._window = QWidget()
        self._window.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self._window.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self._window.setWindowTitle("Workspace Manager input")
        self._hwnd = int(self._window.winId())
        self._hotkeys: dict[int, Hotkey] = {}
        self._button = "off"
        self._last_raw: int | None = None
        self._filter = _Filter(self)
        app = QCoreApplication.instance()
        if app is not None:
            app.installNativeEventFilter(self._filter)

    @property
    def hwnd(self) -> int:
        """The hidden window receiving WM_HOTKEY / WM_INPUT."""
        return self._hwnd

    # ------------------------------------------------------------------ hotkeys
    def register_hotkey(self, hid: int, hotkey: Hotkey) -> bool:
        self.unregister_hotkey(hid)
        mods, vk = hotkey.win32()
        ok = bool(self._user32.RegisterHotKey(self._hwnd, hid, mods, vk))
        if ok:
            self._hotkeys[hid] = hotkey
        else:
            log.info("Shortcut %s is taken by another program (error %s)", hotkey.text(), ctypes.get_last_error())
        return ok

    def unregister_hotkey(self, hid: int) -> None:
        if self._hotkeys.pop(hid, None) is not None:
            self._user32.UnregisterHotKey(self._hwnd, hid)

    def registered(self) -> dict[int, Hotkey]:
        return dict(self._hotkeys)

    # ------------------------------------------------------------------ mouse
    def set_mouse_button(self, button: str) -> bool:
        if button == self._button:
            return True
        want = button != "off"
        had = self._button != "off"
        self._button = button
        if want == had:
            return True
        dev = _RAWINPUTDEVICE(0x01, 0x02, RIDEV_INPUTSINK if want else RIDEV_REMOVE, self._hwnd if want else None)
        ok = bool(self._user32.RegisterRawInputDevices(ctypes.byref(dev), 1, ctypes.sizeof(_RAWINPUTDEVICE)))
        if not ok:
            log.warning("Could not %s mouse input (error %s)", "listen to" if want else "stop listening to", ctypes.get_last_error())
            if want:
                self._button = "off"
        return ok

    # ------------------------------------------------------------------ messages
    def _on_message(self, msg: wintypes.MSG) -> bool:
        """Handle WM_HOTKEY / WM_INPUT for our window; True when the message is consumed."""
        if not msg.hWnd or int(msg.hWnd) != self._hwnd:
            return False
        if msg.message == WM_HOTKEY:
            self.hotkey_pressed.emit(int(msg.wParam))
            return True
        if msg.message == WM_INPUT and self._button != "off":
            if msg.lParam == self._last_raw:
                return False
            self._last_raw = msg.lParam
            raw = _RAWINPUT()
            size = wintypes.UINT(ctypes.sizeof(raw))
            got = self._user32.GetRawInputData(msg.lParam, RID_INPUT, ctypes.byref(raw), ctypes.byref(size), ctypes.sizeof(_RAWINPUTHEADER))
            if got == 0xFFFFFFFF or raw.header.dwType != RIM_TYPEMOUSE:
                return False
            flags = raw.mouse.u.s.usButtonFlags
            if not flags:
                return False  # a move
            ctrl = bool(self._user32.GetAsyncKeyState(VK_CONTROL) & 0x8000) if self._button == "ctrl_middle" else False
            if decode_buttons(flags, self._button, ctrl):
                self.mouse_button.emit(self._button)
        return False

    def close(self) -> None:
        super().close()
        app = QCoreApplication.instance()
        if app is not None:
            app.removeNativeEventFilter(self._filter)
        self._window.deleteLater()


def create_input(parent: QObject | None = None) -> InputBackend:
    """The Windows implementation, or a :class:`FakeInput` elsewhere / when it can't start."""
    if sys.platform == "win32":
        try:
            return WinInput(parent)
        except Exception:  # noqa: BLE001 - shortcuts are optional; the app must still start
            log.exception("Global shortcuts are unavailable")
    return FakeInput(parent)
