"""Seed realistic demo data into a Workspace Manager database.

Used for README screenshots, manual QA and UI tests::

    python tools/seed_demo.py --data-dir %TEMP%\\wsm-demo [--days 60] [--now 2026-11-18T15:40] [--seed 7]
    set WSM_DATA_DIR=%TEMP%\\wsm-demo & set WSM_BACKEND=fake & python -m wsm

or from Python::

    from tools.seed_demo import seed_demo
    seed_demo(repo, clock.now(), days=60)

The data is deterministic for a given ``seed`` and ``now``: a deck of macros, two workspaces and
*days* days of history on four named desktops (Code, Browser, Chat, Music): time on each desktop
in working-hours blocks with idle gaps, the switches between them and where they came from
(shortcuts, the dock, the mouse button, Windows itself...), shortcut uses, macro runs and
workspace launches. The habit improves over time (fewer switches through Task View, more
through the app). Nothing is created after ``now``.

Only the database is touched: no real desktop is switched, created or renamed.
"""

from __future__ import annotations

import argparse
import random
import sys
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wsm.core.models import Macro, Workspace, WorkspaceDesktop  # noqa: E402
from wsm.core.steps import new_step, validate_step  # noqa: E402

__all__ = ["seed_demo", "main", "DEMO_DESKTOPS", "DEMO_MACROS", "DEMO_SCENES", "demo_macros", "demo_workspaces"]

#: The desktops the demo assumes (give a FakeBackend these names).
DEMO_DESKTOPS: tuple[str, ...] = ("Code", "Browser", "Chat", "Music")

#: OBS scenes the demo macros use (a fake OBS can report these).
DEMO_SCENES: tuple[str, ...] = ("Starting soon", "Live", "Be right back", "Ending")

#: Share of active time per desktop index.
_TIME_WEIGHTS: tuple[int, ...] = (46, 30, 16, 8)

#: (source, weight at the start of the period, weight at the end).
_SOURCES: tuple[tuple[str, int, int], ...] = (
    ("hotkey", 26, 42),
    ("dock", 14, 22),
    ("mouse", 4, 12),
    ("external", 44, 10),
    ("macro", 3, 7),
    ("tray", 3, 2),
    ("cli", 1, 3),
    ("app", 5, 2),
)


def _step(kind: str, **values: Any) -> dict[str, Any]:
    step = new_step(kind)
    step.update(values)
    errors = validate_step(step)
    if errors:
        raise ValueError(f"demo step {step!r}: {errors}")
    return step


def demo_macros() -> list[Macro]:
    """The demo deck (positions 0-8 of a 5x3 deck; the rest stays empty)."""
    return [
        Macro(0, "Code + docs", "code", "blue", [
            _step("switch", target="Code"),
            _step("launch", path="code", args=r"C:\Projects\workspace-manager"),
            _step("url", url="https://doc.qt.io/qtforpython-6/"),
        ], position=0),
        Macro(0, "Go live", "broadcast", "red", [
            _step("obs_scene", scene="Starting soon"),
            _step("wait", ms=5000),
            _step("obs_scene", scene="Live"),
            _step("switch", target="Chat"),
        ], position=1),
        Macro(0, "Be right back", "coffee", "amber", [
            _step("obs_scene", scene="Be right back"),
            _step("keys", keys="Ctrl+Shift+M"),
        ], position=2),
        Macro(0, "Focus music", "music", "green", [
            _step("switch", target="Music"),
            _step("url", url="https://open.spotify.com/"),
            _step("switch", target="last"),
        ], position=3),
        Macro(0, "Send to Browser", "move", "violet", [
            _step("move_window", target="Browser", follow=False),
        ], position=4),
        Macro(0, "Projects", "folder", "teal", [
            _step("folder", path=r"C:\Projects"),
        ], position=5),
        Macro(0, "Pull & test", "terminal", "slate", [
            _step("command", command="git pull && python -m pytest -q", cwd=r"C:\Projects\workspace-manager", show_window=True),
        ], position=6),
        Macro(0, "Stand-up", "calendar", "pink", [
            _step("switch", target="Chat"),
            _step("url", url="https://meet.google.com/"),
        ], position=7),
        Macro(0, "Mail & calendar", "mail", "accent", [
            _step("switch", target="Browser"),
            _step("url", url="https://outlook.office.com/mail/"),
            _step("url", url="https://outlook.office.com/calendar/"),
        ], position=8),
    ]


