"""System controls for the quick panel: usage, power, volume, brightness, keep-awake, dark mode.

Everything uses what Windows ships (no extra packages, no admin rights):

=======================  ==========================================================================
CPU                      ``GetSystemTimes`` (two samples → percentage, see :mod:`wsm.core.quick`)
Memory                   ``GlobalMemoryStatusEx``
GPU                      Performance counters (PDH) ``\\GPU Engine(*)\\Utilization Percentage``
Battery                  ``GetSystemPowerStatus`` (hidden on PCs without one)
Power plan               ``powrprof``: ``PowerEnumerate`` / ``PowerGetActiveScheme`` /
                         ``PowerSetActiveScheme``
Power mode (Windows 11)  ``powrprof`` overlay schemes, only while the Balanced plan is active
Volume and mute          Core Audio ``IAudioEndpointVolume`` on the default output (COM by vtable)
Brightness               WMI ``WmiMonitorBrightness`` through Windows PowerShell — built-in
                         laptop/tablet panels only; external monitors report nothing and the
                         slider stays hidden
Keep awake               ``SetThreadExecutionState`` (display and system stay on)
Windows dark mode        ``HKCU\\…\\Themes\\Personalize`` + a ``WM_SETTINGCHANGE`` broadcast
=======================  ==========================================================================

Every probe returns ``None`` when the feature isn't there, so the panel hides that control
instead of showing made-up values. Nothing raises into the app. :class:`FakeSystem` is the
in-memory stand-in for tests, screenshots and ``WSM_BACKEND=fake``.
"""

from __future__ import annotations

import ctypes
import logging
import subprocess
import sys
import threading
import uuid
from ctypes import wintypes
from dataclasses import dataclass, field
from typing import Protocol

from wsm.core.quick import BALANCED_SCHEME, POWER_MODES, CpuTimes, gpu_percent

__all__ = ["PowerPlan", "SystemControls", "WindowsSystem", "FakeSystem", "create_system"]

log = logging.getLogger(__name__)

_WIN = sys.platform == "win32"
CREATE_NO_WINDOW = 0x08000000


@dataclass(frozen=True)
class PowerPlan:
    """A power plan (``guid`` lower-case, no braces) and its display name."""

    guid: str
    name: str


class SystemControls(Protocol):
    """What the quick panel can read and change. ``None`` = not available here."""

    def cpu_times(self) -> CpuTimes | None: ...
    def memory(self) -> tuple[int, int] | None: ...
    def gpu(self) -> int | None: ...
    def battery(self) -> tuple[int, bool] | None: ...
    def power_plans(self) -> list[PowerPlan]: ...
    def active_power_plan(self) -> str | None: ...
    def set_power_plan(self, guid: str) -> bool: ...
    def power_mode(self) -> str | None: ...
    def set_power_mode(self, guid: str) -> bool: ...
    def volume(self) -> tuple[int, bool] | None: ...
    def set_volume(self, level: int) -> bool: ...
    def set_mute(self, muted: bool) -> bool: ...
    def brightness(self) -> int | None: ...
    def set_brightness(self, level: int) -> bool: ...
    def set_keep_awake(self, on: bool) -> bool: ...
    def dark_mode(self) -> bool | None: ...
    def set_dark_mode(self, dark: bool) -> bool: ...


# =========================================================================== COM / GUID plumbing


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def parse(cls, text: str) -> GUID:
        u = uuid.UUID(text.strip("{}"))
        g = cls()
        g.Data1, g.Data2, g.Data3 = u.time_low, u.time_mid, u.time_hi_version
        for i, b in enumerate(u.bytes[8:]):
            g.Data4[i] = b
        return g

    def text(self) -> str:
        tail = bytes(self.Data4)
        return str(uuid.UUID(fields=(self.Data1, self.Data2, self.Data3, tail[0], tail[1], int.from_bytes(tail[2:], "big"))))


def _vcall(obj: ctypes.c_void_p, index: int, *args: tuple[object, object]) -> int:
    """Call method *index* of the COM object *obj*; *args* are (ctypes type, value) pairs.
    Raises OSError for a failing HRESULT."""
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *(t for t, _v in args))
    return proto(vtable[index])(obj, *(v for _t, v in args))


def _release(obj: ctypes.c_void_p | None) -> None:
    if obj:
        try:
            vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])(obj)
        except OSError:
            pass


