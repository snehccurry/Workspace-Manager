"""User settings: dataclass + validators + debounced atomic JSON persistence (``settings.json``).

Usage history, macros and workspaces live in the database; everything the user *configures*
lives here. *Launch at login* is not a setting: its truth is the Windows Run key
(:mod:`wsm.platform.autostart`).
"""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal

from wsm.core import hotkeys
from wsm.core.actions import DEFAULT_BINDINGS, is_action_id
from wsm.core.quick import FOCUS_MAX, FOCUS_MIN, PANEL_TABS

__all__ = [
    "deck_dimensions",
    "SCHEMA_VERSION",
    "Settings",
    "SettingsStore",
    "VALIDATORS",
    "validate",
    "is_valid",
    "THEMES",
    "ACCENTS",
    "DOCK_MODES",
    "MOUSE_BUTTONS",
    "DECK_SIZES",
    "QUICK_TABS",
]

log = logging.getLogger(__name__)

SCHEMA_VERSION = 1
SAVE_DEBOUNCE_MS = 300

THEMES = ("system", "dark", "light")
ACCENTS = ("sky", "indigo", "teal", "rose", "amber", "violet")
#: ``pinned``: the dock stays where you put it. ``autohide``: it appears when summoned (shortcut,
#: mouse button, tray) and hides again after you switch or move the mouse away.
DOCK_MODES = ("pinned", "autohide")
#: The mouse button that summons the dock at the cursor.
MOUSE_BUTTONS = ("off", "x1", "x2", "ctrl_middle")
#: Macro deck layouts as "columns x rows".
DECK_SIZES = ("3x2", "4x3", "5x3", "8x4")
#: Tabs of the quick panel (the last one used is reopened).
QUICK_TABS = tuple(t for t, _label, _icon in PANEL_TABS)


