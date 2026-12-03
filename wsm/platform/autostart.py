"""Launch at login through the per-user Run key (``HKCU\\...\\CurrentVersion\\Run``).

The registry is the source of truth (there is no setting for it). Windows' own *Startup apps*
page can switch the entry off; that shows up as ``disabled_by_os`` through the
``StartupApproved`` key. Nothing is written unless the user turns the option on.
"""

from __future__ import annotations

import logging
import os
import sys
from typing import Any

from wsm import APP_NAME

__all__ = ["RUN_KEY", "APPROVED_KEY", "AUTOSTART_FLAG", "command_line", "windows_status", "status", "is_enabled", "set_enabled", "is_supported"]

log = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
VALUE_NAME = APP_NAME
AUTOSTART_FLAG = "--autostart"


def _frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _quote(arg: str) -> str:
    trailing = len(arg) - len(arg.rstrip("\\"))
    return '"' + arg + "\\" * trailing + '"'


def command_line(executable: str | None = None, frozen: bool | None = None, source_root: str | None = None) -> str:
    """The command written to the Run key.

    Frozen: ``"<exe>" --autostart``. From source: ``pythonw.exe`` (when present) with
    ``-m wsm --autostart``, run from the checkout folder via ``-c`` when *source_root* is given.
    """
    exe = executable or sys.executable
    is_frozen = _frozen() if frozen is None else frozen
    if is_frozen:
        return f"{_quote(exe)} {AUTOSTART_FLAG}"
    pythonw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    interpreter = pythonw if os.path.exists(pythonw) else exe
    if source_root:
        boot = "import sys;sys.path.insert(0,sys.argv.pop(1));from wsm.app import main;sys.exit(main())"
        return f'{_quote(interpreter)} -c "{boot}" {_quote(source_root)} {AUTOSTART_FLAG}'
    return f"{_quote(interpreter)} -m wsm {AUTOSTART_FLAG}"


def _expected() -> str:
    if _frozen():
        return command_line()
    from wsm import paths

    root = str(paths.repo_root())
    in_site = "site-packages" in root.replace("\\", "/").split("/")
    return command_line(source_root=None if in_site else root)


def windows_status(run_value: str | None, expected: str, approved: bytes | None) -> str:
    """``off`` · ``on`` · ``disabled_by_os`` · ``needs_repair`` (pure; tested)."""
    if not run_value:
        return "off"
    if approved and (approved[0] & 0x01):
        return "disabled_by_os"
    if " ".join(run_value.split()).casefold() != " ".join(expected.split()).casefold():
        return "needs_repair"
    return "on"


def _winreg() -> Any:
    if sys.platform != "win32":
        return None
    import winreg

    return winreg


def _read(subkey: str) -> Any:
    reg = _winreg()
    if reg is None:
        return None
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, subkey, 0, reg.KEY_READ) as key:
            return reg.QueryValueEx(key, VALUE_NAME)[0]
    except OSError:
        return None


def is_supported() -> bool:
    """True on Windows."""
    return sys.platform == "win32"


def status() -> str:
    """The current state (``off`` off Windows). Never raises."""
    try:
        run = _read(RUN_KEY)
        approved = _read(APPROVED_KEY)
        return windows_status(
            run if isinstance(run, str) else None,
            _expected(),
            bytes(approved) if isinstance(approved, (bytes, bytearray)) else None,
        )
    except Exception:  # noqa: BLE001
        log.exception("Could not read the launch-at-login state")
        return "off"


def is_enabled() -> bool:
    """True when registered (``on`` or ``needs_repair``)."""
    return status() in ("on", "needs_repair")


def set_enabled(enabled: bool) -> bool:
    """Write or remove the Run value (and clear a stale StartupApproved record). Never raises."""
    reg = _winreg()
    if reg is None:
        return False
    try:
        if enabled:
            with reg.CreateKeyEx(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_SET_VALUE) as key:
                reg.SetValueEx(key, VALUE_NAME, 0, reg.REG_SZ, _expected())
        else:
            _delete(reg, RUN_KEY)
        _delete(reg, APPROVED_KEY)
        return True
    except OSError:
        log.exception("Could not change launch at login")
        return False


def _delete(reg: Any, subkey: str) -> None:
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, subkey, 0, reg.KEY_SET_VALUE) as key:
            reg.DeleteValue(key, VALUE_NAME)
    except FileNotFoundError:
        pass