_CLSID_MMDeviceEnumerator = "bcde0395-e52f-467c-8e3d-c4579291692e"
_IID_IMMDeviceEnumerator = "a95664d2-9614-4f35-a746-de8db63617e6"
_IID_IAudioEndpointVolume = "5cdf2c82-841e-4546-9722-0cf74078229a"
_CLSCTX_ALL = 23
_E_RENDER, _E_MULTIMEDIA = 0, 1
# vtable slots (IUnknown takes 0–2)
_ENUM_GET_DEFAULT = 4
_DEVICE_ACTIVATE = 3
_VOL_SET_SCALAR, _VOL_GET_SCALAR, _VOL_SET_MUTE, _VOL_GET_MUTE = 7, 9, 14, 15


class _Endpoint:
    """The default output's IAudioEndpointVolume, re-acquired per call so a changed default
    device (headphones plugged in) is followed."""

    def __enter__(self) -> ctypes.c_void_p:
        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitializeEx(None, 0x2)  # STA; S_FALSE / RPC_E_CHANGED_MODE are fine
        self._enum = ctypes.c_void_p()
        self._dev = ctypes.c_void_p()
        self._vol = ctypes.c_void_p()
        clsid, iid = GUID.parse(_CLSID_MMDeviceEnumerator), GUID.parse(_IID_IMMDeviceEnumerator)
        ole32.CoCreateInstance.restype = ctypes.HRESULT
        ole32.CoCreateInstance(ctypes.byref(clsid), None, _CLSCTX_ALL, ctypes.byref(iid), ctypes.byref(self._enum))
        _vcall(self._enum, _ENUM_GET_DEFAULT, (ctypes.c_int, _E_RENDER), (ctypes.c_int, _E_MULTIMEDIA), (ctypes.c_void_p, ctypes.addressof(self._dev)))
        iid_vol = GUID.parse(_IID_IAudioEndpointVolume)
        _vcall(
            self._dev,
            _DEVICE_ACTIVATE,
            (ctypes.c_void_p, ctypes.addressof(iid_vol)),
            (wintypes.DWORD, _CLSCTX_ALL),
            (ctypes.c_void_p, None),
            (ctypes.c_void_p, ctypes.addressof(self._vol)),
        )
        return self._vol

    def __exit__(self, *_exc: object) -> None:
        for obj in (self._vol, self._dev, self._enum):
            _release(obj)


# =========================================================================== PDH (GPU)

_PDH_FMT_DOUBLE = 0x00000200
_PDH_MORE_DATA = 0x800007D2


class _PdhValue(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("longValue", ctypes.c_long), ("doubleValue", ctypes.c_double), ("largeValue", ctypes.c_longlong)]

    _fields_ = [("CStatus", wintypes.DWORD), ("u", _U)]


class _PdhItem(ctypes.Structure):
    _fields_ = [("szName", wintypes.LPWSTR), ("FmtValue", _PdhValue)]


class _GpuCounter:
    """``\\GPU Engine(*)\\Utilization Percentage`` through PDH; :meth:`read` after a first collect."""

    PATH = "\\GPU Engine(*)\\Utilization Percentage"

    def __init__(self) -> None:
        self._pdh = ctypes.WinDLL("pdh")
        self._query = ctypes.c_void_p()
        self._counter = ctypes.c_void_p()
        if self._pdh.PdhOpenQueryW(None, None, ctypes.byref(self._query)) != 0:
            raise OSError("PdhOpenQuery failed")
        add = self._pdh.PdhAddEnglishCounterW
        add.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        if add(self._query, self.PATH, None, ctypes.byref(self._counter)) != 0:
            self.close()
            raise OSError("no GPU engine counters")
        self._pdh.PdhCollectQueryData(self._query)

    def read(self) -> int | None:
        pdh = self._pdh
        if pdh.PdhCollectQueryData(self._query) != 0:
            return None
        get = pdh.PdhGetFormattedCounterArrayW
        get.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        get.restype = wintypes.DWORD
        size, count = wintypes.DWORD(0), wintypes.DWORD(0)
        rc = get(self._counter, _PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), None)
        if rc != _PDH_MORE_DATA or size.value == 0:
            return None
        buf = ctypes.create_string_buffer(size.value)
        if get(self._counter, _PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), buf) != 0:
            return None
        items = ctypes.cast(buf, ctypes.POINTER(_PdhItem))
        samples = [
            (items[i].szName or "", items[i].FmtValue.u.doubleValue)
            for i in range(count.value)
            if items[i].FmtValue.CStatus in (0, 1)  # PDH_CSTATUS_VALID_DATA / NEW_DATA
        ]
        return gpu_percent(samples)

    def close(self) -> None:
        if self._query:
            self._pdh.PdhCloseQuery(self._query)
            self._query = ctypes.c_void_p()


