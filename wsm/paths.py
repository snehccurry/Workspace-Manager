"""Filesystem locations and environment switches.

Every directory helper creates its directory lazily on call (never at import).

Environment switches:
    WSM_DATA_DIR            override the data directory (tests, portable installs)
    WSM_NO_SINGLE_INSTANCE  "1" disables the single-instance lock and the command server
    WSM_FORCE_TRAY          "0"/"1" overrides QSystemTrayIcon.isSystemTrayAvailable()
    WSM_BACKEND             "fake" runs on an in-memory desktop backend (demos, tests)
    WSM_VDA_DLL             path of a VirtualDesktopAccessor.dll to use instead of the bundled one
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

__all__ = [
    "ENV_DATA_DIR",
    "ENV_NO_SINGLE_INSTANCE",
    "ENV_FORCE_TRAY",
    "ENV_BACKEND",
    "ENV_VDA_DLL",
    "env_flag",
    "no_single_instance",
    "force_tray",
    "repo_root",
    "data_dir",
    "db_path",
    "settings_path",
    "log_dir",
    "exports_dir",
    "asset",
    "dll_path",
]

log = logging.getLogger(__name__)

ENV_DATA_DIR = "WSM_DATA_DIR"
ENV_NO_SINGLE_INSTANCE = "WSM_NO_SINGLE_INSTANCE"
ENV_FORCE_TRAY = "WSM_FORCE_TRAY"
ENV_BACKEND = "WSM_BACKEND"
ENV_VDA_DLL = "WSM_VDA_DLL"

DLL_NAME = "VirtualDesktopAccessor.dll"

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


def env_flag(name: str, default: bool = False) -> bool:
    """Return True when environment variable *name* is set to a truthy value ("1", "true", ...)."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE or value == "":
        return False
    return default


def no_single_instance() -> bool:
    """True when WSM_NO_SINGLE_INSTANCE disables the single-instance guard."""
    return env_flag(ENV_NO_SINGLE_INSTANCE)


def force_tray() -> bool | None:
    """WSM_FORCE_TRAY override: True/False when set to 1/0, else None (ask Qt)."""
    raw = os.environ.get(ENV_FORCE_TRAY)
    if raw is None:
        return None
    value = raw.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    return None


def repo_root() -> Path:
    """Directory containing the ``wsm`` package (source checkout root)."""
    return Path(__file__).resolve().parent.parent


def _ensure(path: Path) -> Path:
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        log.exception("Could not create directory %s", path)
    return path


def _default_data_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
        return root / "WorkspaceManager"
    xdg = os.environ.get("XDG_DATA_HOME")
    root = Path(xdg) if xdg and os.path.isabs(xdg) else Path.home() / ".local" / "share"
    return root / "workspace-manager"


def data_dir() -> Path:
    """Per-user data directory (WSM_DATA_DIR first), created if missing."""
    override = os.environ.get(ENV_DATA_DIR)
    path = Path(override).expanduser() if override else _default_data_dir()
    return _ensure(path)


def db_path() -> Path:
    """Path of the SQLite database (usage history, macros, workspaces)."""
    return data_dir() / "wsm.db"


def settings_path() -> Path:
    """Path of settings.json."""
    return data_dir() / "settings.json"


def log_dir() -> Path:
    """Directory for wsm.log / crash.log, created if missing."""
    return _ensure(data_dir() / "logs")


def exports_dir() -> Path:
    """Default folder offered for exports (the user's Documents when known)."""
    docs = Path.home() / "Documents"
    return docs if docs.is_dir() else Path.home()


def asset(rel: str | os.PathLike[str]) -> Path:
    """Absolute path of a bundled asset (PyInstaller ``sys._MEIPASS`` aware).

    ``asset("icon.png")`` → ``<base>/wsm/assets/icon.png``.
    """
    base = Path(getattr(sys, "_MEIPASS", repo_root()))
    return base / "wsm" / "assets" / Path(rel)


def dll_path() -> Path:
    """The VirtualDesktopAccessor.dll to load: ``WSM_VDA_DLL`` or the bundled copy."""
    override = os.environ.get(ENV_VDA_DLL)
    if override:
        return Path(override).expanduser()
    return asset(DLL_NAME)
