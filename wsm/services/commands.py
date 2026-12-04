"""Commands shared by the ``wsm`` command line and the running app's command server.

A command is a small dict (``{"cmd": "switch", "target": "2"}``) and the reply is one too
(``{"ok": true, "message": "Switched to 2 · Browser", ...}``). Desktop commands run against a
:class:`~wsm.services.desktops.DesktopService`, so they behave the same whether the command line
reaches the running app (which then records the switch and updates the dock at once) or works on
its own.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from wsm.core.targets import TargetError
from wsm.platform import win32
from wsm.services.desktops import DesktopError, DesktopService

if TYPE_CHECKING:
    from wsm.context import AppContext

__all__ = ["DESKTOP_COMMANDS", "APP_COMMANDS", "desktop_command", "app_command", "desktop_list"]

DESKTOP_COMMANDS = frozenset({"list", "current", "switch", "next", "prev", "back", "move-window", "pin", "new", "rename", "remove"})
APP_COMMANDS = frozenset({"macro", "workspace", "dock", "deck", "panel", "show", "ping"})


def desktop_list(desktops: DesktopService) -> list[dict[str, Any]]:
    """``[{"number": 1, "name": "Code", "current": true}, …]``."""
    cur = desktops.current()
    return [{"number": d.number, "name": d.label, "current": d.index == cur} for d in desktops.desktops()]


def _where(desktops: DesktopService, index: int) -> str:
    return f"{index + 1} · {desktops.label(index)}"


def desktop_command(
    desktops: DesktopService,
    payload: dict[str, Any],
    *,
    source: str = "cli",
    foreground: Callable[[], int | None] = win32.foreground_window,
) -> dict[str, Any]:
    """Run a desktop command; never raises (errors come back as ``{"ok": false, "error": …}``)."""
    cmd = str(payload.get("cmd", ""))
    if not desktops.available:
        return {"ok": False, "error": "Virtual desktops aren't available on this computer"}
    try:
        if cmd in ("list", "current"):
            pass
        elif cmd == "switch":
            index = desktops.switch_to(str(payload.get("target", "")), source)
            return {"ok": True, "message": f"Switched to {_where(desktops, index)}", "current": index + 1}
        elif cmd in ("next", "prev"):
            index = desktops.step(1 if cmd == "next" else -1, source)
            return {"ok": True, "message": f"Switched to {_where(desktops, index)}", "current": index + 1}
        elif cmd == "back":
            index = desktops.back(source)
            return {"ok": True, "message": f"Switched to {_where(desktops, index)}", "current": index + 1}
        elif cmd == "move-window":
            hwnd = payload.get("hwnd") or foreground()
            if not hwnd:
                return {"ok": False, "error": "There is no active window to move"}
            index = desktops.move_window(int(hwnd), str(payload.get("target", "")), follow=bool(payload.get("follow")), source=source)
            return {"ok": True, "message": f"Moved the active window to {_where(desktops, index)}"}
        elif cmd == "pin":
            hwnd = payload.get("hwnd") or foreground()
            if not hwnd:
                return {"ok": False, "error": "There is no active window to pin"}
            if payload.get("app"):
                pinned = desktops.toggle_app_pin(int(hwnd))
                return {"ok": True, "message": "Pinned the active app to all desktops" if pinned else "Unpinned the active app"}
            pinned = desktops.toggle_pin(int(hwnd))
            return {"ok": True, "message": "Pinned the active window to all desktops" if pinned else "Unpinned the active window"}
        elif cmd == "new":
            index = desktops.create(str(payload.get("name", "") or ""))
            return {"ok": True, "message": f"Created {_where(desktops, index)}", "number": index + 1}
        elif cmd == "rename":
            index = desktops.resolve(str(payload.get("target", "")))
            desktops.rename(index, str(payload.get("name", "")))
            return {"ok": True, "message": f"Renamed desktop {index + 1} to {desktops.label(index)}"}
        elif cmd == "remove":
            index = desktops.resolve(str(payload.get("target", "")))
            label = _where(desktops, index)
            desktops.remove(index)
            return {"ok": True, "message": f"Removed {label}; its windows moved next door"}
        else:
            return {"ok": False, "error": f"Unknown command {cmd!r}"}
    except (TargetError, DesktopError) as err:
        return {"ok": False, "error": str(err)}
    return {"ok": True, "desktops": desktop_list(desktops), "current": desktops.current() + 1}


def app_command(ctx: AppContext, payload: dict[str, Any]) -> dict[str, Any]:
    """The running app's command handler (desktop commands plus macros, workspaces, dock, panel)."""
    cmd = str(payload.get("cmd", ""))
    if cmd in DESKTOP_COMMANDS:
        return desktop_command(ctx.desktops, payload, source="cli")
    if cmd == "ping":
        return {"ok": True, "message": "pong"}
    if cmd == "show":
        if ctx.window is not None:
            ctx.window.show_main(payload.get("page") or None)
        return {"ok": True, "message": "Opened Workspace Manager"}
    if cmd == "dock":
        ctx.events.summon_dock.emit(True)
        return {"ok": True, "message": "Showing the dock"}
    if cmd == "deck":
        ctx.events.toggle_deck.emit()
        return {"ok": True, "message": "Toggled the macro deck"}
    if cmd == "panel":
        ctx.events.toggle_panel.emit()
        return {"ok": True, "message": "Toggled the quick panel"}
    if cmd == "macro":
        name = str(payload.get("name", "")).strip().lower()
        macro = next((m for m in ctx.repo.macros() if m.name.strip().lower() == name), None)
        if macro is None:
            return {"ok": False, "error": f"No macro is called “{payload.get('name', '')}”"}
        if ctx.actions is None or not ctx.actions.run_macro(macro.id):
            return {"ok": False, "error": f"Couldn't run “{macro.name}” right now"}
        return {"ok": True, "message": f"Running “{macro.name}”"}
    if cmd == "workspace":
        name = str(payload.get("name", ""))
        ws = ctx.repo.workspace_by_name(name)
        if ws is None:
            return {"ok": False, "error": f"No workspace is called “{name}”"}
        if ctx.workspaces is None:
            return {"ok": False, "error": "Workspaces aren't available"}
        try:
            started = ctx.workspaces.launch(ws)
        except Exception as err:  # noqa: BLE001 - WorkspaceError text is user-facing
            return {"ok": False, "error": str(err)}
        if not started:
            return {"ok": False, "error": "Another workspace is still launching"}
        return {"ok": True, "message": f"Launching “{ws.name}”"}
    return {"ok": False, "error": f"Unknown command {cmd!r}"}
