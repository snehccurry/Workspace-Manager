"""Running macros: one step after another, on the Qt event loop.

:class:`StepExecutor` knows how to do a single step (launch, open, run, press keys, type, switch
desktop, move the active window, change the OBS scene, launch a workspace). :class:`MacroRunner`
chains them with ``QTimer`` so the UI never freezes: a 150 ms pause between steps lets new
windows appear, and a *Wait* step pauses longer. A failing step stops the macro (unless the
macro says to keep going) and the reason is shown as a toast and logged.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from PySide6.QtCore import QObject, QTimer, Signal

from wsm import log as wsm_log
from wsm.core.models import Macro
from wsm.core.steps import describe_step, normalize_url, validate_step
from wsm.platform import win32
from wsm.platform.launcher import Launcher, LaunchError

if TYPE_CHECKING:
    from wsm.services.desktops import DesktopService

__all__ = ["StepError", "Keyboard", "SystemKeyboard", "StepExecutor", "MacroRunner", "STEP_GAP_MS"]

log = logging.getLogger(__name__)

STEP_GAP_MS = 150


class StepError(RuntimeError):
    """A step failed; ``str(err)`` is user-facing."""


class Keyboard(Protocol):
    """Sends input to the active window."""

    def send_hotkey(self, text: str) -> bool:
        """Press a shortcut."""
        ...

    def type_text(self, text: str) -> bool:
        """Type text."""
        ...


class SystemKeyboard:
    """The real keyboard (SendInput)."""

    def send_hotkey(self, text: str) -> bool:
        return win32.send_hotkey(text)

    def type_text(self, text: str) -> bool:
        return win32.type_text(text)


@dataclass
class StepExecutor:
    """Performs single steps. Optional collaborators (OBS, workspaces) may be None."""

    desktops: DesktopService
    launcher: Launcher
    keyboard: Keyboard
    foreground: Callable[[], int | None] = win32.foreground_window
    obs: Any = None
    workspaces: Any = None
    move_follows: bool = True

    def run(self, step: dict[str, Any], source: str = "macro") -> int:
        """Do *step* now. Returns extra milliseconds to wait before the next step."""
        problems = validate_step(step)
        if problems:
            raise StepError(problems[0])
        kind = step["type"]
        try:
            if kind == "launch":
                self.launcher.launch(step["path"], step.get("args", "") or "")
            elif kind == "url":
                self.launcher.open_url(normalize_url(step["url"]))
            elif kind == "folder":
                self.launcher.open_folder(step["path"])
            elif kind == "command":
                self.launcher.run_command(step["command"], step.get("cwd", "") or "", bool(step.get("show_window", False)))
            elif kind == "keys":
                if not self.keyboard.send_hotkey(step["keys"]):
                    raise StepError(f"Couldn't press {step['keys']}")
            elif kind == "text":
                if not self.keyboard.type_text(step["text"]):
                    raise StepError("Couldn't type the text")
            elif kind == "switch":
                self.desktops.switch_to(step["target"], source)
            elif kind == "move_window":
                hwnd = self.foreground()
                if not hwnd:
                    raise StepError("There is no active window to move")
                follow = bool(step.get("follow", self.move_follows))
                index = self.desktops.move_window(hwnd, step["target"], follow=follow, source=source)
                log.info("Moved %s to desktop %s", wsm_log.window_label(win32.window_title(hwnd), win32.window_process_name(hwnd)), index + 1)
            elif kind == "obs_scene":
                if self.obs is None:
                    raise StepError("OBS isn't set up (Settings → OBS)")
                self.obs.set_scene(step["scene"])
            elif kind == "workspace":
                if self.workspaces is None:
                    raise StepError("Workspaces aren't available")
                self.workspaces.launch_by_name(step["name"])
            elif kind == "wait":
                return int(step["ms"])
        except StepError:
            raise
        except LaunchError as err:
            raise StepError(str(err)) from err
        except Exception as err:  # noqa: BLE001 - TargetError, DesktopError, OBS errors…
            raise StepError(str(err) or type(err).__name__) from err
        return 0


class MacroRunner(QObject):
    """Runs one macro at a time; a second request while one is running is refused."""

    #: macro id
    started = Signal(int)
    #: (macro id, ok, message)
    finished = Signal(int, bool, str)

    def __init__(
        self,
        executor: StepExecutor,
        *,
        record: Callable[[str, str, str, int], None] | None = None,
        gap_ms: int = STEP_GAP_MS,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.executor = executor
        self._record = record
        self._gap = gap_ms
        self._macro: Macro | None = None
        self._index = 0
        self._done = 0
        self._errors: list[str] = []
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._next)

    @property
    def running(self) -> Macro | None:
        """The macro being run."""
        return self._macro

    def run(self, macro: Macro) -> bool:
        """Start *macro*; False when another macro is still running or it has no steps."""
        if self._macro is not None:
            return False
        if not macro.steps:
            self.finished.emit(macro.id, False, f"“{macro.name}” has no steps yet")
            return False
        self._macro = macro
        self._index = 0
        self._done = 0
        self._errors = []
        log.info("Running macro %r (%d steps)", macro.name, len(macro.steps))
        self.started.emit(macro.id)
        self._next()
        return True

    def _next(self) -> None:
        macro = self._macro
        if macro is None:
            return
        if self._index >= len(macro.steps):
            self._finish()
            return
        step = macro.steps[self._index]
        self._index += 1
        try:
            extra = self.executor.run(step, "macro")
            self._done += 1
        except StepError as err:
            msg = f"Step {self._index} ({describe_step(step)}): {err}"
            log.warning("Macro %r: %s", macro.name, msg)
            self._errors.append(msg)
            if macro.stop_on_error:
                self._finish()
                return
            extra = 0
        self._timer.start(self._gap + max(0, extra))

    def _finish(self) -> None:
        macro = self._macro
        self._macro = None
        self._timer.stop()
        if macro is None:
            return
        if self._record is not None and self._done:
            self._record("macro", f"macro:{macro.id}", macro.name, self._done)
        ok = not self._errors
        message = self._errors[0] if self._errors else f"Ran “{macro.name}”"
        self.finished.emit(macro.id, ok, message)

    def cancel(self) -> None:
        """Stop the running macro after the current step."""
        if self._macro is not None:
            self._errors.append("Stopped")
            self._finish()