# =========================================================================== structures


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    ]


_ES_CONTINUOUS, _ES_SYSTEM_REQUIRED, _ES_DISPLAY_REQUIRED = 0x80000000, 0x00000001, 0x00000002
_PERSONALIZE = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
_ACCESS_SCHEME = 16
_ERROR_NO_MORE_ITEMS = 259

_PS_GET_BRIGHTNESS = (
    "$b = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness -ErrorAction Stop | "
    "Where-Object { $_.Active } | Select-Object -First 1; if ($b) { [Console]::Out.Write($b.CurrentBrightness) }"
)
_PS_SET_BRIGHTNESS = (
    "$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction Stop | "
    "Where-Object { $_.Active } | Select-Object -First 1; "
    "if ($m) {{ Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness -Arguments @{{Timeout=[uint32]1; Brightness=[byte]{level}}} "
    "-ErrorAction Stop | Out-Null; [Console]::Out.Write('ok') }}"
)


def _powershell(script: str, timeout: float = 8.0) -> str | None:
    """Run a Windows PowerShell snippet without a window; its stdout, or None on failure."""
    try:
        done = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        log.debug("PowerShell failed", exc_info=True)
        return None
    if done.returncode != 0:
        log.debug("PowerShell exited %s: %s", done.returncode, (done.stderr or "").strip()[:300])
        return None
    return done.stdout


def parse_brightness(text: str | None) -> int | None:
    """``"70"`` → 70; anything else (no internal panel, an error) → None."""
    if text is None:
        return None
    text = text.strip()
    if not text.isdigit():
        return None
    return max(0, min(100, int(text)))


# =========================================================================== Windows


