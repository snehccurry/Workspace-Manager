"""MacroEditorSheet: name, look, steps and an optional global shortcut for one macro key."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from wsm.core.models import Macro
from wsm.data.settings import deck_dimensions
from wsm.ui.pages._kit import IconTile
from wsm.ui.pickers import ColorPicker, IconPicker
from wsm.ui.shortcut_recorder import ShortcutRecorder
from wsm.ui.step_editor import StepList
from wsm.ui.widgets.buttons import Button
from wsm.ui.widgets.checkbox import Checkbox
from wsm.ui.widgets.inputs import TextField
from wsm.ui.widgets.labels import Caption, Micro
from wsm.ui.widgets.sheet import SheetContent

if TYPE_CHECKING:
    from wsm.context import AppContext

__all__ = ["MacroEditorSheet", "step_options"]

log = logging.getLogger(__name__)


def step_options(ctx: AppContext) -> dict:
    """Choice providers for scene / workspace fields."""
    return {
        "scene": lambda: list(ctx.obs.scenes) if ctx.obs is not None else [],
        "workspace": lambda: [w.name for w in ctx.repo.workspaces()],
    }


class MacroEditorSheet(SheetContent):
    """New or existing macro. Saves to the repository and the shortcut map."""

    sheet_width = 640

    def __init__(self, ctx: AppContext, macro: Macro | None = None, *, position: int | None = None) -> None:
        super().__init__()
        self._ctx = ctx
        self._macro = macro
        self._position = position
        self._listening = False
        editing = macro is not None
        self.set_title("Edit macro" if editing else "New macro", "Steps run one after another, top to bottom.")

        head = QHBoxLayout()
        head.setSpacing(12)
        self.preview = IconTile(macro.icon if macro else "bolt", macro.color if macro else "accent", self, size=44)
        head.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignTop)
        self.name = TextField("Name, e.g. Start streaming", parent=self, text=macro.name if macro else "")
        self.name.set_max_length(40)
        head.addWidget(self.name, 1)
        self.body.addLayout(head)

        look = QVBoxLayout()
        look.setSpacing(8)
        look.addWidget(Micro("Look", self))
        self.colors = ColorPicker(macro.color if macro else "accent", self)
        look.addWidget(self.colors)
        self.icons = IconPicker(macro.icon if macro else "bolt", macro.color if macro else "accent", self, cols=15)
        look.addWidget(self.icons)
        self.colors.valueChanged.connect(self._on_look)
        self.icons.valueChanged.connect(self._on_look)
        self.body.addLayout(look)

        self.body.addSpacing(4)
        self.body.addWidget(Micro("Steps", self))
        self.steps = StepList(
            macro.steps if macro else [],
            self,
            options=step_options(ctx),
            empty_text="Add the first step: open an app or a site, press keys, switch desktop…",
        )
        self.body.addWidget(self.steps)
        self.steps_error = Caption("", self, tone="danger")
        self.steps_error.hide()
        self.body.addWidget(self.steps_error)
        self.keep_going = Checkbox(False, "Keep going when a step fails", self, checked=not macro.stop_on_error if macro else False)
        self.body.addWidget(self.keep_going)

        self.body.addSpacing(4)
        self.body.addWidget(Micro("Global shortcut", self))
        row = QHBoxLayout()
        row.setSpacing(12)
        current = ctx.settings.hotkeys.get(f"macro:{macro.id}", "") if macro else ""
        self.recorder = ShortcutRecorder(current, self, on_listen=self._on_listen)
        self.recorder.refused.connect(lambda why: self._show_shortcut_error(why))
        self.recorder.recorded.connect(lambda _t: self._show_shortcut_error(""))
        row.addWidget(self.recorder)
        self.shortcut_hint = Caption("Optional. Runs the macro from anywhere.", self)
        row.addWidget(self.shortcut_hint, 1)
        self.body.addLayout(row)

        if editing:
            delete = Button("Delete", "danger", "trash", parent=self)
            delete.clicked.connect(self._delete)
            self.footer_left.addWidget(delete)
        cancel = Button("Cancel", "ghost", parent=self)
        cancel.clicked.connect(self.close_sheet)
        save = Button("Save", "primary", parent=self)
        save.clicked.connect(self.save)
        self.add_footer_button(cancel)
        self.add_footer_button(save, primary=True)
        self.finished.connect(lambda: self._on_listen(False))

    def initial_focus_widget(self) -> QWidget | None:
        return self.name.line_edit

    def _on_look(self, *_args: object) -> None:
        self.icons.set_color(self.colors.value())
        self.preview.set_icon(self.icons.value(), self.colors.value())

    def _on_listen(self, listening: bool) -> None:
        hotkeys = self._ctx.hotkeys
        if hotkeys is None or listening == self._listening:
            return
        self._listening = listening
        (hotkeys.suspend if listening else hotkeys.resume)()

    def _show_shortcut_error(self, text: str) -> None:
        self.recorder.set_error(bool(text))
        self.shortcut_hint.setText(text or "Optional. Runs the macro from anywhere.")
        self.shortcut_hint.set_tone("danger" if text else None)

    # ------------------------------------------------------------------ save
    def save(self) -> bool:
        """Validate and save; False (with the problem shown) when something is wrong."""
        ctx = self._ctx
        name = self.name.text().strip()
        ok = True
        if not name:
            self.name.set_error("Give the macro a name")
            ok = False
        elif any(m.name.strip().lower() == name.lower() and (self._macro is None or m.id != self._macro.id) for m in ctx.repo.macros()):
            self.name.set_error("Another macro already has this name")
            ok = False
        if not self.steps.rows:
            self.steps_error.setText("Add at least one step")
            self.steps_error.show()
            ok = False
        else:
            self.steps_error.hide()
        if not self.steps.validate():
            ok = False
        shortcut = self.recorder.value()
        if shortcut and ctx.hotkeys is not None:
            binds = ctx.hotkeys.bindings()
            key = f"macro:{self._macro.id}" if self._macro else "macro:new"
            binds[key] = shortcut
            labels = ctx.hotkeys.labels()
            labels[key] = name or "This macro"
            from wsm.core import hotkeys as hk

            errors = [c for c in hk.find_conflicts(binds, labels).get(key, []) if c.level == "error"]
            if errors:
                self._show_shortcut_error(errors[0].message)
                ok = False
        if not ok:
            return False
        if self._macro is not None:
            position = self._macro.position
        elif self._position is not None:
            position = self._position
        else:
            cols, rows = deck_dimensions(ctx.settings.deck_size)
            free = ctx.repo.free_macro_position(cols * rows)
            position = free if free is not None else max((m.position for m in ctx.repo.macros()), default=-1) + 1
        macro = Macro(
            id=self._macro.id if self._macro else 0,
            name=name,
            icon=self.icons.value(),
            color=self.colors.value(),
            steps=self.steps.steps(),
            position=position,
            stop_on_error=not self.keep_going.isChecked(),
        )
        try:
            macro_id = ctx.repo.save_macro(macro)
        except Exception:  # noqa: BLE001
            log.exception("Saving the macro failed")
            ctx.toast("Couldn't save the macro", "error")
            return False
        binds = dict(ctx.settings.hotkeys)
        key = f"macro:{macro_id}"
        if shortcut:
            binds[key] = shortcut
        else:
            binds.pop(key, None)
        if binds != ctx.settings.hotkeys:
            ctx.settings.update(hotkeys=binds)
        elif ctx.hotkeys is not None:
            ctx.hotkeys.apply()
        ctx.events.data_changed.emit("macros")
        ctx.toast(f"Saved “{name}”", "success")
        self.close_sheet()
        return True

    def _delete(self) -> None:
        if self._macro is None:
            return
        ctx = self._ctx
        macro = self._macro
        ctx.repo.delete_macro(macro.id)
        binds = dict(ctx.settings.hotkeys)
        if binds.pop(f"macro:{macro.id}", None) is not None:
            ctx.settings.update(hotkeys=binds)
        elif ctx.hotkeys is not None:
            ctx.hotkeys.apply()
        ctx.events.data_changed.emit("macros")
        self.close_sheet()

        def undo() -> None:
            restored = Macro(0, macro.name, macro.icon, macro.color, macro.steps, macro.position, macro.stop_on_error)
            ctx.repo.save_macro(restored)
            ctx.events.data_changed.emit("macros")

        window = ctx.window
        if window is not None:
            window.show_toast(f"Deleted “{macro.name}”", "info", "Undo", undo, 6000)
