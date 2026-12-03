"""The floating macro deck, summoned with a shortcut (Ctrl+Alt+M by default), the dock or the tray.

It opens in the middle of the screen with the pointer and never takes keyboard focus, so a macro
that presses keys or types text reaches the window you were using. Click a key to run it; the
deck closes when the macro starts. Esc, a click anywhere outside it, or the shortcut again close
it too.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from wsm.data.settings import deck_dimensions
from wsm.platform import win32
from wsm.ui import fonts
from wsm.ui.deck_grid import DeckGrid
from wsm.ui.overlays.base import OverlayWindow, screen_at
from wsm.ui.widgets.buttons import Button, IconButton
from wsm.ui.widgets.labels import Caption, Kbd, Label

if TYPE_CHECKING:
    from wsm.context import AppContext

__all__ = ["MacroDeckWindow", "key_size_for"]

log = logging.getLogger(__name__)

OUTSIDE_POLL_MS = 80


def key_size_for(cols: int, rows: int, area_w: int, area_h: int) -> int:
    """Largest key (64–96 px) that fits *cols × rows* in 80 % of the screen."""
    gap = 10
    by_w = (area_w * 0.8 - (cols - 1) * gap - 48) / cols
    by_h = (area_h * 0.8 - (rows - 1) * gap - 110) / rows
    return int(max(64, min(96, by_w, by_h)))


class MacroDeckWindow(OverlayWindow):
    """Header (title · shortcut hint · close) + the grid, or an empty state."""

    radius = 18.0

    def __init__(self, ctx: AppContext) -> None:
        pin = None
        backend = ctx.desktops.backend
        if backend is not None:
            pin = lambda hwnd: backend.set_window_pinned(hwnd, True)  # noqa: E731
        super().__init__(pin=pin, padding=18)
        self._ctx = ctx
        self._esc_id: int | None = None
        self._armed = False
        #: Is a mouse button held right now? (read-only; replaced by a stub in fake mode)
        self.mouse_probe: Callable[[], bool] = win32.mouse_button_down
        self.setAccessibleName("Macro deck")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(*self.content_margins())
        lay.setSpacing(14)
        head = QHBoxLayout()
        head.setSpacing(10)
        title = Label("Macro deck", "h2", self)
        title.setFont(fonts.font(15, 600))
        head.addWidget(title)
        head.addStretch(1)
        self.hint = Caption("Close", self)
        head.addWidget(self.hint)
        self.esc = Kbd("Esc", self)
        head.addWidget(self.esc)
        self.close_btn = IconButton("x", "Close the deck", 28, self)
        self.close_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_btn.clicked.connect(self.dismiss)
        head.addWidget(self.close_btn)
        lay.addLayout(head)

        self.grid = DeckGrid(5, 3, self)
        self.grid.key_clicked.connect(self._run)
        lay.addWidget(self.grid, 0, Qt.AlignmentFlag.AlignHCenter)

        self.empty = QWidget(self)
        el = QVBoxLayout(self.empty)
        el.setContentsMargins(24, 12, 24, 12)
        el.setSpacing(10)
        el.addWidget(Label("No macros yet", "h2", self.empty), 0, Qt.AlignmentFlag.AlignHCenter)
        el.addWidget(Caption("A macro chains steps: open apps and sites, press keys, switch desktops, change the OBS scene.", self.empty), 0, Qt.AlignmentFlag.AlignHCenter)
        make = Button("Create a macro", "primary", "plus", parent=self.empty)
        make.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        make.clicked.connect(self._open_editor)
        el.addWidget(make, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(self.empty)

        self._outside = QTimer(self)
        self._outside.setInterval(OUTSIDE_POLL_MS)
        self._outside.timeout.connect(self._check_outside)
        ctx.events.toggle_deck.connect(self.toggle)
        ctx.events.data_changed.connect(self._on_data)
        ctx.settings.changed.connect(lambda key: self.refresh() if key == "deck_size" else None)
        if ctx.macros is not None:
            ctx.macros.started.connect(self.grid.set_running)
            ctx.macros.finished.connect(lambda *_a: self.grid.set_running(None))
        self.refresh()

    # ------------------------------------------------------------------ content
    def refresh(self) -> None:
        """Re-read the macros and the deck size."""
        cols, rows = deck_dimensions(self._ctx.settings.deck_size)
        screen = screen_at(QCursor.pos())
        area = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        self.grid.set_size(cols, rows)
        self.grid.set_key_size(key_size_for(cols, rows, area.width(), area.height()))
        macros = self._ctx.repo.macros()
        self.grid.set_macros(macros)
        has = bool(macros)
        self.grid.setVisible(has)
        self.empty.setVisible(not has)
        self.adjustSize()

    def _on_data(self, kind: str) -> None:
        if kind in ("macros", "all"):
            self.refresh()

    # ------------------------------------------------------------------ show / hide
    def toggle(self) -> None:
        """Open at the pointer's screen, or close."""
        if self.isVisible():
            self.dismiss()
        else:
            self.open()

    def open(self) -> None:
        """Show centred on the screen with the pointer."""
        self.refresh()
        screen = screen_at(QCursor.pos())
        area = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        size = self.card_size()
        self.move_card_to(QPoint(area.center().x() - size.width() // 2, area.center().y() - size.height() // 2))
        self.present()
        hotkeys = self._ctx.hotkeys
        if hotkeys is not None and self._esc_id is None:
            self._esc_id = hotkeys.grab_temporary("Esc", self.dismiss)
        self.esc.setVisible(self._esc_id is not None or hotkeys is None)
        self.hint.setVisible(self.esc.isVisible())
        # Ignore the click that may still be held from opening it (tray, dock).
        self._armed = not self.mouse_probe()
        self._outside.start()

    def dismiss(self) -> None:
        """Close and release Esc."""
        self._outside.stop()
        if self._esc_id is not None and self._ctx.hotkeys is not None:
            self._ctx.hotkeys.release_temporary(self._esc_id)
        self._esc_id = None
        super().dismiss()

    def hideEvent(self, event: Any) -> None:  # noqa: N802
        self._outside.stop()
        if self._esc_id is not None and self._ctx.hotkeys is not None:
            self._ctx.hotkeys.release_temporary(self._esc_id)
            self._esc_id = None
        super().hideEvent(event)

    def _check_outside(self) -> None:
        down = self.mouse_probe()
        if not down:
            self._armed = True
            return
        if self._armed and not self.geometry().contains(QCursor.pos()):
            self.dismiss()

    # ------------------------------------------------------------------ actions
    def _run(self, macro_id: int) -> None:
        self.dismiss()
        actions = self._ctx.actions
        if actions is not None:
            # Let the deck vanish first so keys go to the user's window.
            QTimer.singleShot(60, lambda: actions.run_macro(macro_id))

    def _open_editor(self) -> None:
        self.dismiss()
        window = self._ctx.window
        if window is not None:
            window.show_main("macros")
            hook = getattr(window.page("macros"), "new_item", None)
            if callable(hook):
                hook()
