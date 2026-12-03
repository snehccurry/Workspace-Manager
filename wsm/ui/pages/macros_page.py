"""Macro deck page: the deck as you'll see it (click a key to edit it, an empty slot to add one,
drag a key to move it), the deck size, and a list of every macro with Run / Edit / Duplicate."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QVBoxLayout, QWidget

from wsm.core.models import Macro
from wsm.core.steps import describe_step
from wsm.data.settings import DECK_SIZES, deck_dimensions
from wsm.ui.deck_grid import DeckGrid
from wsm.ui.pages._kit import IconTile, LazyRefresh
from wsm.ui.pages.macro_editor import MacroEditorSheet
from wsm.ui.widgets.banner import InlineBanner
from wsm.ui.widgets.buttons import Button, IconButton
from wsm.ui.widgets.card import Card
from wsm.ui.widgets.empty_state import EmptyState
from wsm.ui.widgets.labels import Caption, Kbd
from wsm.ui.widgets.list_row import ListRow
from wsm.ui.widgets.menu import Menu
from wsm.ui.widgets.page import PageHeader, PageScroll
from wsm.ui.widgets.select import Select

if TYPE_CHECKING:
    from wsm.context import AppContext

__all__ = ["MacrosPage", "steps_summary"]


def steps_summary(macro: Macro, limit: int = 3) -> str:
    """"3 steps · Launch Code → Open github.com → Switch to desktop 2"."""
    n = len(macro.steps)
    parts = [describe_step(s) for s in macro.steps[:limit]]
    more = " → …" if n > limit else ""
    return f"{n} step{'s' if n != 1 else ''} · " + " → ".join(parts) + more if n else "No steps yet"


class MacrosPage(LazyRefresh, QWidget):
    """Deck editor + macro list."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = PageScroll(960, self)
        outer.addWidget(self.scroll)
        lay = self.scroll.content_layout
        self.size_select = Select([(s, s.replace("x", " × ")) for s in DECK_SIZES], ctx.settings.deck_size, min_width=96)
        self.size_select.setToolTip("Deck size (columns × rows)")
        self.size_select.valueChanged.connect(lambda v: ctx.settings.update(deck_size=v))
        new = Button("New macro", "primary", "plus")
        new.clicked.connect(self.new_item)
        self.header = PageHeader("Macro deck", [self.size_select, new], subtitle="")
        lay.addWidget(self.header)
        self.hidden_banner = InlineBanner("warning", "", icon="alert")
        self.hidden_banner.hide()
        lay.addWidget(self.hidden_banner)

        self.deck_card = Card(padding=24)
        cols, rows = deck_dimensions(ctx.settings.deck_size)
        self.grid = DeckGrid(cols, rows, edit_mode=True)
        self.grid.key_clicked.connect(self.edit_macro)
        self.grid.empty_clicked.connect(lambda pos: self.new_item(pos))
        self.grid.key_moved.connect(self._move)
        self.grid.key_context.connect(self._context_menu)
        self.deck_card.body.addWidget(self.grid, 0, Qt.AlignmentFlag.AlignHCenter)
        self.deck_hint = Caption("Click a key to edit it, an empty slot to add one. Drag a key to move it.")
        self.deck_hint.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.deck_card.body.addWidget(self.deck_hint)
        lay.addWidget(self.deck_card)

        self.list_card = Card("All macros", padding=(8, 16, 8, 8))
        self.rows_box = QVBoxLayout()
        self.rows_box.setSpacing(0)
        self.list_card.body.addLayout(self.rows_box)
        lay.addWidget(self.list_card)

        self.empty = EmptyState(
            "bolt",
            "Build your first macro",
            "A macro is one key for a whole routine: open your editor and a website, switch to the "
            "Music desktop, set the OBS scene. Run it from the deck or with its own shortcut.",
            Button("New macro", "primary", "plus"),
        )
        self.empty.findChild(Button).clicked.connect(lambda: self.new_item())  # type: ignore[union-attr]
        lay.addWidget(self.empty)

        ctx.events.data_changed.connect(lambda kind: self.mark_dirty() if kind in ("macros", "all") else None)
        ctx.settings.changed.connect(self._on_setting)
        if ctx.macros is not None:
            ctx.macros.started.connect(self.grid.set_running)
            ctx.macros.finished.connect(lambda *_a: self.grid.set_running(None))
        self.refresh()

    def _on_setting(self, key: str) -> None:
        if key == "deck_size":
            self.size_select.set_value(self._ctx.settings.deck_size)
            self.mark_dirty()
        elif key in ("hotkeys",):
            self.mark_dirty()

    # ------------------------------------------------------------------ data
    def refresh(self) -> None:
        """Re-read macros."""
        ctx = self._ctx
        cols, rows = deck_dimensions(ctx.settings.deck_size)
        self.grid.set_size(cols, rows)
        self.grid.set_key_size(84 if cols <= 5 else 72)
        macros = ctx.repo.macros()
        self.grid.set_macros(macros)
        hidden = self.grid.hidden_count(macros)
        if hidden:
            self.hidden_banner.set_text(
                f"{hidden} macro{'s' if hidden != 1 else ''} don't fit on a {cols} × {rows} deck. "
                "Make the deck bigger, or move keys into free slots."
            )
        self.hidden_banner.setVisible(bool(hidden))
        deck_key = ctx.hotkeys.bindings().get("deck", "") if ctx.hotkeys is not None else ctx.settings.hotkeys.get("deck", "")
        self.header.set_subtitle(
            f"Chain steps into one key. Open the deck anywhere with {deck_key}." if deck_key else "Chain steps into one key. Open the deck from the tray or the dock."
        )
        while self.rows_box.count():
            w = self.rows_box.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        binds = ctx.settings.hotkeys
        for i, m in enumerate(macros):
            row = ListRow(60, separator=i < len(macros) - 1, padding=(12, 8))
            row.add_leading(IconTile(m.icon, m.color, row, size=36))
            row.set_title(m.name)
            row.set_subtitle(steps_summary(m))
            key = binds.get(f"macro:{m.id}", "")
            if key:
                row.add_trailing(Kbd(key, row))
            run = Button("Run", "secondary", "play", "sm", row)
            run.clicked.connect(lambda _c=False, mid=m.id: self.run_macro(mid))
            row.add_trailing(run, hover_only=True)
            more = IconButton("more", "More", 28, row)
            more.clicked.connect(lambda _c=False, mid=m.id, b=more: self._context_menu(mid, b.mapToGlobal(QPoint(0, b.height()))))
            row.add_trailing(more, hover_only=True)
            row.clicked.connect(lambda mid=m.id: self.edit_macro(mid))
            self.rows_box.addWidget(row)
        has = bool(macros)
        self.list_card.setVisible(has)
        self.empty.setVisible(not has)
        self.deck_card.setVisible(has)

    # ------------------------------------------------------------------ actions
    def new_item(self, position: int | None = None) -> None:
        """Open the editor for a new macro (optionally at deck *position*)."""
        self._show(MacroEditorSheet(self._ctx, None, position=position))

    def edit_macro(self, macro_id: int) -> None:
        """Open the editor for *macro_id*."""
        macro = self._ctx.repo.macro(macro_id)
        if macro is not None:
            self._show(MacroEditorSheet(self._ctx, macro))

    def run_macro(self, macro_id: int) -> None:
        """Run now (the main window stays in front, so key steps go to it — say so)."""
        actions = self._ctx.actions
        if actions is None:
            return
        macro = self._ctx.repo.macro(macro_id)
        if macro is not None and any(s.get("type") in ("keys", "text", "move_window") for s in macro.steps):
            self._ctx.toast("Keys and window steps act on the active window: run this macro from the deck or its shortcut", "info")
        actions.run_macro(macro_id)

    def _move(self, macro_id: int, position: int) -> None:
        repo = self._ctx.repo
        macro = repo.macro(macro_id)
        if macro is None:
            return
        other = next((m for m in repo.macros() if m.position == position and m.id != macro_id), None)
        with repo.transaction():
            if other is not None:
                other.position = macro.position
                repo.save_macro(other)
            macro.position = position
            repo.save_macro(macro)
        self._ctx.events.data_changed.emit("macros")

    def _duplicate(self, macro_id: int) -> None:
        ctx = self._ctx
        macro = ctx.repo.macro(macro_id)
        if macro is None:
            return
        cols, rows = deck_dimensions(ctx.settings.deck_size)
        free = ctx.repo.free_macro_position(cols * rows)
        position = free if free is not None else max((m.position for m in ctx.repo.macros()), default=-1) + 1
        names = {m.name.lower() for m in ctx.repo.macros()}
        name = f"{macro.name} copy"
        n = 2
        while name.lower() in names:
            name = f"{macro.name} copy {n}"
            n += 1
        ctx.repo.save_macro(Macro(0, name[:40], macro.icon, macro.color, list(macro.steps), position, macro.stop_on_error))
        ctx.events.data_changed.emit("macros")

    def _delete(self, macro_id: int) -> None:
        ctx = self._ctx
        macro = ctx.repo.macro(macro_id)
        if macro is None:
            return
        ctx.repo.delete_macro(macro_id)
        binds = dict(ctx.settings.hotkeys)
        if binds.pop(f"macro:{macro_id}", None) is not None:
            ctx.settings.update(hotkeys=binds)
        ctx.events.data_changed.emit("macros")

        def undo() -> None:
            ctx.repo.save_macro(Macro(0, macro.name, macro.icon, macro.color, macro.steps, macro.position, macro.stop_on_error))
            ctx.events.data_changed.emit("macros")

        if ctx.window is not None:
            ctx.window.show_toast(f"Deleted “{macro.name}”", "info", "Undo", undo, 6000)

    def _context_menu(self, macro_id: int, pos: QPoint) -> None:
        menu = Menu(self, delete_on_hide=True)
        menu.add_action("Run", lambda: self.run_macro(macro_id), icon="play")
        menu.add_action("Edit…", lambda: self.edit_macro(macro_id), icon="edit")
        menu.add_action("Duplicate", lambda: self._duplicate(macro_id), icon="copy")
        menu.add_separator()
        menu.add_action("Delete", lambda: self._delete(macro_id), icon="trash", danger=True)
        menu.popup(pos)

    def _show(self, sheet: object) -> None:
        if self._ctx.window is not None:
            self._ctx.window.show_sheet(sheet)
