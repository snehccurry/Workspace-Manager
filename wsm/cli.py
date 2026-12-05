"""``wsm`` — Workspace Manager from the command line.

::

    wsm list                      desktops, with the current one marked
    wsm switch 2 | wsm switch code  switch by number or (part of a) name
    wsm next | wsm prev | wsm back
    wsm move-window 3 [--follow]  move the active window (your terminal, when typed by hand)
    wsm pin [--app]               pin / unpin the active window (or all of its app's) on all desktops
    wsm new [NAME] · wsm rename TARGET NAME · wsm remove TARGET --yes
    wsm macro NAME · wsm workspace NAME · wsm dock · wsm panel   (need the app running)
    wsm stats [--days 7] [--json]

When Workspace Manager is running, desktop commands go through it, so the dock updates at once
and the switch shows up in Insights as "Command line". Without it they talk to Windows directly
and still record the switch. Exit codes: 0 ok, 1 failed, 2 usage error, 3 app not running.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

from wsm import __version__

__all__ = ["main", "build_parser"]

EXIT_OK, EXIT_FAIL, EXIT_USAGE, EXIT_NO_APP = 0, 1, 2, 3


def build_parser() -> argparse.ArgumentParser:
    """The argument parser (also used to render the CLI reference)."""
    p = argparse.ArgumentParser(
        prog="wsm",
        description="Switch and manage Windows virtual desktops from the command line.",
        epilog="Targets are a desktop number (2), a name or part of one (code), or next / prev / last.",
    )
    p.add_argument("--version", action="version", version=f"Workspace Manager {__version__}")
    p.add_argument("--json", action="store_true", help="print machine-readable JSON")
    sub = p.add_subparsers(dest="command", metavar="COMMAND")
    sub.add_parser("list", help="list desktops (the current one is marked)")
    sub.add_parser("current", help="print the current desktop")
    s = sub.add_parser("switch", help="switch to a desktop")
    s.add_argument("target")
    sub.add_parser("next", help="switch to the next desktop")
    sub.add_parser("prev", help="switch to the previous desktop")
    sub.add_parser("back", help="go back to the desktop you were on before")
    m = sub.add_parser("move-window", help="move the active window to a desktop")
    m.add_argument("target")
    m.add_argument("--follow", action="store_true", help="switch to that desktop too")
    pn = sub.add_parser("pin", help="pin or unpin the active window on all desktops")
    pn.add_argument("--app", action="store_true", help="pin every window of the active app instead")
    n = sub.add_parser("new", help="create a desktop")
    n.add_argument("name", nargs="?", default="")
    r = sub.add_parser("rename", help="rename a desktop")
    r.add_argument("target")
    r.add_argument("name")
    rm = sub.add_parser("remove", help="remove a desktop (its windows move to the one next to it)")
    rm.add_argument("target")
    rm.add_argument("--yes", action="store_true", help="don't ask for confirmation")
    mc = sub.add_parser("macro", help="run a macro by name (needs the app)")
    mc.add_argument("name")
    ws = sub.add_parser("workspace", help="launch a workspace by name (needs the app)")
    ws.add_argument("name")
    sub.add_parser("dock", help="show the dock at the cursor (needs the app)")
    sub.add_parser("panel", help="open or close the quick panel (needs the app)")
    st = sub.add_parser("stats", help="usage summary from your local history")
    st.add_argument("--days", type=int, default=7, help="how many days, ending today (default 7)")
    return p


def _out(args: argparse.Namespace, reply: dict[str, Any]) -> int:
    if args.json:
        print(json.dumps(reply, ensure_ascii=False, indent=2))
        return EXIT_OK if reply.get("ok") else EXIT_FAIL
    if not reply.get("ok"):
        print(f"wsm: {reply.get('error', 'failed')}", file=sys.stderr)
        return EXIT_FAIL
    if "desktops" in reply and args.command in ("list", "current"):
        rows = reply["desktops"]
        if args.command == "current":
            cur = next((d for d in rows if d["current"]), None)
            print(f"{cur['number']}  {cur['name']}" if cur else "unknown")
            return EXIT_OK
        width = len(str(len(rows)))
        for d in rows:
            mark = "●" if d["current"] else " "
            print(f"{mark} {str(d['number']).rjust(width)}  {d['name']}")
        return EXIT_OK
    if reply.get("message"):
        print(reply["message"])
    return EXIT_OK


def _direct(payload: dict[str, Any]) -> dict[str, Any]:
    """Run a desktop command without the app: talk to the DLL and record the switch ourselves."""
    from wsm import paths
    from wsm.data.repository import Repository
    from wsm.platform.desktops import load_backend
    from wsm.services.commands import desktop_command
    from wsm.services.desktops import DesktopService

    backend, error = load_backend()
    if backend is None:
        return {"ok": False, "error": error or "Virtual desktops aren't available"}
    service = DesktopService(backend)
    try:
        repo: Repository | None = Repository(paths.db_path())
    except Exception:  # noqa: BLE001 - history is optional for the command line
        repo = None
    if repo is not None:
        tracking = _tracking_enabled()

        def record(old: int, new: int, source: str) -> None:
            if tracking:
                names = service.names()
                repo.add_switch(old if old >= 0 else None, new, names[new] if new < len(names) else "", source)

        service.current_changed.connect(record)
    try:
        return desktop_command(service, payload, source="cli")
    finally:
        if repo is not None:
            repo.close()


def _tracking_enabled() -> bool:
    from wsm import paths

    try:
        data = json.loads(paths.settings_path().read_text(encoding="utf-8"))
        return bool(data.get("tracking_enabled", True)) if isinstance(data, dict) else True
    except (OSError, ValueError):
        return True


def _stats(args: argparse.Namespace) -> int:
    from wsm import paths
    from wsm.core import analytics as an
    from wsm.core.clock import SystemClock
    from wsm.core.models import SOURCE_LABELS
    from wsm.core.timefmt import fmt_duration
    from wsm.data.repository import Repository

    days = max(1, min(366, int(args.days)))
    if not paths.db_path().exists():
        print("No history yet. Start Workspace Manager and use it for a while.")
        return EXIT_OK
    repo = Repository(paths.db_path())
    try:
        today = SystemClock().now().date()
        start = today - timedelta(days=days - 1)
        spans, switches, actions = repo.spans(start, today), repo.switches(start, today), repo.actions(start, today)
        per = _seconds_per_action()
        summary = an.summarize(spans, switches, actions, start, today, per)
        current, best = an.streaks(an.active_days(repo.spans(today - timedelta(days=400), today), repo.switches(today - timedelta(days=400), today)), today)
        desk = an.time_per_desktop(spans, start, today)
        sources = an.switches_by_source(switches, start, today)
        macros = an.top_actions(actions, "macro", start, today)
        keys = an.top_actions(actions, "hotkey", start, today)
    finally:
        repo.close()
    if args.json:
        print(
            json.dumps(
                {
                    "days": days,
                    "switches": summary.switches,
                    "tracked_seconds": round(summary.tracked_seconds),
                    "estimated_seconds_saved": round(summary.saved_seconds),
                    "seconds_per_action_assumed": per,
                    "macro_runs": summary.macro_runs,
                    "workspace_launches": summary.workspace_launches,
                    "streak_days": current,
                    "best_streak_days": best,
                    "time_per_desktop": [{"desktop": k, "seconds": round(v)} for k, v in desk],
                    "switches_by_source": [{"source": k, "count": v} for k, v in sources],
                    "top_macros": [{"name": k, "runs": v} for k, v in macros],
                    "top_shortcuts": [{"name": k, "uses": v} for k, v in keys],
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return EXIT_OK
    label = "today" if days == 1 else f"the last {days} days"
    print(f"Workspace Manager — {label}")
    print(f"  Desktop switches   {summary.switches:,}")
    print(f"  Time tracked       {fmt_duration(summary.tracked_seconds)}")
    print(f"  Time saved (est.)  {fmt_duration(summary.saved_seconds)}  (assumes {per} s per action)")
    print(f"  Streak             {current} day{'s' if current != 1 else ''} (best {best})")
    if desk:
        print("\n  Time per desktop")
        for name, secs in desk[:8]:
            print(f"    {name[:36]:<36} {fmt_duration(secs):>8}")
    if sources:
        print("\n  How you switched")
        for src, n in sources:
            print(f"    {SOURCE_LABELS.get(src, src)[:36]:<36} {n:>8,}")
    if macros:
        print("\n  Top macros")
        for name, n in macros:
            print(f"    {name[:36]:<36} {n:>8,}")
    return EXIT_OK


def _seconds_per_action() -> int:
    from wsm import paths

    try:
        data = json.loads(paths.settings_path().read_text(encoding="utf-8"))
        v = data.get("seconds_saved_per_action", 2) if isinstance(data, dict) else 2
        return v if type(v) is int and 0 <= v <= 10 else 2
    except (OSError, ValueError):
        return 2


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point of the ``wsm`` console script."""
    parser = build_parser()
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    if not args.command:
        parser.print_help()
        return EXIT_USAGE
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except (OSError, ValueError):
            pass
    if args.command == "stats":
        return _stats(args)

    from PySide6.QtCore import QCoreApplication

    from wsm.services.commands import APP_COMMANDS
    from wsm.services.single_instance import send_command

    _app = QCoreApplication.instance() or QCoreApplication([])  # noqa: F841 - sockets need it
    payload: dict[str, Any] = {"cmd": args.command}
    for key in ("target", "name", "follow", "app"):
        if hasattr(args, key):
            payload[key] = getattr(args, key)
    if args.command in ("move-window", "pin"):
        from wsm.platform import win32

        payload["hwnd"] = win32.foreground_window()
    if args.command == "remove" and not args.yes:
        if not sys.stdin.isatty():
            print("wsm: add --yes to remove a desktop", file=sys.stderr)
            return EXIT_USAGE
        answer = input(f"Remove desktop {args.target}? Its windows move to the desktop next to it. [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            return EXIT_FAIL
    reply = send_command(payload)
    if reply is None:
        if args.command in APP_COMMANDS:
            print("wsm: Workspace Manager isn't running. Start it first.", file=sys.stderr)
            return EXIT_NO_APP
        reply = _direct(payload)
    return _out(args, reply)


if __name__ == "__main__":
    sys.exit(main())
