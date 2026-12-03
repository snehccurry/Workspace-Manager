"""Launching a workspace: the right desktops, named, with the right things open on each.

For a workspace with desktops ``[Code, Browser, Music]`` the launcher:

1. creates desktops until there are at least three (when *Create missing desktops* is on);
2. renames desktops 1–3 to Code, Browser and Music (when *Rename desktops* is on and a name is set);
3. for each desktop that has something to open: switches to it, opens each item (an app, a
   website, a folder or a command) and waits *settle* milliseconds so new windows land there;
4. ends on the workspace's chosen desktop (or the one you started from).

Windows opens a new window on the desktop you're looking at, which is why the launcher switches
first. An app that is already running elsewhere may bring its existing window instead; that's
Windows' choice and can't be changed from outside the app.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QTimer, Signal

from wsm.core.models import Workspace, WorkspaceDesktop
from wsm.core.steps import WORKSPACE_STEP_TYPES, describe_step, new_step
from wsm.data.repository import Repository

if TYPE_CHECKING:
    from wsm.services.desktops import DesktopService
    from wsm.services.macros import StepExecutor

__all__ = ["WorkspaceLauncher", "WorkspaceError", "TEMPLATES", "template_workspace"]

log = logging.getLogger(__name__)

ITEM_GAP_MS = 250


class WorkspaceError(RuntimeError):
    """A workspace couldn't be launched; ``str(err)`` is user-facing."""


def _item(kind: str, **values: object) -> dict[str, object]:
    step = new_step(kind)
    step.update(values)
    return step


#: Starting points offered on the Workspaces page. Items are examples to edit, not guesses about
#: what is installed.
TEMPLATES: dict[str, tuple[str, list[WorkspaceDesktop]]] = {
    "Coding": (
        "code",
        [
            WorkspaceDesktop("Code", [_item("launch", path="code")]),
            WorkspaceDesktop("Docs", [_item("url", url="https://docs.python.org/3/")]),
            WorkspaceDesktop("Chat", []),
        ],
    ),
    "Streaming": (
        "broadcast",
        [
            WorkspaceDesktop("Stream", [_item("launch", path="obs64")]),
            WorkspaceDesktop("Game", []),
            WorkspaceDesktop("Chat", [_item("url", url="https://dashboard.twitch.tv/")]),
        ],
    ),
    "Study": (
        "book",
        [
            WorkspaceDesktop("Notes", [_item("launch", path="notepad")]),
            WorkspaceDesktop("Reading", [_item("url", url="https://en.wikipedia.org/")]),
            WorkspaceDesktop("Music", []),
        ],
    ),
}


def template_workspace(name: str) -> Workspace:
    """A new (unsaved) workspace from :data:`TEMPLATES`."""
    icon, desktops = TEMPLATES[name]
    return Workspace(
        id=0,
        name=name,
        icon=icon,
        desktops=[WorkspaceDesktop(d.name, [dict(i) for i in d.items]) for d in desktops],
    )


class WorkspaceLauncher(QObject):
    """Launches one workspace at a time, step by step on the event loop."""

    #: (workspace id, what is happening now)
    progress = Signal(int, str)
    #: (workspace id, ok, message)
    finished = Signal(int, bool, str)

    def __init__(
        self,
        repo: Repository,
        desktops: DesktopService,
        executor: StepExecutor,
        *,
        record: Callable[[str, str, str, int], None] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._repo = repo
        self._desktops = desktops
        self._executor = executor
        self._record = record
        self._plan: list[tuple[str, object]] = []
        self._ws: Workspace | None = None
        self._errors: list[str] = []
        self._opened = 0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._next)

    @property
    def running(self) -> Workspace | None:
        """The workspace being launched."""
        return self._ws

    def launch_by_name(self, name: str) -> None:
        """Launch the workspace called *name* (raises WorkspaceError)."""
        ws = self._repo.workspace_by_name(name)
        if ws is None:
            raise WorkspaceError(f"No workspace is called “{name}”")
        self.launch(ws)

    def plan(self, ws: Workspace) -> list[tuple[str, object]]:
        """The ordered operations for *ws* (pure apart from reading the desktop count; tested)."""
        ops: list[tuple[str, object]] = []
        count = self._desktops.count()
        need = len(ws.desktops)
        if need > count:
            if not ws.create_missing:
                raise WorkspaceError(
                    f"“{ws.name}” needs {need} desktops and you have {count}. "
                    "Turn on “Create missing desktops” or add desktops first."
                )
            ops += [("create", None)] * (need - count)
        if ws.rename_desktops:
            for i, d in enumerate(ws.desktops):
                if d.name.strip():
                    ops.append(("rename", (i, d.name.strip())))
        for i, d in enumerate(ws.desktops):
            items = [it for it in d.items if isinstance(it, dict) and it.get("type") in WORKSPACE_STEP_TYPES]
            if not items:
                continue
            ops.append(("switch", i))
            for it in items:
                ops.append(("open", it))
            ops.append(("settle", ws.settle_ms))
        if ws.return_to > 0:
            ops.append(("switch", min(ws.return_to, need) - 1 if need else 0))
        else:
            ops.append(("switch_origin", None))
        return ops

    def launch(self, ws: Workspace) -> bool:
        """Start launching *ws*; False when another launch is still running."""
        if self._ws is not None:
            return False
        self._plan = self.plan(ws)
        self._ws = ws
        self._errors = []
        self._opened = 0
        self._origin = max(0, self._desktops.current())
        log.info("Launching workspace %r (%d operations)", ws.name, len(self._plan))
        self.progress.emit(ws.id, f"Launching {ws.name}…")
        self._next()
        return True

    def _next(self) -> None:
        ws = self._ws
        if ws is None:
            return
        if not self._plan:
            self._finish()
            return
        op, arg = self._plan.pop(0)
        delay = 0
        try:
            if op == "create":
                self._desktops.create()
            elif op == "rename":
                index, name = arg  # type: ignore[misc]
                if self._desktops.names()[index] != name:
                    self._desktops.rename(index, name)
            elif op == "switch":
                self._desktops.switch(int(arg), "workspace")  # type: ignore[arg-type]
                delay = 300
            elif op == "switch_origin":
                if self._origin < self._desktops.count():
                    self._desktops.switch(self._origin, "workspace")
            elif op == "open":
                self.progress.emit(ws.id, describe_step(arg))  # type: ignore[arg-type]
                self._executor.run(arg, "workspace")  # type: ignore[arg-type]
                self._opened += 1
                delay = ITEM_GAP_MS
            elif op == "settle":
                delay = int(arg)  # type: ignore[arg-type]
        except Exception as err:  # noqa: BLE001 - keep going: one missing app shouldn't stop the rest
            msg = str(err) or type(err).__name__
            log.warning("Workspace %r: %s failed: %s", ws.name, op, msg)
            self._errors.append(msg)
        self._timer.start(delay)

    def _finish(self) -> None:
        ws = self._ws
        self._ws = None
        if ws is None:
            return
        if self._record is not None:
            self._record("workspace", f"workspace:{ws.id}", ws.name, self._opened)
        if self._errors:
            self.finished.emit(ws.id, False, f"{ws.name}: {self._errors[0]}" + (f" (+{len(self._errors) - 1} more)" if len(self._errors) > 1 else ""))
        else:
            self.finished.emit(ws.id, True, f"{ws.name} is ready")