@dataclass(frozen=True)
class Settings:
    """All persisted user settings with their defaults (immutable; use SettingsStore.update)."""

    theme: str = "system"
    accent: str = "sky"
    animations: bool = True
    # dock
    dock_enabled: bool = True
    dock_mode: str = "pinned"
    dock_show_numbers: bool = True
    dock_show_names: bool = True
    dock_collapsed: bool = False
    dock_panel_button: bool = True
    wrap_around: bool = True
    move_follows: bool = True
    switch_hud: bool = True
    # input
    hotkeys_enabled: bool = True
    hotkeys: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_BINDINGS))
    mouse_button: str = "x1"
    # macro deck
    deck_size: str = "5x3"
    # quick panel
    quick_tab: str = "controls"
    keep_awake: bool = False
    focus_minutes: int = 25
    focus_keep_awake: bool = True
    # OBS
    obs_enabled: bool = False
    obs_host: str = "127.0.0.1"
    obs_port: int = 4455
    obs_password: str = ""  # DPAPI-protected on Windows (see platform.secrets)
    obs_scene_map: dict[str, str] = field(default_factory=dict)  # "1".."N" (desktop number) → scene
    # tracking & privacy
    tracking_enabled: bool = True
    idle_minutes: int = 5
    seconds_saved_per_action: int = 2
    log_window_titles: bool = False
    # system
    close_to_tray: bool = True
    start_minimized: bool = False
    onboarded: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Plain dict of all fields (containers copied)."""
        return {f.name: _copy(getattr(self, f.name)) for f in fields(self)}


def _copy(value: Any) -> Any:
    if isinstance(value, dict):
        return dict(value)
    return list(value) if isinstance(value, (list, tuple)) else value


# --------------------------------------------------------------------------- validators


def _is_bool(v: Any) -> bool:
    return type(v) is bool


def _is_int(v: Any) -> bool:
    return type(v) is int


def _choice(options: tuple[Any, ...]) -> Callable[[Any], bool]:
    def check(v: Any) -> bool:
        if isinstance(options[0], int):
            return _is_int(v) and v in options
        return isinstance(v, str) and v in options

    return check


def _int_range(lo: int, hi: int) -> Callable[[Any], bool]:
    def check(v: Any) -> bool:
        return _is_int(v) and lo <= v <= hi

    return check


def _text(max_len: int, allow_empty: bool = True) -> Callable[[Any], bool]:
    def check(v: Any) -> bool:
        return isinstance(v, str) and len(v) <= max_len and (allow_empty or bool(v.strip()))

    return check


def _hotkey_map(v: Any) -> bool:
    if not isinstance(v, dict) or len(v) > 200:
        return False
    return all(isinstance(k, str) and is_action_id(k) and isinstance(t, str) and hotkeys.is_valid(t) for k, t in v.items())


def _scene_map(v: Any) -> bool:
    if not isinstance(v, dict) or len(v) > 50:
        return False
    return all(
        isinstance(k, str) and k.isdigit() and 1 <= int(k) <= 50 and isinstance(t, str) and len(t) <= 200
        for k, t in v.items()
    )


VALIDATORS: dict[str, Callable[[Any], bool]] = {
    "theme": _choice(THEMES),
    "accent": _choice(ACCENTS),
    "animations": _is_bool,
    "dock_enabled": _is_bool,
    "dock_mode": _choice(DOCK_MODES),
    "dock_show_numbers": _is_bool,
    "dock_show_names": _is_bool,
    "dock_collapsed": _is_bool,
    "dock_panel_button": _is_bool,
    "wrap_around": _is_bool,
    "move_follows": _is_bool,
    "switch_hud": _is_bool,
    "hotkeys_enabled": _is_bool,
    "hotkeys": _hotkey_map,
    "mouse_button": _choice(MOUSE_BUTTONS),
    "deck_size": _choice(DECK_SIZES),
    "quick_tab": _choice(QUICK_TABS),
    "keep_awake": _is_bool,
    "focus_minutes": _int_range(FOCUS_MIN, FOCUS_MAX),
    "focus_keep_awake": _is_bool,
    "obs_enabled": _is_bool,
    "obs_host": _text(255, allow_empty=False),
    "obs_port": _int_range(1, 65535),
    "obs_password": _text(4096),
    "obs_scene_map": _scene_map,
    "tracking_enabled": _is_bool,
    "idle_minutes": _int_range(1, 60),
    "seconds_saved_per_action": _int_range(0, 10),
    "log_window_titles": _is_bool,
    "close_to_tray": _is_bool,
    "start_minimized": _is_bool,
    "onboarded": _is_bool,
}


def deck_dimensions(size: str) -> tuple[int, int]:
    """``"5x3"`` → ``(5, 3)`` (columns, rows)."""
    cols, rows = size.split("x")
    return int(cols), int(rows)


_FIELD_NAMES = tuple(f.name for f in fields(Settings))


def is_valid(key: str, value: Any) -> bool:
    """True when *value* is acceptable for setting *key* (KeyError for unknown keys)."""
    if key not in VALIDATORS:
        raise KeyError(key)
    return VALIDATORS[key](value)


def validate(key: str, value: Any) -> Any:
    """Return the normalized value or raise KeyError (unknown key) / ValueError (invalid).

    Shortcut maps are normalized to canonical text (``"ctrl+alt+right"`` → ``"Ctrl+Alt+Right"``).
    """
    if not is_valid(key, value):
        raise ValueError(f"invalid value for setting {key!r}: {value!r}")
    if key == "hotkeys":
        return {k: hotkeys.normalize(t) for k, t in value.items()}
    return _copy(value)


def _settings_from_dict(data: dict[str, Any]) -> Settings:
    defaults = Settings()
    values: dict[str, Any] = {}
    for name in _FIELD_NAMES:
        if name not in data:
            continue
        value = data[name]
        if VALIDATORS[name](value):
            values[name] = validate(name, value)
        else:
            log.warning("settings.json: invalid %s=%r; using default %r", name, value, getattr(defaults, name))
    unknown = set(data) - set(_FIELD_NAMES) - {"schema_version"}
    if unknown:
        log.info("settings.json: dropping unknown keys %s", ", ".join(sorted(unknown)))
    return dataclasses.replace(defaults, **values)


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.05)


class SettingsStore(QObject):
    """Owns the current :class:`Settings`, validates updates and persists them.

    ``update(**changes)`` is all-or-nothing (unknown key → KeyError, invalid → ValueError),
    emits ``changed(key)`` synchronously for each key whose value actually changed, and schedules
    a debounced (300 ms) atomic write; ``flush()`` writes immediately.
    """

    changed = Signal(str)

    def __init__(self, path: str | os.PathLike[str] | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        if path is None:
            from wsm import paths  # noqa: PLC0415

            path = paths.settings_path()
        self._path = Path(path)
        self._dirty = False
        self._settings = self._load()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(SAVE_DEBOUNCE_MS)
        self._timer.timeout.connect(self.flush)

    # ------------------------------------------------------------------ access

    @property
    def path(self) -> Path:
        """settings.json location."""
        return self._path

    @property
    def settings(self) -> Settings:
        """Current immutable settings snapshot."""
        return self._settings

    @property
    def dirty(self) -> bool:
        """True while a write is pending."""
        return self._dirty

    def get(self, key: str) -> Any:
        """Value of one setting (KeyError for unknown keys; lists are copies)."""
        if key not in VALIDATORS:
            raise KeyError(key)
        return _copy(getattr(self._settings, key))

    def __getattr__(self, name: str) -> Any:
        # Convenience: store.dock_mode == store.settings.dock_mode.
        if name.startswith("_") or name not in VALIDATORS:
            raise AttributeError(name)
        return _copy(getattr(self._settings, name))

    # ------------------------------------------------------------------ mutation

    def update(self, **changes: Any) -> list[str]:
        """Validate and apply *changes*; returns the keys that actually changed."""
        normalized: dict[str, Any] = {}
        for key, value in changes.items():
            normalized[key] = validate(key, value)
        changed_keys = [k for k, v in normalized.items() if getattr(self._settings, k) != v]
        if not changed_keys:
            return []
        self._settings = dataclasses.replace(self._settings, **{k: normalized[k] for k in changed_keys})
        self._dirty = True
        self._schedule_save()
        for key in changed_keys:
            self.changed.emit(key)
        return changed_keys

    def reset_to_defaults(self, keep: tuple[str, ...] = ("onboarded",)) -> None:
        """Restore defaults (keeping *keep*), emitting ``changed`` for every key that changed."""
        defaults = Settings()
        changes = {
            f: getattr(defaults, f)
            for f in _FIELD_NAMES
            if f not in keep and getattr(self._settings, f) != getattr(defaults, f)
        }
        if changes:
            self.update(**changes)

    # ------------------------------------------------------------------ persistence

    def _schedule_save(self) -> None:
        if QCoreApplication.instance() is None:
            self.flush()
        else:
            self._timer.start()

    def flush(self) -> None:
        """Write pending changes to disk now (no-op when clean)."""
        self._timer.stop()
        if not self._dirty:
            return
        payload = {"schema_version": SCHEMA_VERSION, **self._settings.to_dict()}
        try:
            _atomic_write(self._path, json.dumps(payload, indent=2, sort_keys=False) + "\n")
            self._dirty = False
        except OSError:
            log.exception("Could not save settings to %s", self._path)

    def _load(self) -> Settings:
        try:
            raw = self._path.read_bytes()
        except FileNotFoundError:
            return Settings()
        except OSError:
            log.exception("Could not read %s; using defaults", self._path)
            return Settings()
        try:
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("settings.json must contain an object")
        except ValueError:
            bad = self._path.with_name(self._path.name + ".bad")
            log.warning("settings.json is corrupt; moving it to %s and using defaults", bad.name)
            try:
                os.replace(self._path, bad)
            except OSError:
                log.exception("Could not move corrupt settings file")
            return Settings()
        return _settings_from_dict(data)
