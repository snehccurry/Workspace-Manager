"""Plain data types shared by the data, service and UI layers (no Qt)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

__all__ = [
    "SWITCH_SOURCES",
    "SOURCE_LABELS",
    "ASSISTED_SOURCES",
    "DesktopInfo",
    "SwitchEvent",
    "Span",
    "ActionEvent",
    "Macro",
    "Workspace",
    "WorkspaceDesktop",
]

#: Where a desktop switch came from. ``external`` = Windows itself (Ctrl+Win+Arrow, Task View,
#: a touchpad gesture), noticed by polling.
SWITCH_SOURCES: tuple[str, ...] = ("dock", "hotkey", "mouse", "tray", "cli", "macro", "workspace", "app", "external")

SOURCE_LABELS: dict[str, str] = {
    "dock": "Dock",
    "hotkey": "Shortcuts",
    "mouse": "Mouse button",
    "tray": "Tray menu",
    "cli": "Command line",
    "macro": "Macros",
    "workspace": "Workspaces",
    "app": "Main window",
    "external": "Windows (Task View, Ctrl+Win+Arrow)",
}

#: Sources that count as "done with Workspace Manager" for the time-saved estimate.
ASSISTED_SOURCES: frozenset[str] = frozenset(SWITCH_SOURCES) - {"external"}


@dataclass(frozen=True)
class DesktopInfo:
    """One virtual desktop as shown in the UI: 0-based ``index`` and its raw ``name`` ("" if unnamed)."""

    index: int
    name: str

    @property
    def number(self) -> int:
        """1-based number, as Windows shows it."""
        return self.index + 1

    @property
    def label(self) -> str:
        """The name, or "Desktop N" for an unnamed desktop."""
        return self.name.strip() or f"Desktop {self.index + 1}"


@dataclass(frozen=True)
class SwitchEvent:
    """A recorded desktop switch."""

    id: int
    at: datetime
    from_index: int | None
    to_index: int
    to_name: str
    source: str


@dataclass(frozen=True)
class Span:
    """Time spent on one desktop: ``seconds`` of activity between ``started_at`` and ``ended_at``."""

    id: int
    desktop_index: int
    desktop_name: str
    started_at: datetime
    ended_at: datetime
    seconds: int


@dataclass(frozen=True)
class ActionEvent:
    """A used shortcut, macro run or workspace launch (``kind``: hotkey | macro | workspace)."""

    id: int
    at: datetime
    kind: str
    key: str
    name: str
    steps: int = 0


@dataclass
class Macro:
    """A macro deck key: a name, an icon and a colour, and the steps it runs in order."""

    id: int
    name: str
    icon: str = "bolt"
    color: str = "accent"
    steps: list[dict[str, Any]] = field(default_factory=list)
    position: int = 0
    stop_on_error: bool = True


@dataclass
class WorkspaceDesktop:
    """One desktop of a workspace: an optional name and the things to open there."""

    name: str = ""
    items: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Workspace:
    """A named set of desktops and what to open on each ("Coding", "Streaming", "Study")."""

    id: int
    name: str
    icon: str = "layers"
    desktops: list[WorkspaceDesktop] = field(default_factory=list)
    create_missing: bool = True
    rename_desktops: bool = True
    settle_ms: int = 1200
    return_to: int = 1  # 1-based desktop of the workspace to end on; 0 = where you started
    position: int = 0

    def item_count(self) -> int:
        """Number of things the workspace opens."""
        return sum(len(d.items) for d in self.desktops)
