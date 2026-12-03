"""HotkeyService: turns the shortcut settings into registered global hotkeys.

On every change of the shortcut map, the macros or *Global shortcuts* it re-registers
everything and keeps a status per action for the Shortcuts page:

==============  ==============================================================
``ok``          registered and working
``unbound``     no shortcut set
``invalid``     the stored text isn't a shortcut
``reserved``    Windows owns it (Win+Tab, Ctrl+Win+Right, …) — not registered
``duplicate``   another action already has it — only the first one is registered
``in_use``      another program registered it first
``off``         global shortcuts are turned off
==============  ==============================================================

It also watches the mouse button that summons the dock, and can suspend everything while the
shortcut recorder listens for keys (otherwise pressing an existing shortcut would trigger it).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Signal

from wsm.core import hotkeys
from wsm.core.actions import FIXED_ACTIONS, action_label, effective_bindings, macro_id_of
from wsm.platform.native_input import InputBackend

__all__ = ["HotkeyService", "STATUS_TEXT"]

log = logging.getLogger(__name__)

STATUS_TEXT = {
    "ok": "",
    "unbound": "Not set",
    "invalid": "Not a valid shortcut",
    "reserved": "Windows uses this shortcut",
    "duplicate": "Another action already uses it",
    "in_use": "Taken by another app",
    "off": "Global shortcuts are off",
}

_TEMP_BASE = 0xB000


class HotkeyService(QObject):
    """Registers the configured global shortcuts and dispatches them."""

    statuses_changed = Signal()
    #: (action id) — after the action ran
    triggered = Signal(str)

    def __init__(
        self,
        settings: Any,
        repo: Any,
        backend: InputBackend,
        run_action: Callable[[str, str], bool],
        *,
        record: Callable[[str, str, str, int], None] | None = None,
        on_mouse: Callable[[str], None] | None = None,
        altgr_probe: Callable[[], bool] = lambda: False,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings
        self._repo = repo
        self._backend = backend
        self._run = run_action
        self._record = record
        self._on_mouse = on_mouse
        self._altgr = altgr_probe
        self._ids: dict[int, str] = {}
        self._status: dict[str, tuple[str, str]] = {}
        self._suspended = 0
        self._temp: dict[int, Callable[[], None]] = {}
        backend.hotkey_pressed.connect(self._on_pressed)
        backend.mouse_button.connect(self._on_mouse_button)
        settings.changed.connect(self._on_setting)

    # ------------------------------------------------------------------ bindings
    def macro_names(self) -> dict[int, str]:
        """``{macro id: name}`` for labels."""
        return {m.id: m.name for m in self._repo.macros()}

    def bindings(self) -> dict[str, str]:
        """Effective ``{action: shortcut}`` for fixed actions and existing macros."""
        stored = dict(self._settings.hotkeys)
        macro_ids = set(self.macro_names())
        out = {a: t for a, t in effective_bindings(stored).items() if macro_id_of(a) is None}
        for a, t in stored.items():
            mid = macro_id_of(a)
            if mid is not None and mid in macro_ids:
                out[a] = t
        return out

    def labels(self) -> dict[str, str]:
        """Human labels for every bound action."""
        names = self.macro_names()
        out = {a: action_label(a, names) for a, _ in FIXED_ACTIONS}
        for mid in names:
            out[f"macro:{mid}"] = action_label(f"macro:{mid}", names)
        return out

    def conflicts(self, bindings: dict[str, str] | None = None) -> dict[str, list[hotkeys.Conflict]]:
        """Conflicts for *bindings* (default: the effective ones)."""
        return hotkeys.find_conflicts(bindings or self.bindings(), self.labels(), altgr_layout=self._altgr())

    def status(self, action: str) -> tuple[str, str]:
        """``(status key, message)`` for *action*."""
        known = self._status.get(action)
        if known is not None:
            return known
        if self.bindings().get(action):
            return ("off", "")  # bound, not registered (yet)
        return ("unbound", STATUS_TEXT["unbound"])

    def statuses(self) -> dict[str, tuple[str, str]]:
        """Every known status."""
        return dict(self._status)

    # ------------------------------------------------------------------ registration
    def apply(self) -> None:
        """Re-register everything from the current settings and macros."""
        for hid in list(self._ids):
            self._backend.unregister_hotkey(hid)
        self._ids.clear()
        self._status.clear()
        binds = self.bindings()
        enabled = bool(self._settings.hotkeys_enabled) and self._suspended == 0
        conflicts = self.conflicts(binds)
        taken: dict[str, str] = {}
        order = [a for a, _ in FIXED_ACTIONS] + sorted(a for a in binds if macro_id_of(a) is not None)
        next_id = 1
        for action in order:
            text = binds.get(action, "")
            if not text:
                self._status[action] = ("unbound", STATUS_TEXT["unbound"])
                continue
            try:
                hk = hotkeys.parse(text)
            except hotkeys.HotkeyError:
                self._status[action] = ("invalid", STATUS_TEXT["invalid"])
                continue
            problems = conflicts.get(action, [])
            reserved = next((p for p in problems if p.kind == "reserved"), None)
            if reserved is not None:
                self._status[action] = ("reserved", reserved.message)
                continue
            if hk.text() in taken:
                self._status[action] = ("duplicate", f"Also set for {self.labels().get(taken[hk.text()], taken[hk.text()])}")
                continue
            taken[hk.text()] = action
            if not enabled:
                self._status[action] = ("off", STATUS_TEXT["off"])
                continue
            hid = next_id
            next_id += 1
            if self._backend.register_hotkey(hid, hk):
                self._ids[hid] = action
                warning = next((p.message for p in problems if p.level == "warning"), "")
                self._status[action] = ("ok", warning)
            else:
                self._status[action] = ("in_use", STATUS_TEXT["in_use"])
        if self._suspended == 0:
            self._backend.set_mouse_button(self._settings.mouse_button)
        log.info("Global shortcuts: %d registered", len(self._ids))
        self.statuses_changed.emit()

    def _on_setting(self, key: str) -> None:
        if key in ("hotkeys", "hotkeys_enabled", "mouse_button"):
            self.apply()

    def suspend(self) -> None:
        """Release every shortcut (while the recorder listens). Calls nest."""
        self._suspended += 1
        if self._suspended == 1:
            for hid in list(self._ids):
                self._backend.unregister_hotkey(hid)
            self._ids.clear()

    def resume(self) -> None:
        """Undo one :meth:`suspend`."""
        if self._suspended == 0:
            return
        self._suspended -= 1
        if self._suspended == 0:
            self.apply()

    def shutdown(self) -> None:
        """Release everything (quit)."""
        for hid in list(self._ids) + list(self._temp):
            self._backend.unregister_hotkey(hid)
        self._ids.clear()
        self._temp.clear()
        self._backend.set_mouse_button("off")

    # ------------------------------------------------------------------ temporary
    def grab_temporary(self, text: str, callback: Callable[[], None]) -> int | None:
        """Register *text* until :meth:`release_temporary` (e.g. Esc while the deck is open)."""
        hid = _TEMP_BASE + len(self._temp) + 1
        while hid in self._temp:
            hid += 1
        try:
            hk = hotkeys.parse(text)
        except hotkeys.HotkeyError:
            # Temporary grabs may be a bare key (Esc while the deck is open).
            hk = hotkeys.Hotkey(frozenset(), hotkeys._canonical_key(text))  # noqa: SLF001
        if self._backend.register_hotkey(hid, hk):
            self._temp[hid] = callback
            return hid
        return None

    def release_temporary(self, hid: int | None) -> None:
        """Release a temporary shortcut."""
        if hid is not None and self._temp.pop(hid, None) is not None:
            self._backend.unregister_hotkey(hid)

    # ------------------------------------------------------------------ events
    def _on_pressed(self, hid: int) -> None:
        temp = self._temp.get(hid)
        if temp is not None:
            temp()
            return
        action = self._ids.get(hid)
        if action is None:
            return
        ok = self._run(action, "hotkey")
        if ok and self._record is not None:
            self._record("hotkey", action, self.labels().get(action, action), 0)
        self.triggered.emit(action)

    def _on_mouse_button(self, button: str) -> None:
        if self._on_mouse is not None:
            self._on_mouse(button)
