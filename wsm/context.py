"""Application context and the app-wide event bus.

Everything a feature needs is reachable from one :class:`AppContext` (``ctx``): the clock, the
repository, settings, theme, the desktop service and the feature services (filled in by
``app.start_services``). Services talk to the window only through ``ctx.window`` (anything with
``show_main`` / ``show_toast`` / ``show_sheet``), so tests can use :class:`FakeWindow`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, Signal

if TYPE_CHECKING:
    from wsm.core.clock import Clock
    from wsm.data.repository import Repository
    from wsm.data.settings import SettingsStore
    from wsm.platform.launcher import Launcher
    from wsm.platform.native_input import InputBackend
    from wsm.services.actions import ActionDispatcher
    from wsm.services.desktops import DesktopService
    from wsm.services.hotkeys import HotkeyService
    from wsm.services.macros import MacroRunner
    from wsm.services.obs import ObsService
    from wsm.services.quick import QuickControls
    from wsm.services.tracker import UsageTracker
    from wsm.services.workspaces import WorkspaceLauncher
    from wsm.ui.theme import ThemeManager

__all__ = ["DATA_KINDS", "AppEvents", "AppContext", "FakeWindow"]

log = logging.getLogger(__name__)

#: Values carried by :attr:`AppEvents.data_changed`.
DATA_KINDS: tuple[str, ...] = ("history", "macros", "workspaces", "settings", "desktops", "all")


class AppEvents(QObject):
    """App-wide signal bus. Receivers mark themselves dirty and refresh when visible."""

    #: "history" | "macros" | "workspaces" | "settings" | "desktops" | "all"
    data_changed = Signal(str)
    #: Page key the main window should switch to.
    navigate = Signal(str)
    #: Simple toast: (text, kind).
    toast = Signal(str, str)
    #: Show the dock at the cursor (True) or toggle it (False).
    summon_dock = Signal(bool)
    #: Open (or close) the macro deck.
    toggle_deck = Signal()
    #: Open (or close) the quick panel beside the dock.
    toggle_panel = Signal()


@dataclass
class AppContext:
    """Shared services. Built by ``app.create_context``; feature services are filled in later."""

    app: Any
    clock: Clock
    repo: Repository
    settings: SettingsStore
    theme: ThemeManager
    events: AppEvents
    desktops: DesktopService
    launcher: Launcher
    input: InputBackend
    data_dir: Path
    tray_available: bool = True
    backend_error: str | None = None
    window: Any = None
    tray: Any = None
    dock: Any = None
    deck: Any = None
    panel: Any = None
    hud: Any = None
    tracker: UsageTracker | None = None
    hotkeys: HotkeyService | None = None
    macros: MacroRunner | None = None
    workspaces: WorkspaceLauncher | None = None
    obs: ObsService | None = None
    actions: ActionDispatcher | None = None
    quick: QuickControls | None = None
    flags: dict[str, Any] = field(default_factory=dict)

    def today(self) -> date:
        """Today's calendar date from the injected clock."""
        return self.clock.now().date()

    def toast(self, text: str, kind: str = "info") -> None:
        """Show a toast in the main window when it's visible (otherwise just log it)."""
        log.info("toast (%s): %s", kind, text)
        self.events.toast.emit(text, kind)


class FakeWindow:
    """Records what services asked of the main window (tests)."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.visible = False

    def show_main(self, page: str | None = None, *, activate: bool = True) -> None:
        self.visible = True
        self.calls.append(("show_main", page, activate))

    def hide_main(self) -> None:
        self.visible = False
        self.calls.append(("hide_main",))

    def is_main_visible(self) -> bool:
        return self.visible

    def show_toast(
        self,
        text: str,
        kind: str = "info",
        action_text: str | None = None,
        on_action: Callable[[], object] | None = None,
        duration_ms: int = 4000,
    ) -> int:
        self.calls.append(("toast", text, kind))
        return 0

    def show_sheet(self, content: Any) -> None:
        self.calls.append(("sheet", type(content).__name__))
