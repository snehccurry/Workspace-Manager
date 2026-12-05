"""WorkspaceEditorSheet: which apps, sites, folders and commands open on which desktop."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from wsm.core.models import Workspace, WorkspaceDesktop
from wsm.core.steps import WORKSPACE_STEP_TYPES
from wsm.ui.pages._kit import IconTile, NumberTile
from wsm.ui.pickers import IconPicker
from wsm.ui.step_editor import StepList
from wsm.ui.widgets.buttons import Button, IconButton
from wsm.ui.widgets.card import Card
from wsm.ui.widgets.checkbox import Checkbox
from wsm.ui.widgets.inputs import Stepper, TextField
from wsm.ui.widgets.labels import Caption, Label, Micro
from wsm.ui.widgets.select import Select
from wsm.ui.widgets.sheet import SheetContent

if TYPE_CHECKING:
    from wsm.context import AppContext

__all__ = ["WorkspaceEditorSheet"]

log = logging.getLogger(__name__)

MAX_DESKTOPS = 9


class _DesktopBlock(Card):
    """Desktop N: optional name + what opens there."""

    def __init__(self, editor: WorkspaceEditorSheet, number: int, desktop: WorkspaceDesktop) -> None:
        super().__init__(padding=(14, 12, 12, 12), background="surface", radius=12.0)
        self.editor = editor
        head = QHBoxLayout()
        head.setSpacing(10)
        self.tile = NumberTile(number, True, self, size=28)
        head.addWidget(self.tile)
        self.name = TextField(f"Desktop {number} name (optional)", parent=self, height=36, text=desktop.name)
        self.name.set_max_length(40)
        head.addWidget(self.name, 1)
        self.remove = IconButton("trash", "Remove this desktop from the workspace", 28, self)
        self.remove.clicked.connect(lambda: editor.remove_block(self))
        head.addWidget(self.remove)
        self.body.addLayout(head)
        self.items = StepList(
            desktop.items,
            self,
            allowed=WORKSPACE_STEP_TYPES,
            add_text="Add app, site or folder",
            empty_text="Nothing opens here (the desktop is still created and named).",
        )
        self.body.addWidget(self.items)

    def set_number(self, number: int) -> None:
        self.tile._number = number  # noqa: SLF001
        self.tile.update()
        self.name.set_placeholder(f"Desktop {number} name (optional)")

    def desktop(self) -> WorkspaceDesktop:
        return WorkspaceDesktop(self.name.text().strip(), self.items.steps())


class WorkspaceEditorSheet(SheetContent):
    """New / existing / template workspace."""

    sheet_width = 680

    def __init__(self, ctx: AppContext, workspace: Workspace | None = None) -> None:
        super().__init__()
        self._ctx = ctx
        self._ws = workspace
        existing = workspace is not None and workspace.id != 0
        ws = workspace or Workspace(0, "", desktops=[WorkspaceDesktop()])
        self.set_title("Edit workspace" if existing else "New workspace", "Workspace Manager visits each desktop in turn and opens its items there.")
        head = QHBoxLayout()
        head.setSpacing(12)
        self.preview = IconTile(ws.icon, "accent", self, size=44)
        head.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignTop)
        self.name = TextField("Name, e.g. Coding", parent=self, text=ws.name)
        self.name.set_max_length(40)
        head.addWidget(self.name, 1)
        self.body.addLayout(head)
        self.icons = IconPicker(ws.icon if ws.icon else "layers", "accent", self, cols=15)
        self.icons.valueChanged.connect(lambda v: self.preview.set_icon(v))
        self.body.addWidget(self.icons)

        self.body.addSpacing(4)
        self.body.addWidget(Micro("Desktops", self))
        self.blocks: list[_DesktopBlock] = []
        self.blocks_box = QVBoxLayout()
        self.blocks_box.setSpacing(10)
        self.body.addLayout(self.blocks_box)
        for d in ws.desktops or [WorkspaceDesktop()]:
            self._add_block(d)
        self.add_desktop = Button("Add desktop", "secondary", "plus", "sm", self)
        self.add_desktop.clicked.connect(lambda: self._add_block(WorkspaceDesktop()))
        self.body.addWidget(self.add_desktop, 0, Qt.AlignmentFlag.AlignLeft)
        self.items_error = Caption("", self, tone="danger")
        self.items_error.hide()
        self.body.addWidget(self.items_error)

        self.body.addSpacing(4)
        self.body.addWidget(Micro("When it launches", self))
        self.create_missing = Checkbox(False, "Create desktops that don't exist yet", self, checked=ws.create_missing)
        self.rename = Checkbox(False, "Give the desktops these names", self, checked=ws.rename_desktops)
        self.body.addWidget(self.create_missing)
        self.body.addWidget(self.rename)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(Label("Finish on", "body"))
        self.return_to = Select([], None, self, min_width=180)
        row.addWidget(self.return_to)
        row.addSpacing(16)
        row.addWidget(Label("Wait per desktop", "body"))
        self.settle = Stepper(0, 10_000, 100, float(ws.settle_ms), " ms", parent=self)
        self.settle.setToolTip("Time for the apps on a desktop to open their windows before moving on")
        row.addWidget(self.settle)
        row.addStretch(1)
        self.body.addLayout(row)
        self._sync_return(ws.return_to)

        if existing:
            delete = Button("Delete", "danger", "trash", parent=self)
            delete.clicked.connect(self._delete)
            self.footer_left.addWidget(delete)
        cancel = Button("Cancel", "ghost", parent=self)
        cancel.clicked.connect(self.close_sheet)
        save = Button("Save", "primary", parent=self)
        save.clicked.connect(self.save)
        self.add_footer_button(cancel)
        self.add_footer_button(save, primary=True)

    def initial_focus_widget(self) -> QWidget | None:
        return self.name.line_edit

    # ------------------------------------------------------------------ blocks
    def _add_block(self, desktop: WorkspaceDesktop) -> None:
        if len(self.blocks) >= MAX_DESKTOPS:
            return
        block = _DesktopBlock(self, len(self.blocks) + 1, desktop)
        self.blocks.append(block)
        self.blocks_box.addWidget(block)
        self._renumber()

    def remove_block(self, block: _DesktopBlock) -> None:
        if len(self.blocks) <= 1:
            return
        self.blocks.remove(block)
        self.blocks_box.removeWidget(block)
        block.deleteLater()
        self._renumber()

    def _renumber(self) -> None:
        for i, b in enumerate(self.blocks):
            b.set_number(i + 1)
            b.remove.setEnabled(len(self.blocks) > 1)
        if hasattr(self, "add_desktop"):
            self.add_desktop.setEnabled(len(self.blocks) < MAX_DESKTOPS)
        if hasattr(self, "return_to"):
            self._sync_return(self.return_to.value())

    def _sync_return(self, value: object) -> None:
        options = [(0, "Where I started")] + [(i + 1, f"Desktop {i + 1}") for i in range(len(self.blocks))]
        v = value if isinstance(value, int) and 0 <= value <= len(self.blocks) else 1
        self.return_to.set_options(options, v)

    # ------------------------------------------------------------------ save
    def save(self) -> bool:
        """Validate and save."""
        ctx = self._ctx
        name = self.name.text().strip()
        ok = True
        if not name:
            self.name.set_error("Give the workspace a name")
            ok = False
        else:
            other = ctx.repo.workspace_by_name(name)
            if other is not None and (self._ws is None or other.id != self._ws.id):
                self.name.set_error("Another workspace already has this name")
                ok = False
        valid = all([b.items.validate() for b in self.blocks])
        ok = ok and valid
        if not any(b.items.rows for b in self.blocks):
            self.items_error.setText("Add at least one app, site, folder or command")
            self.items_error.show()
            ok = False
        else:
            self.items_error.hide()
        if not ok:
            return False
        ws = Workspace(
            id=self._ws.id if self._ws is not None else 0,
            name=name,
            icon=self.icons.value(),
            desktops=[b.desktop() for b in self.blocks],
            create_missing=self.create_missing.isChecked(),
            rename_desktops=self.rename.isChecked(),
            settle_ms=int(self.settle.value()),
            return_to=int(self.return_to.value() or 0),
            position=self._ws.position if self._ws is not None else len(ctx.repo.workspaces()),
        )
        try:
            ctx.repo.save_workspace(ws)
        except Exception:  # noqa: BLE001
            log.exception("Saving the workspace failed")
            ctx.toast("Couldn't save the workspace", "error")
            return False
        ctx.events.data_changed.emit("workspaces")
        ctx.toast(f"Saved “{name}”", "success")
        self.close_sheet()
        return True

    def _delete(self) -> None:
        ws = self._ws
        if ws is None or not ws.id:
            return
        ctx = self._ctx
        ctx.repo.delete_workspace(ws.id)
        ctx.events.data_changed.emit("workspaces")
        self.close_sheet()

        def undo() -> None:
            ws.id = 0
            ctx.repo.save_workspace(ws)
            ctx.events.data_changed.emit("workspaces")

        if ctx.window is not None:
            ctx.window.show_toast(f"Deleted “{ws.name}”", "info", "Undo", undo, 6000)