class WindowsSystem:
    """The real controls. Brightness calls spawn PowerShell: call them off the GUI thread."""

    def __init__(self) -> None:
        self._k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._gpu: _GpuCounter | None = None
        self._gpu_failed = False
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ usage
    def cpu_times(self) -> CpuTimes | None:
        idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        try:
            if not self._k32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
                return None
        except OSError:
            return None

        def v(ft: wintypes.FILETIME) -> int:
            return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

        return CpuTimes(v(idle), v(kernel), v(user))

    def memory(self) -> tuple[int, int] | None:
        st = _MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(st)
        try:
            if not self._k32.GlobalMemoryStatusEx(ctypes.byref(st)) or st.ullTotalPhys == 0:
                return None
        except OSError:
            return None
        return int(st.ullTotalPhys - st.ullAvailPhys), int(st.ullTotalPhys)

    def gpu(self) -> int | None:
        if self._gpu_failed:
            return None
        try:
            if self._gpu is None:
                self._gpu = _GpuCounter()
            return self._gpu.read()
        except OSError:
            log.info("GPU usage isn't readable on this PC")
            self._gpu_failed = True
            return None

    def battery(self) -> tuple[int, bool] | None:
        st = _SYSTEM_POWER_STATUS()
        try:
            if not self._k32.GetSystemPowerStatus(ctypes.byref(st)):
                return None
        except OSError:
            return None
        if st.BatteryFlag & 128 or st.BatteryFlag == 255 or st.BatteryLifePercent > 100:
            return None  # no system battery / unknown
        return int(st.BatteryLifePercent), bool(st.ACLineStatus == 1)

    # ------------------------------------------------------------------ power
    def _powrprof(self) -> ctypes.WinDLL:
        return ctypes.WinDLL("powrprof")

    def _plan_name(self, guid: GUID) -> str:
        pp = self._powrprof()
        size = wintypes.DWORD(0)
        if pp.PowerReadFriendlyName(None, ctypes.byref(guid), None, None, None, ctypes.byref(size)) != 0 or size.value == 0:
            return guid.text()
        buf = ctypes.create_string_buffer(size.value)
        if pp.PowerReadFriendlyName(None, ctypes.byref(guid), None, None, buf, ctypes.byref(size)) != 0:
            return guid.text()
        return buf.raw[: size.value].decode("utf-16-le", "replace").rstrip("\x00") or guid.text()

    def power_plans(self) -> list[PowerPlan]:
        try:
            pp = self._powrprof()
        except OSError:
            return []
        out: list[PowerPlan] = []
        for index in range(32):
            guid = GUID()
            size = wintypes.DWORD(ctypes.sizeof(guid))
            rc = pp.PowerEnumerate(None, None, None, _ACCESS_SCHEME, index, ctypes.byref(guid), ctypes.byref(size))
            if rc == _ERROR_NO_MORE_ITEMS or rc != 0:
                break
            out.append(PowerPlan(guid.text(), self._plan_name(guid)))
        return out

    def active_power_plan(self) -> str | None:
        try:
            pp = self._powrprof()
            ptr = ctypes.POINTER(GUID)()
            if pp.PowerGetActiveScheme(None, ctypes.byref(ptr)) != 0 or not ptr:
                return None
            try:
                return ptr.contents.text()
            finally:
                ctypes.windll.kernel32.LocalFree(ptr)
        except OSError:
            return None

    def set_power_plan(self, guid: str) -> bool:
        try:
            g = GUID.parse(guid)
            return self._powrprof().PowerSetActiveScheme(None, ctypes.byref(g)) == 0
        except (OSError, ValueError):
            log.info("Could not change the power plan", exc_info=True)
            return False

    def power_mode(self) -> str | None:
        """The Windows 11 power mode (overlay GUID), only while Balanced is the active plan."""
        if self.active_power_plan() != BALANCED_SCHEME:
            return None
        try:
            pp = self._powrprof()
            fn = getattr(pp, "PowerGetEffectiveOverlayScheme", None)
            if fn is None:
                return None
            g = GUID()
            if fn(ctypes.byref(g)) != 0:
                return None
        except OSError:
            return None
        text = g.text()
        return text if text in {m for m, _ in POWER_MODES} else POWER_MODES[1][0]

    def set_power_mode(self, guid: str) -> bool:
        try:
            fn = getattr(self._powrprof(), "PowerSetActiveOverlayScheme", None)
            if fn is None:
                return False
            fn.argtypes = [GUID]
            return fn(GUID.parse(guid)) == 0
        except (OSError, ValueError):
            log.info("Could not change the power mode", exc_info=True)
            return False

    # ------------------------------------------------------------------ sound
    def volume(self) -> tuple[int, bool] | None:
        try:
            with self._lock, _Endpoint() as vol:
                level, muted = ctypes.c_float(), wintypes.BOOL()
                _vcall(vol, _VOL_GET_SCALAR, (ctypes.c_void_p, ctypes.addressof(level)))
                _vcall(vol, _VOL_GET_MUTE, (ctypes.c_void_p, ctypes.addressof(muted)))
                return round(level.value * 100), bool(muted.value)
        except OSError:
            log.debug("No default audio output", exc_info=True)
            return None

    def set_volume(self, level: int) -> bool:
        try:
            with self._lock, _Endpoint() as vol:
                _vcall(vol, _VOL_SET_SCALAR, (ctypes.c_float, max(0, min(100, int(level))) / 100.0), (ctypes.c_void_p, None))
                return True
        except OSError:
            log.info("Could not change the volume", exc_info=True)
            return False

    def set_mute(self, muted: bool) -> bool:
        try:
            with self._lock, _Endpoint() as vol:
                _vcall(vol, _VOL_SET_MUTE, (wintypes.BOOL, bool(muted)), (ctypes.c_void_p, None))
                return True
        except OSError:
            log.info("Could not change mute", exc_info=True)
            return False

    # ------------------------------------------------------------------ display
    def brightness(self) -> int | None:
        return parse_brightness(_powershell(_PS_GET_BRIGHTNESS))

    def set_brightness(self, level: int) -> bool:
        out = _powershell(_PS_SET_BRIGHTNESS.format(level=max(0, min(100, int(level)))))
        return bool(out and out.strip() == "ok")

    # ------------------------------------------------------------------ keep awake / dark mode
    def set_keep_awake(self, on: bool) -> bool:
        flags = _ES_CONTINUOUS | (_ES_SYSTEM_REQUIRED | _ES_DISPLAY_REQUIRED if on else 0)
        try:
            fn = self._k32.SetThreadExecutionState
            fn.argtypes = [wintypes.DWORD]
            fn.restype = wintypes.DWORD
            return fn(flags) != 0
        except OSError:
            return False

    def dark_mode(self) -> bool | None:
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PERSONALIZE) as key:
                value, _kind = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(value) == 0
        except (OSError, ValueError, ImportError):
            return None

    def set_dark_mode(self, dark: bool) -> bool:
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PERSONALIZE, 0, winreg.KEY_SET_VALUE) as key:
                light = 0 if dark else 1
                winreg.SetValueEx(key, "AppsUseLightTheme", 0, winreg.REG_DWORD, light)
                winreg.SetValueEx(key, "SystemUsesLightTheme", 0, winreg.REG_DWORD, light)
        except (OSError, ImportError):
            log.info("Could not change the Windows colour mode", exc_info=True)
            return False
        # Tell running apps (taskbar, Explorer, Qt) off the caller's thread: a hung window would
        # otherwise stall the broadcast.
        threading.Thread(target=_broadcast_colour_change, name="wsm-colour-mode", daemon=True).start()
        return True


