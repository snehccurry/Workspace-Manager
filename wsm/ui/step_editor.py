"""StepList: the editable list of steps used by the macro editor and the workspace editor.

Every step type in :data:`wsm.core.steps.STEP_TYPES` declares its fields; this module builds an
editor for each field kind (text, program path with Browse…, folder with Browse…, web address,
keys, desktop, OBS scene, workspace, milliseconds, on/off), lets you reorder and remove steps,
and validates them before saving.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFileDialog, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from wsm.core.steps import STEP_ORDER, STEP_TYPES, Field, clean_step, new_step, validate_step
from wsm.ui import fonts, icons, theme
from wsm.ui.widgets.buttons import Button, IconButton
from wsm.ui.widgets.card import Card
from wsm.ui.widgets.inputs import Stepper, TextField
from wsm.ui.widgets.labels import Caption, Label
from wsm.ui.widgets.menu import Menu
from wsm.ui.widgets.select import Select
from wsm.ui.widgets.toggle import Toggle

__all__ = ["StepList", "StepRow"]


class _FieldEditor:
    """Wraps one editor widget with ``value()`` / ``set_value()``."""

    def __init__(self, widget: QWidget, get: Callable[[], Any], put: Callable[[Any], None]) -> None:
        self.widget = widget
        self.get = get
        self.put = put


def _browse(parent: QWidget, field: TextField, folder: bool) -> None:
    if folder:
        path = QFileDialog.getExistingDirectory(parent, "Choose a folder", field.text() or "")
    else:
        path, _ = QFileDialog.getOpenFileName(parent, "Choose a program", "", "Programs (*.exe *.bat *.cmd *.lnk);;All files (*)")
    if path:
        field.set_text(path.replace("/", "\\"))


def _editor_for(f: Field, parent: QWidget, options: dict[str, Callable[[], list[str]]], changed: Callable[[], None]) -> _FieldEditor:
    if f.kind == "bool":
        t = Toggle(bool(f.default), parent, accessible_name=f.label)
        t.toggled.connect(lambda _v: changed())
        return _FieldEditor(t, t.isChecked, lambda v: t.setChecked(bool(v)))
    if f.kind == "ms":
        s = Stepper(0, 60_000, 100, float(f.default or 0), " ms", parent=parent)
        s.valueChanged.connect(lambda _v: changed())
        return _FieldEditor(s, lambda: int(s.value()), lambda v: s.set_value(float(v or 0)))
    provider = options.get(f.kind)
    choices = provider() if provider is not None else []
    if f.kind in ("scene", "workspace") and choices:
        sel = Select([(c, c) for c in choices], None, parent, placeholder="Choose…", min_width=220)
        sel.valueChanged.connect(lambda _v: changed())

        def put(v: Any) -> None:
            v = str(v or "")
            if v and v not in [o[0] for o in sel.options()]:
                sel.set_options([*sel.options(), (v, v)], v)
            else:
                sel.set_value(v or None)

        return _FieldEditor(sel, lambda: str(sel.value() or ""), put)
    tf = TextField(f.placeholder, parent=parent, height=36)
    tf.textChanged.connect(lambda _t: changed())
    if f.kind in ("path", "folder"):
        browse = IconButton("folder", "Browse…", 28, tf)
        browse.clicked.connect(lambda: _browse(parent, tf, f.kind == "folder"))
        tf.set_trailing_widget(browse)
    return _FieldEditor(tf, tf.text, lambda v: tf.set_text(str(v or "")))


class StepRow(Card):
    """One step: header (n · icon · type · ↑ ↓ ×), its fields and an error line."""

    changed = Signal()
    move_requested = Signal(object, int)
    remove_requested = Signal(object)

    def __init__(self, step: dict[str, Any], options: dict[str, Callable[[], list[str]]], parent: QWidget | None = None) -> None:
        super().__init__(padding=(14, 10, 10, 12), parent=parent, background="surface_alt", radius=10.0)
        self.kind = step["type"]
        st = STEP_TYPES[self.kind]
        head = QHBoxLayout()
        head.setSpacing(8)
        self.number = Label("1", "caption")
        self.number.setFont(fonts.font(12, 700, tabular=True))
        self.number.setFixedWidth(16)
        head.addWidget(self.number)
        icon = QLabel(self)
        icon.setPixmap(icons.pixmap(st.icon, 16, theme.palette().accent, self.devicePixelRatioF()))
        head.addWidget(icon)
        title = Label(st.label, "label")
        title.setFont(fonts.font(13, 600))
        head.addWidget(title, 1)
        self.up = IconButton("chevron_up", "Move up", 26, self)
        self.up.clicked.connect(lambda: self.move_requested.emit(self, -1))
        self.down = IconButton("chevron_down", "Move down", 26, self)
        self.down.clicked.connect(lambda: self.move_requested.emit(self, 1))
        remove = IconButton("x", "Remove this step", 26, self)
        remove.clicked.connect(lambda: self.remove_requested.emit(self))
        for b in (self.up, self.down, remove):
            head.addWidget(b)
        self.body.addLayout(head)
        self.body.setSpacing(8)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        self.editors: dict[str, _FieldEditor] = {}
        for row, f in enumerate(st.fields):
            label = Caption(f.label + ("" if f.required or f.kind in ("bool", "ms") else " (optional)"), self)
            grid.addWidget(label, row, 0, Qt.AlignmentFlag.AlignVCenter)
            ed = _editor_for(f, self, options, self.changed.emit)
            ed.put(step.get(f.key, f.default))
            self.editors[f.key] = ed
            align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter if f.kind in ("bool", "ms", "scene", "workspace") else Qt.AlignmentFlag.AlignVCenter
            grid.addWidget(ed.widget, row, 1, align)
        self.body.addLayout(grid)
        self.error = Caption("", self, tone="danger")
        self.error.hide()
        self.body.addWidget(self.error)

    def step(self) -> dict[str, Any]:
        """The step as edited (not cleaned)."""
        out: dict[str, Any] = {"type": self.kind}
        for key, ed in self.editors.items():
            out[key] = ed.get()
        return out

    def set_error(self, text: str) -> None:
        """Show (or clear) the problem line."""
        self.error.setText(text)
        self.error.setVisible(bool(text))


class StepList(QWidget):
    """Rows + an "Add step" button. ``allowed`` limits the step types offered."""

    changed = Signal()

    def __init__(
        self,
        steps: Sequence[dict[str, Any]] = (),
        parent: QWidget | None = None,
        *,
        allowed: Sequence[str] = STEP_ORDER,
        options: dict[str, Callable[[], list[str]]] | None = None,
        add_text: str = "Add step",
        empty_text: str = "No steps yet.",
    ) -> None:
        super().__init__(parent)
        self._allowed = [k for k in allowed if k in STEP_TYPES]
        self._options = options or {}
        self.rows: list[StepRow] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self._rows_box = QVBoxLayout()
        self._rows_box.setSpacing(8)
        lay.addLayout(self._rows_box)
        self.empty = Caption(empty_text, self)
        lay.addWidget(self.empty)
        self.add_btn = Button(add_text, "secondary", "plus", "sm", self)
        self.add_btn.clicked.connect(self._open_add_menu)
        lay.addWidget(self.add_btn, 0, Qt.AlignmentFlag.AlignLeft)
        for s in steps:
            if s.get("type") in STEP_TYPES:
                self._append(dict(s))
        self._renumber()

    def _open_add_menu(self) -> None:
        menu = Menu(self, delete_on_hide=True)
        for kind in self._allowed:
            st = STEP_TYPES[kind]
            menu.add_action(st.label, lambda k=kind: self.add_step(k), icon=st.icon)
        menu.popup_below(self.add_btn)

    def add_step(self, kind: str) -> StepRow:
        """Append a fresh step of *kind*."""
        row = self._append(new_step(kind))
        self._renumber()
        self.changed.emit()
        first = next(iter(row.editors.values()), None)
        if first is not None:
            first.widget.setFocus(Qt.FocusReason.OtherFocusReason)
        return row

    def _append(self, step: dict[str, Any]) -> StepRow:
        row = StepRow(step, self._options, self)
        row.changed.connect(self.changed.emit)
        row.move_requested.connect(self._move)
        row.remove_requested.connect(self._remove)
        self.rows.append(row)
        self._rows_box.addWidget(row)
        return row

    def _move(self, row: StepRow, delta: int) -> None:
        i = self.rows.index(row)
        j = i + delta
        if not 0 <= j < len(self.rows):
            return
        self.rows[i], self.rows[j] = self.rows[j], self.rows[i]
        self._rows_box.removeWidget(row)
        self._rows_box.insertWidget(j, row)
        self._renumber()
        self.changed.emit()

    def _remove(self, row: StepRow) -> None:
        self.rows.remove(row)
        self._rows_box.removeWidget(row)
        row.deleteLater()
        self._renumber()
        self.changed.emit()

    def _renumber(self) -> None:
        for i, row in enumerate(self.rows):
            row.number.setText(str(i + 1))
            row.up.setEnabled(i > 0)
            row.down.setEnabled(i < len(self.rows) - 1)
        self.empty.setVisible(not self.rows)

    def raw_steps(self) -> list[dict[str, Any]]:
        """Steps as edited."""
        return [r.step() for r in self.rows]

    def validate(self) -> bool:
        """Show each row's first problem; True when all are fine."""
        ok = True
        for row in self.rows:
            problems = validate_step(row.step())
            row.set_error(problems[0] if problems else "")
            ok = ok and not problems
        return ok

    def steps(self) -> list[dict[str, Any]]:
        """Cleaned steps (call :meth:`validate` first)."""
        return [clean_step(r.step()) for r in self.rows]
