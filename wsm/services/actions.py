"""ActionDispatcher: one place that performs a named action, whoever asked for it.

Global shortcuts, the tray menu, the command line (through the running app) and the dock all
call :meth:`ActionDispatcher.run` with an action id (see :mod:`wsm.core.actions`) and a source,
so an action behaves the same everywhere and every switch is attributed correctly. Problems are
reported through ``notify`` (a toast, or the on-screen HUD when the window is hidden).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from wsm import log as wsm_log
from wsm.core.actions import macro_id_of
from wsm.platform import win32

if TYPE_CHECKING:
    from wsm.context import AppContext

__all__ = ["ActionDispatcher"]

log = logging.getLogger(__name__)


class ActionDispatcher:
    """Runs action ids such as ``desktop:2``, ``next``, ``move_next``, ``pin_window``, ``macro:5``."""

    def __init__(
        self,
        ctx: AppContext,
        *,
        foreground: Callable[[], int | None] = win32.foreground_window,
        notify: Callable[[str, str], None] | None = None,
    ) -> None:
        self._ctx = ctx
        self._foreground = foreground
        self._notify = notify or ctx.toast

    def notify(self, text: str, kind: str = "info") -> None:
        """Tell the user something (toast or HUD)."""
        self._notify(text, kind)

    def run(self, action: str, source: str = "hotkey") -> bool:
        """Perform *action*; False (after telling the user why) when it couldn't be done."""
        ctx = self._ctx
        desktops = ctx.desktops
        try:
            if action.startswith("desktop:"):
                number = int(action.split(":", 1)[1])
                if number > desktops.count():
                    self.notify(f"You have {desktops.count()} desktops; there's no desktop {number}", "info")
                    return False
                desktops.switch(number - 1, source)
            elif action == "next":
                desktops.step(1, source)
            elif action == "prev":
                desktops.step(-1, source)
            elif action == "last":
                desktops.back(source)
            elif action in ("move_next", "move_prev"):
                return self._move("next" if action == "move_next" else "prev", source)
            elif action == "pin_window":
                return self._pin()
            elif action == "pin_app":
                return self._pin(app=True)
            elif action == "dock":
                ctx.events.summon_dock.emit(True)
            elif action == "deck":
                ctx.events.toggle_deck.emit()
            elif action == "panel":
                ctx.events.toggle_panel.emit()
            elif (mid := macro_id_of(action)) is not None:
                return self.run_macro(mid)
            else:
                log.warning("Unknown action %r", action)
                return False
        except Exception as err:  # noqa: BLE001 - TargetError / DesktopError carry user-facing text
            self.notify(str(err) or "That didn't work", "error")
            log.info("Action %s from %s failed: %s", action, source, err)
            return False
        return True

    def _own_window(self, hwnd: int) -> bool:
        window = self._ctx.window
        try:
            return window is not None and int(window.winId()) == hwnd
        except (AttributeError, RuntimeError, TypeError):
            return False

    def _move(self, target: str, source: str) -> bool:
        hwnd = self._foreground()
        if not hwnd or not win32.is_real_window(hwnd) and not self._own_window(hwnd):
            self.notify("Click the window you want to move first", "info")
            return False
        follow = bool(self._ctx.settings.move_follows)
        index = self._ctx.desktops.move_window(hwnd, target, follow=follow, source=source)
        log.info(
            "Moved %s to desktop %d",
            wsm_log.window_label(win32.window_title(hwnd), win32.window_process_name(hwnd)),
            index + 1,
        )
        if not follow:
            self.notify(f"Moved to {self._ctx.desktops.label(index)}", "success")
        return True

    def _pin(self, *, app: bool = False) -> bool:
        hwnd = self._foreground()
        if not hwnd or not win32.is_real_window(hwnd):
            self.notify("Click the window you want to pin first", "info")
            return False
        desktops = self._ctx.desktops
        pinned = desktops.toggle_app_pin(hwnd) if app else desktops.toggle_pin(hwnd)
        what = "every window of" if app else ""
        log.info("%s %s %s", "Pinned" if pinned else "Unpinned", what, wsm_log.window_label(win32.window_title(hwnd), win32.window_process_name(hwnd)))
        if app:
            self.notify("This app's windows are on all desktops" if pinned else "Unpinned the app: its windows stay on their own desktops", "success")
        else:
            self.notify("Pinned to all desktops" if pinned else "Unpinned: only on this desktop now", "success")
        return True

    def run_macro(self, macro_id: int) -> bool:
        """Run macro *macro_id* (False when it doesn't exist or another one is running)."""
        ctx = self._ctx
        macro = ctx.repo.macro(macro_id)
        if macro is None:
            self.notify("That macro no longer exists", "error")
            return False
        if ctx.macros is None:
            return False
        if ctx.macros.running is not None:
            self.notify(f"“{ctx.macros.running.name}” is still running", "info")
            return False
        return ctx.macros.run(macro)