def _broadcast_colour_change() -> None:
    try:
        u = ctypes.WinDLL("user32")
        fn = u.SendMessageTimeoutW
        fn.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPCWSTR, wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
        fn(wintypes.HWND(0xFFFF), 0x001A, 0, "ImmersiveColorSet", 0x0002, 200, None)  # WM_SETTINGCHANGE, SMTO_ABORTIFHUNG
    except OSError:
        log.debug("WM_SETTINGCHANGE broadcast failed", exc_info=True)


# =========================================================================== fake


@dataclass
class FakeSystem:
    """In-memory controls. Set a value to ``None`` to make that control unsupported."""

    cpu_busy: int | None = 23
    mem: tuple[int, int] | None = (int(9.8 * 1024**3), 16 * 1024**3)
    gpu_busy: int | None = 14
    batt: tuple[int, bool] | None = (76, True)
    plans: list[PowerPlan] = field(
        default_factory=lambda: [
            PowerPlan(BALANCED_SCHEME, "Balanced"),
            PowerPlan("8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c", "High performance"),
            PowerPlan("a1841308-3541-4fab-bc81-f71556f20b4a", "Power saver"),
        ]
    )
    plan: str | None = BALANCED_SCHEME
    mode: str | None = POWER_MODES[1][0]
    vol: tuple[int, bool] | None = (42, False)
    bright: int | None = 70
    dark: bool | None = True
    awake: bool = False
    calls: list[tuple[object, ...]] = field(default_factory=list)
    _times: CpuTimes = field(default_factory=lambda: CpuTimes(0, 0, 0))

    def cpu_times(self) -> CpuTimes | None:
        if self.cpu_busy is None:
            return None
        # Each call adds 1000 units of CPU time of which cpu_busy % were busy.
        idle = 10 * (100 - self.cpu_busy)
        busy = 1000 - idle
        t = self._times
        self._times = CpuTimes(idle=t.idle + idle, kernel=t.kernel + idle + busy // 2, user=t.user + busy - busy // 2)
        return self._times

    def memory(self) -> tuple[int, int] | None:
        return self.mem

    def gpu(self) -> int | None:
        return self.gpu_busy

    def battery(self) -> tuple[int, bool] | None:
        return self.batt

    def power_plans(self) -> list[PowerPlan]:
        return list(self.plans)

    def active_power_plan(self) -> str | None:
        return self.plan

    def set_power_plan(self, guid: str) -> bool:
        self.calls.append(("plan", guid))
        if all(p.guid != guid for p in self.plans):
            return False
        self.plan = guid
        return True

    def power_mode(self) -> str | None:
        return self.mode if self.plan == BALANCED_SCHEME else None

    def set_power_mode(self, guid: str) -> bool:
        self.calls.append(("mode", guid))
        if self.mode is None:
            return False
        self.mode = guid
        return True

    def volume(self) -> tuple[int, bool] | None:
        return self.vol

    def set_volume(self, level: int) -> bool:
        self.calls.append(("volume", level))
        if self.vol is None:
            return False
        self.vol = (max(0, min(100, level)), self.vol[1])
        return True

    def set_mute(self, muted: bool) -> bool:
        self.calls.append(("mute", muted))
        if self.vol is None:
            return False
        self.vol = (self.vol[0], muted)
        return True

    def brightness(self) -> int | None:
        return self.bright

    def set_brightness(self, level: int) -> bool:
        self.calls.append(("brightness", level))
        if self.bright is None:
            return False
        self.bright = max(0, min(100, level))
        return True

    def set_keep_awake(self, on: bool) -> bool:
        self.calls.append(("awake", on))
        self.awake = on
        return True

    def dark_mode(self) -> bool | None:
        return self.dark

    def set_dark_mode(self, dark: bool) -> bool:
        self.calls.append(("dark", dark))
        if self.dark is None:
            return False
        self.dark = dark
        return True


def create_system(kind: str | None = None) -> SystemControls:
    """The real controls on Windows; :class:`FakeSystem` for ``"fake"``; elsewhere a fake that
    reports every control as unavailable (so nothing made-up is shown)."""
    if kind == "fake":
        return FakeSystem()
    if not _WIN:
        return FakeSystem(cpu_busy=None, mem=None, gpu_busy=None, batt=None, plans=[], plan=None, mode=None, vol=None, bright=None, dark=None)
    return WindowsSystem()