#: Macro names in deck order (for tests and screenshots).
DEMO_MACROS: tuple[str, ...] = tuple(m.name for m in demo_macros())


def demo_workspaces() -> list[Workspace]:
    """Two filled-in workspaces."""
    return [
        Workspace(
            0,
            "Coding",
            "code",
            [
                WorkspaceDesktop("Code", [_step("launch", path="code", args=r"C:\Projects\workspace-manager"),
                                          _step("command", command="git fetch --all", cwd=r"C:\Projects\workspace-manager")]),
                WorkspaceDesktop("Browser", [_step("url", url="https://github.com/"), _step("url", url="https://doc.qt.io/qtforpython-6/")]),
                WorkspaceDesktop("Chat", [_step("launch", path="slack")]),
                WorkspaceDesktop("Music", [_step("url", url="https://open.spotify.com/")]),
            ],
            return_to=1,
            position=0,
        ),
        Workspace(
            0,
            "Streaming",
            "broadcast",
            [
                WorkspaceDesktop("Stream", [_step("launch", path=r"C:\Program Files\obs-studio\bin\64bit\obs64.exe")]),
                WorkspaceDesktop("Game", []),
                WorkspaceDesktop("Chat", [_step("url", url="https://dashboard.twitch.tv/")]),
            ],
            settle_ms=2500,
            return_to=2,
            position=1,
        ),
    ]


def _weighted(rng: random.Random, pairs: Sequence[tuple[Any, float]]) -> Any:
    total = sum(w for _v, w in pairs)
    pick = rng.uniform(0, total)
    for value, weight in pairs:
        pick -= weight
        if pick <= 0:
            return value
    return pairs[-1][0]


def _blocks(rng: random.Random, workday: bool) -> list[tuple[time, time]]:
    """Sitting-at-the-computer blocks for one day."""
    if workday:
        start = time(8 + rng.randint(0, 1), rng.choice((0, 10, 20, 30, 45)))
        lunch = time(12 + rng.randint(0, 1), rng.choice((0, 15, 30)))
        back = (datetime.combine(date.min, lunch) + timedelta(minutes=rng.randint(35, 70))).time()
        end = time(17 + rng.randint(0, 1), rng.choice((0, 15, 30, 45)))
        blocks = [(start, lunch), (back, end)]
        if rng.random() < 0.3:
            blocks.append((time(20, rng.choice((0, 20, 40))), time(21, rng.choice((10, 30, 50)))))
        return blocks
    if rng.random() < 0.45:
        return []
    start = time(rng.randint(10, 15), rng.choice((0, 20, 40)))
    end = (datetime.combine(date.min, start) + timedelta(minutes=rng.randint(40, 130))).time()
    return [(start, end)]


