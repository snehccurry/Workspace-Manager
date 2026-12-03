"""Workspaces page: named sets of desktops and what opens on each, launched in one click."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from wsm.core.models import Workspace
from wsm.core.steps import describe_step
from wsm.services.workspaces import TEMPLATES, template_workspace
from wsm.ui.pages._kit import IconTile, LazyRefresh, NumberTile
from wsm.ui.pages.workspace_editor import WorkspaceEditorSheet
from wsm.ui.widgets.buttons import Button, IconButton
from wsm.ui.widgets.card import Card
from wsm.ui.widgets.empty_state import EmptyState
from wsm.ui.widgets.labels import Caption, ElidedLabel, Label, Micro
from wsm.ui.widgets.menu import Menu
from wsm.ui.widgets.page import PageHeader, PageScroll

if TYPE_CHECKING:
    from wsm.context import AppContext

__all__ = ["WorkspacesPage", "workspace_summary"]


def workspace_summary(ws: Workspace) -> str:
    """"3 desktops · 4 items"."""
    n, items = len(ws.desktops), ws.item_count()
    return f"{n} desktop{'s' if n != 1 else ''} · {items} item{'s' if items != 1 else ''}"


class _WorkspaceCard(Card):
    """Icon, name, summary, one line per desktop, Launch / Edit / ⋯."""

    def __init__(self, page: WorkspacesPage, ws: Workspace) -> None:
        super().__init__(padding=18)
        self.ws = ws
        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(IconTile(ws.icon, "accent", self, size=40))
        col = QVBoxLayout()
        col.setSpacing(2)
        title = ElidedLabel(ws.name, "h3", self)
        col.addWidget(title)
        col.addWidget(Caption(workspace_summary(ws), self))
        head.addLayout(col, 1)
        more = IconButton("more", "More", 30, self)
        more.clicked.connect(lambda: page.context_menu(ws.id, more.mapToGlobal(QPoint(0, more.height()))))
        head.addWidget(more, 0, Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(head)
        lines = QVBoxLayout()
        lines.setSpacing(6)
        for i, d in enumerate(ws.desktops[:4]):
            row = QHBoxLayout()
            row.setSpacing(8)
            row.addWidget(NumberTile(i + 1, False, self, size=20))
            what = ", ".join(describe_step(it) for it in d.items[:3]) + (" …" if len(d.items) > 3 else "")
            text = f"{d.name or f'Desktop {i + 1}'} — {what}" if what else (d.name or f"Desktop {i + 1}")
            label = ElidedLabel(text, "caption", self)
            row.addWidget(label, 1)
            lines.addLayout(row)
        if len(ws.desktops) > 4:
            lines.addWidget(Caption(f"+ {len(ws.desktops) - 4} more", self))
        self.body.addLayout(lines)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.status = Caption("", self)
        foot.addWidget(self.status, 1)
        edit = Button("Edit", "ghost", size="sm", parent=self)
        edit.clicked.connect(lambda: page.edit(ws.id))
        foot.addWidget(edit)
        self.launch = Button("Launch", "primary", "play", "sm", self)
        self.launch.clicked.connect(lambda: page.launch(ws.id))
        foot.addWidget(self.launch)
        self.body.addLayout(foot)


class WorkspacesPage(LazyRefresh, QWidget):
    """Workspace cards + templates."""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self.cards: dict[int, _WorkspaceCard] = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = PageScroll(960, self)
        outer.addWidget(self.scroll)
        lay = self.scroll.content_layout
        new = Button("New workspace", "primary", "plus")
        new.clicked.connect(self.new_item)
        lay.addWidget(
            PageHeader(
                "Workspaces",
                [new],
                subtitle="A workspace opens your apps and sites on the right desktops in one click.",
            )
        )
        self.grid_host = QWidget(self)
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(16)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1)
        lay.addWidget(self.grid_host)
        self.empty = EmptyState(
            "layers",
            "No workspaces yet",
            "Make one for each kind of work: Coding opens your editor on desktop 1 and the docs on "
            "desktop 2; Streaming opens OBS and your chat. Start from a template below.",
        )
        lay.addWidget(self.empty)

        tpl = Card(padding=20)
        tpl.body.addWidget(Micro("Start from a template", tpl))
        trow = QHBoxLayout()
        trow.setSpacing(8)
        for name, (icon, _desks) in TEMPLATES.items():
            b = Button(name, "secondary", icon, parent=tpl)
            b.clicked.connect(lambda _c=False, n=name: self.from_template(n))
            trow.addWidget(b)
        trow.addStretch(1)
        tpl.body.addLayout(trow)
        tpl.body.addWidget(Caption("Templates are examples: check the program names and sites before you save.", tpl))
        lay.addWidget(tpl)
        how = Card(padding=20)
        how.body.addWidget(Micro("How launching works", how))
        how.body.addWidget(
            Label(
                "Windows opens new windows on the desktop you're looking at, so Workspace Manager "
                "switches to each desktop in turn, opens its items, waits for them to appear and "
                "moves on. You'll see the desktops flick by; wait until it says the workspace is ready.",
                "muted",
                how,
            )
        )
        lay.addWidget(how)
        for w in how.findChildren(Label):
            w.setWordWrap(True)

        ctx.events.data_changed.connect(lambda kind: self.mark_dirty() if kind in ("workspaces", "all") else None)
        if ctx.workspaces is not None:
            ctx.workspaces.progress.connect(self._on_progress)
            ctx.workspaces.finished.connect(self._on_finished)
        self.refresh()

    # ------------------------------------------------------------------ data
    def refresh(self) -> None:
        """Rebuild the cards."""
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.cards.clear()
        spaces = self._ctx.repo.workspaces()
        for i, ws in enumerate(spaces):
            card = _WorkspaceCard(self, ws)
            self.cards[ws.id] = card
            self.grid.addWidget(card, i // 2, i % 2, Qt.AlignmentFlag.AlignTop)
        self.grid_host.setVisible(bool(spaces))
        self.empty.setVisible(not spaces)
        running = self._ctx.workspaces.running if self._ctx.workspaces is not None else None
        for card in self.cards.values():
            card.launch.setEnabled(running is None)

    def _on_progress(self, ws_id: int, text: str) -> None:
        for wid, card in self.cards.items():
            card.launch.setEnabled(False)
            if wid == ws_id:
                card.status.setText(text)

    def _on_finished(self, ws_id: int, ok: bool, message: str) -> None:
        for wid, card in self.cards.items():
            card.launch.setEnabled(True)
            if wid == ws_id:
                card.status.setText("")
        self._ctx.toast(message, "success" if ok else "warning")

    # ------------------------------------------------------------------ actions
    def new_item(self) -> None:
        """Editor for a new workspace."""
        self._show(WorkspaceEditorSheet(self._ctx, None))

    def from_template(self, name: str) -> None:
        """Editor prefilled from a template (named uniquely)."""
        ws = template_workspace(name)
        taken = {w.name.lower() for w in self._ctx.repo.workspaces()}
        n = 2
        base = ws.name
        while ws.name.lower() in taken:
            ws.name = f"{base} {n}"
            n += 1
        self._show(WorkspaceEditorSheet(self._ctx, ws))

    def edit(self, ws_id: int) -> None:
        """Editor for *ws_id*."""
        ws = self._ctx.repo.workspace(ws_id)
        if ws is not None:
            self._show(WorkspaceEditorSheet(self._ctx, ws))

    def launch(self, ws_id: int) -> None:
        """Launch *ws_id*."""
        launcher = self._ctx.workspaces
        ws = self._ctx.repo.workspace(ws_id)
        if launcher is None or ws is None:
            return
        try:
            if not launcher.launch(ws):
                self._ctx.toast("Another workspace is still launching", "info")
        except Exception as err:  # noqa: BLE001 - WorkspaceError is user-facing
            self._ctx.toast(str(err), "error")

    def context_menu(self, ws_id: int, pos: QPoint) -> None:
        """⋯ menu."""
        menu = Menu(self, delete_on_hide=True)
        menu.add_action("Launch", lambda: self.launch(ws_id), icon="play")
        menu.add_action("Edit…", lambda: self.edit(ws_id), icon="edit")
        menu.add_action("Duplicate", lambda: self._duplicate(ws_id), icon="copy")
        menu.add_separator()
        menu.add_action("Delete", lambda: self._delete(ws_id), icon="trash", danger=True)
        menu.popup(pos)

    def _duplicate(self, ws_id: int) -> None:
        ws = self._ctx.repo.workspace(ws_id)
        if ws is None:
            return
        taken = {w.name.lower() for w in self._ctx.repo.workspaces()}
        name, n = f"{ws.name} copy", 2
        while name.lower() in taken:
            name, n = f"{ws.name} copy {n}", n + 1
        ws.id, ws.name, ws.position = 0, name[:40], len(taken)
        self._ctx.repo.save_workspace(ws)
        self._ctx.events.data_changed.emit("workspaces")

    def _delete(self, ws_id: int) -> None:
        ctx = self._ctx
        ws = ctx.repo.workspace(ws_id)
        if ws is None:
            return
        ctx.repo.delete_workspace(ws_id)
        ctx.events.data_changed.emit("workspaces")

        def undo() -> None:
            ws.id = 0
            ctx.repo.save_workspace(ws)
            ctx.events.data_changed.emit("workspaces")

        if ctx.window is not None:
            ctx.window.show_toast(f"Deleted “{ws.name}”", "info", "Undo", undo, 6000)

    def _show(self, sheet: object) -> None:
        if self._ctx.window is not None:
            self._ctx.window.show_sheet(sheet)
