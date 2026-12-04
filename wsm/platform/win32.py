"""Small Win32 helpers: the foreground window, sending keys and text, idle time, the keyboard
layout. All functions are safe to call on any OS (they return ``None``/``False`` off Windows).
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
from ctypes import wintypes

from wsm.core import hotkeys

__all__ = [
    "foreground_window",
    "window_title",
    "window_process_name",
    "is_real_window",
    "send_hotkey",
    "type_text",
    "idle_seconds",
    "layout_has_altgr",
    "mouse_button_down",
    "cursor_pos",
    "set_foreground",
]

log = logging.getLogger(__name__)

_WIN = sys.platform == "win32"

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

_EXTENDED_VKS = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x6F, 0x5B, 0x5C, 0x2C}
_VK_MOD = {"Ctrl": 0x11, "Alt": 0x12, "Shift": 0x10, "Win": 0x5B}


def _user32():  # type: ignore[no-untyped-def]
    return ctypes.WinDLL("user32", use_last_error=True)


def foreground_window() -> int | None:
    """Handle of the window that has the keyboard focus (None when unknown)."""
    if not _WIN:
        return None
    try:
        u = _user32()
        u.GetForegroundWindow.restype = wintypes.HWND
        h = u.GetForegroundWindow()
        return int(h) if h else None
    except OSError:
        return None


def window_title(hwnd: int) -> str:
    """Title of *hwnd* ("" when unknown). Never log this directly — see ``wsm.log.window_label``."""
    if not _WIN or not hwnd:
        return ""
    try:
        u = _user32()
        u.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        n = u.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value
    except OSError:
        return ""


def window_process_name(hwnd: int) -> str | None:
    """Executable name of the process owning *hwnd* (``"chrome.exe"``), None when unknown."""
    if not _WIN or not hwnd:
        return None
    try:
        u = _user32()
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        k.OpenProcess.restype = wintypes.HANDLE
        h = k.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return None
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
            if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value)
        finally:
            k.CloseHandle(h)
    except OSError:
        return None
    return None


def is_real_window(hwnd: int | None) -> bool:
    """True for a visible top-level window that isn't the desktop or the taskbar."""
    if not _WIN or not hwnd:
        return False
    try:
        u = _user32()
        u.IsWindowVisible.argtypes = [wintypes.HWND]
        u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        if not u.IsWindowVisible(hwnd):
            return False
        buf = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(hwnd, buf, 256)
        return buf.value not in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd")
    except OSError:
        return False


# --------------------------------------------------------------------------- SendInput


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


def _key(vk: int, up: bool) -> _INPUT:
    flags = KEYEVENTF_KEYUP if up else 0
    if vk in _EXTENDED_VKS:
        flags |= KEYEVENTF_EXTENDEDKEY
    return _INPUT(INPUT_KEYBOARD, _INPUTUNION(ki=_KEYBDINPUT(vk, 0, flags, 0, 0)))


def _unicode(ch: int, up: bool) -> _INPUT:
    flags = KEYEVENTF_UNICODE | (KEYEVENTF_KEYUP if up else 0)
    return _INPUT(INPUT_KEYBOARD, _INPUTUNION(ki=_KEYBDINPUT(0, ch, flags, 0, 0)))


def hotkey_inputs(text: str) -> list[tuple[int, bool]]:
    """``(virtual key, key up?)`` sequence that presses shortcut *text* (pure; tested)."""
    hk = hotkeys.parse(text)
    mods = [_VK_MOD[m] for m in hotkeys.MODIFIERS if m in hk.modifiers]
    vk = hotkeys.KEY_NAMES[hk.key]
    seq = [(m, False) for m in mods] + [(vk, False), (vk, True)] + [(m, True) for m in reversed(mods)]
    return seq


def _send(inputs: list[_INPUT]) -> bool:
    if not _WIN or not inputs:
        return False
    u = _user32()
    arr = (_INPUT * len(inputs))(*inputs)
    u.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
    u.SendInput.restype = wintypes.UINT
    sent = u.SendInput(len(inputs), ctypes.byref(arr), ctypes.sizeof(_INPUT))
    return sent == len(inputs)


def send_hotkey(text: str) -> bool:
    """Press shortcut *text* (``"Ctrl+Shift+T"``) in the foreground window."""
    return _send([_key(vk, up) for vk, up in hotkey_inputs(text)])


def type_text(text: str) -> bool:
    """Type *text* into the foreground window (Unicode, layout independent)."""
    inputs: list[_INPUT] = []
    data = text.encode("utf-16-le")
    for i in range(0, len(data), 2):
        unit = int.from_bytes(data[i : i + 2], "little")
        if unit == 0x0A:  # newline → Enter
            inputs += [_key(0x0D, False), _key(0x0D, True)]
            continue
        inputs += [_unicode(unit, False), _unicode(unit, True)]
    return _send(inputs)


# --------------------------------------------------------------------------- misc


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def idle_seconds() -> float | None:
    """Seconds since the last keyboard or mouse input (None when unknown)."""
    if not _WIN:
        return None
    try:
        info = _LASTINPUTINFO(ctypes.sizeof(_LASTINPUTINFO), 0)
        if not _user32().GetLastInputInfo(ctypes.byref(info)):
            return None
        k = ctypes.WinDLL("kernel32")
        k.GetTickCount.restype = wintypes.DWORD
        return ((k.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000.0
    except OSError:
        return None


def layout_has_altgr() -> bool:
    """True when the active keyboard layout types characters with Ctrl+Alt (AltGr), e.g. German."""
    if not _WIN:
        return False
    try:
        u = _user32()
        u.GetKeyboardLayout.restype = ctypes.c_void_p
        u.VkKeyScanExW.argtypes = [wintypes.WCHAR, ctypes.c_void_p]
        u.VkKeyScanExW.restype = ctypes.c_short
        hkl = u.GetKeyboardLayout(0)
        for ch in "@€{}[]\\|~µ":
            r = u.VkKeyScanExW(ch, hkl)
            if r == -1:
                continue
            shift_state = (r >> 8) & 0xFF
            if shift_state & 0x06 == 0x06:  # Ctrl + Alt
                return True
    except OSError:
        return False
    return False


def cursor_pos() -> tuple[int, int] | None:
    """Cursor position in physical screen pixels (None when unknown)."""
    if not _WIN:
        return None
    try:
        pt = wintypes.POINT()
        if _user32().GetCursorPos(ctypes.byref(pt)):
            return pt.x, pt.y
    except OSError:
        return None
    return None


def mouse_button_down() -> bool:
    """True while the left or right mouse button is held anywhere on screen (read-only poll)."""
    if not _WIN:
        return False
    try:
        user32 = _user32()
        return bool(user32.GetAsyncKeyState(0x01) & 0x8000 or user32.GetAsyncKeyState(0x02) & 0x8000)
    except OSError:
        return False


def set_foreground(hwnd: int | None) -> bool:
    """Give *hwnd* the keyboard focus (SetForegroundWindow). Windows only lets the foreground
    process do this, which the quick panel is when it hands focus back to your window."""
    if not _WIN or not hwnd:
        return False
    try:
        u = _user32()
        u.SetForegroundWindow.argtypes = [wintypes.HWND]
        u.SetForegroundWindow.restype = wintypes.BOOL
        u.IsWindow.argtypes = [wintypes.HWND]
        return bool(u.IsWindow(hwnd) and u.SetForegroundWindow(hwnd))
    except OSError:
        return False