def seed_demo(
    repo: Any,
    now: datetime,
    *,
    days: int = 60,
    seed: int = 7,
    names: Sequence[str] = DEMO_DESKTOPS,
    with_macros: bool = True,
    with_workspaces: bool = True,
) -> dict[str, int]:
    """Fill *repo* with demo data ending at *now* (a naive local time, as stored); returns counts."""
    rng = random.Random(seed)
    counts = {"macros": 0, "workspaces": 0, "switches": 0, "spans": 0, "actions": 0}
    tz = now.tzinfo
    with repo.transaction():
        macro_ids: list[tuple[int, str]] = []
        if with_macros:
            for macro in demo_macros():
                macro_ids.append((repo.save_macro(macro), macro.name))
            counts["macros"] = len(macro_ids)
        ws_ids: list[tuple[int, str]] = []
        if with_workspaces:
            for ws in demo_workspaces():
                ws_ids.append((repo.save_workspace(ws), ws.name))
            counts["workspaces"] = len(ws_ids)

        n = len(names)
        weights = [(_i, _TIME_WEIGHTS[_i] if _i < len(_TIME_WEIGHTS) else 5) for _i in range(n)]
        first = now.date() - timedelta(days=days - 1)
        current = 0
        for offset in range(days):
            day = first + timedelta(days=offset)
            progress = offset / max(1, days - 1)
            workday = day.weekday() < 5
            # A recent unbroken run of active days, so the streak means something.
            blocks = _blocks(rng, workday or offset >= days - 9)
            if not workday and offset >= days - 9 and not blocks:
                blocks = [(time(11, 0), time(12, 10))]
            sources = [(s, a + (b - a) * progress) for s, a, b in _SOURCES]
            for bstart, bend in blocks:
                t = datetime.combine(day, bstart, tzinfo=tz)
                end = datetime.combine(day, bend, tzinfo=tz)
                if t >= now:
                    continue
                end = min(end, now)
                # Morning: sometimes launch a workspace first.
                if ws_ids and bstart.hour < 10 and workday and rng.random() < 0.25 + 0.35 * progress:
                    wid, wname = ws_ids[0] if rng.random() < 0.85 else ws_ids[1]
                    repo.add_action("workspace", f"workspace:{wid}", wname, 7, at=t)
                    counts["actions"] += 1
                while t < end:
                    minutes = rng.choice((3, 5, 8, 12, 15, 20, 25, 35, 45, 60)) if current != 3 else rng.choice((1, 2, 3))
                    stop = min(end, t + timedelta(minutes=minutes, seconds=rng.randint(0, 59)))
                    seconds = int((stop - t).total_seconds() * rng.uniform(0.72, 0.97))
                    if seconds >= 30:
                        repo.add_span(current, names[current], t, stop, seconds)
                        counts["spans"] += 1
                    t = stop
                    if t >= end:
                        break
                    target = _weighted(rng, [(i, w) for i, w in weights if i != current])
                    source = _weighted(rng, sources)
                    repo.add_switch(current, target, names[target], source, at=t)
                    counts["switches"] += 1
                    if source == "hotkey":
                        if abs(target - current) == 1 and rng.random() < 0.5:
                            key, label = ("next", "Next desktop") if target > current else ("prev", "Previous desktop")
                        elif rng.random() < 0.12:
                            key, label = "last", "Back to the last desktop"
                        else:
                            key, label = f"desktop:{target + 1}", f"Switch to desktop {target + 1}"
                        repo.add_action("hotkey", key, label, at=t)
                        counts["actions"] += 1
                    elif source == "macro" and macro_ids:
                        mid, mname = _weighted(rng, [(m, 9 - i) for i, m in enumerate(macro_ids)])
                        repo.add_action("macro", f"macro:{mid}", mname, 3, at=t)
                        counts["actions"] += 1
                    current = target
                    # Now and then a shortcut that isn't a switch.
                    if rng.random() < 0.08 + 0.06 * progress:
                        key, label = _weighted(rng, [
                            (("move_next", "Move the active window to the next desktop"), 4),
                            (("dock", "Show or hide the dock at the cursor"), 3),
                            (("deck", "Open the macro deck"), 3),
                            (("pin_window", "Pin or unpin the active window on all desktops"), 1),
                        ])
                        repo.add_action("hotkey", key, label, at=t + timedelta(seconds=rng.randint(5, 50)))
                        counts["actions"] += 1
                    t += timedelta(seconds=rng.randint(1, 4))
            # Macro runs that didn't switch desktops (Pull & test, Projects, Be right back...).
            if blocks and macro_ids:
                for _ in range(rng.randint(0, 2 + int(3 * progress))):
                    bstart, bend = rng.choice(blocks)
                    at = datetime.combine(day, bstart, tzinfo=tz) + timedelta(minutes=rng.randint(5, 50))
                    if at < now:
                        mid, mname = _weighted(rng, [(m, 9 - i) for i, m in enumerate(macro_ids)])
                        repo.add_action("macro", f"macro:{mid}", mname, rng.randint(1, 4), at=at)
                        counts["actions"] += 1
        repo.kv_set("tip_rename_dismissed", True)
    return counts


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="seed_demo.py", description="Seed demo data into a Workspace Manager data folder.")
    parser.add_argument("--data-dir", type=Path, required=True, help="data folder (created if missing; use an empty one)")
    parser.add_argument("--days", type=int, default=60)
    parser.add_argument("--now", default=None, help="ISO date-time the history ends at (default: now)")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))

    from wsm.core.clock import SystemClock
    from wsm.data.repository import Repository

    data_dir = args.data_dir.expanduser().resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.fromisoformat(args.now) if args.now else SystemClock().now()
    if now.tzinfo is not None:  # the database stores naive local times
        now = now.astimezone().replace(tzinfo=None)
    repo = Repository(data_dir / "wsm.db")
    try:
        counts = seed_demo(repo, now, days=args.days, seed=args.seed)
    finally:
        repo.close()
    print(", ".join(f"{v} {k}" for k, v in counts.items()), "->", data_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
