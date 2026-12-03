"""First-run welcome: what's where, name your desktops, the shortcuts and the mouse button.

Three short steps; every one can be skipped. Names typed in step 2 are applied to the real
desktops when you continue (blank fields are left alone). Closing the sheet at any point marks
onboarding as done so it doesn't come back; Settings → About shows it again.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

from wsm.ui import fonts
from wsm.ui.pages._kit import NumberTile
from wsm.ui.widgets.banner import InlineBanner
from wsm.ui.widgets.buttons import Button
from wsm.ui.widgets.empty_state import IconMedallion
from wsm.ui.widgets.inputs import TextField
from wsm.ui.widgets.labels import Caption, Kbd, Label
from wsm.ui.widgets.select import Select
from wsm.ui.widgets.sheet import SheetContent

if TYPE_CHECKING:
    from wsm.context import AppContext

__all__ = ["OnboardingSheet", "STEPS"]

log = logging.getLogger(__name__)

STEPS = ("welcome", "names", "keys")

_FEATURES = (
    ("dock", "The dock", "Every desktop as a button. Drag it anywhere, or summon it under the pointer."),
    ("keyboard", "Global shortcuts", "Jump to a desktop, move the active window, open the deck — from any app."),
    ("bolt", "Macro deck", "One key for a routine: open apps and sites, press keys, switch desktops, set the OBS scene."),
    ("layers", "Workspaces", "Open everything for a kind of work on the right desktops in one click."),
)


def _wrapped(label: Caption) -> Caption:
    label.setWordWrap(True)
    return label


def _feature(icon: str, title: str, text: str, parent: QWidget) -> QWidget:
    w = QWidget(parent)
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(14)
    lay.addWidget(IconMedallion(icon, 36, w), 0, Qt.AlignmentFlag.AlignTop)
    col = QVBoxLayout()
    col.setSpacing(2)
    t = Label(title, "label", w)
    t.setFont(fonts.font(14, 600))
    col.addWidget(t)
    c = Caption(text, w)
    c.setWordWrap(True)
    col.addWidget(c)
    lay.addLayout(col, 1)
    return w


class OnboardingSheet(SheetContent):
    """Welcome → Name your desktops → Shortcuts & mouse."""

    sheet_width = 560
    dismissible = True

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self._ctx = ctx
        self._step = 0
        self.stack = QStackedWidget(self)
        self.body.addWidget(self.stack)
        self.stack.addWidget(self._welcome())
        self.stack.addWidget(self._names())
        self.stack.addWidget(self._keys())
        self.dots = Caption("", self)
        self.footer_left.addWidget(self.dots)
        self.skip = Button("Skip", "ghost", parent=self)
        self.skip.clicked.connect(self.finish)
        self.back = Button("Back", "ghost", parent=self)
        self.back.clicked.connect(lambda: self.go(self._step - 1))
        self.next = Button("Next", "primary", parent=self)
        self.next.clicked.connect(self._on_next)
        self.add_footer_button(self.skip)
        self.add_footer_button(self.back)
        self.add_footer_button(self.next, primary=True)
        self.finished.connect(self._mark_done)
        self.go(0)

    # ------------------------------------------------------------------ steps
    def _welcome(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        title = Label("Welcome to Workspace Manager", "h2", page)
        title.setFont(fonts.font(20, 600))
        lay.addWidget(title)
        lay.addWidget(_wrapped(Caption("Your Windows virtual desktops, one click or one key away.", page)))
        if self._ctx.flags.get("migrated"):
            lay.addWidget(InlineBanner("success", "Your settings from Workspace Manager 1.x were carried over.", icon="check_circle", parent=page))
        lay.addSpacing(4)
        for icon, t, text in _FEATURES:
            lay.addWidget(_feature(icon, t, text, page))
        lay.addStretch(1)
        return page

    def _names(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        title = Label("Name your desktops", "h2", page)
        title.setFont(fonts.font(20, 600))
        lay.addWidget(title)
        lay.addWidget(
            _wrapped(
                Caption(
                    "“Desktop 2” is easy to forget. Names like Code, Browser or Music show in the dock "
                    "and the tray, and the command line finds desktops by name (wsm switch music).",
                    page,
                )
            )
        )
        self.name_fields: list[tuple[int, TextField]] = []
        d = self._ctx.desktops
        if not d.available:
            lay.addWidget(InlineBanner("warning", self._ctx.backend_error or "Virtual desktops aren't available.", icon="alert", parent=page))
        else:
            suggestions = ("Code", "Browser", "Music", "Chat", "Notes", "Design", "Games", "Mail", "Docs")
            for info in d.desktops()[:9]:
                row = QHBoxLayout()
                row.setSpacing(10)
                row.addWidget(NumberTile(info.number, info.index == d.current(), page, size=32))
                field = TextField(f"e.g. {suggestions[info.index % len(suggestions)]}", parent=page, height=36, text=info.name)
                field.set_max_length(40)
                row.addWidget(field, 1)
                lay.addLayout(row)
                self.name_fields.append((info.index, field))
            if d.count() > 9:
                lay.addWidget(_wrapped(Caption(f"Rename the other {d.count() - 9} on the Desktops page.", page)))
        lay.addStretch(1)
        return page

    def _keys(self) -> QWidget:
        page = QWidget(self)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        title = Label("Shortcuts to remember", "h2", page)
        title.setFont(fonts.font(20, 600))
        lay.addWidget(title)
        lay.addWidget(_wrapped(Caption("They work in every app. Change any of them on the Shortcuts page.", page)))
        binds = self._ctx.hotkeys.bindings() if self._ctx.hotkeys is not None else dict(self._ctx.settings.hotkeys)
        rows = (
            ("Go to desktop 1, 2, 3…", " / ".join(t for t in (binds.get("desktop:1", ""), binds.get("desktop:2", "")) if t) + (" …" if binds.get("desktop:1") else "")),
            ("Next · previous desktop", " / ".join(t for t in (binds.get("next", ""), binds.get("prev", "")) if t)),
            ("Show the dock at the pointer", binds.get("dock", "")),
            ("Open the macro deck", binds.get("deck", "")),
            ("Move the active window", binds.get("move_next", "")),
        )
        for text, keys in rows:
            row = QHBoxLayout()
            row.addWidget(Label(text, "body", page), 1)
            row.addWidget(Kbd(keys or "Not set", page))
            lay.addLayout(row)
        lay.addSpacing(8)
        mrow = QHBoxLayout()
        mrow.setSpacing(10)
        mrow.addWidget(Label("Mouse button for the dock", "body", page), 1)
        from wsm.ui.pages.shortcuts_page import MOUSE_OPTIONS

        self.mouse = Select(MOUSE_OPTIONS, self._ctx.settings.mouse_button, page, min_width=220)
        self.mouse.valueChanged.connect(lambda v: self._ctx.settings.update(mouse_button=v))
        mrow.addWidget(self.mouse)
        lay.addLayout(mrow)
        lay.addStretch(1)
        return page

    # ------------------------------------------------------------------ navigation
    def step(self) -> int:
        """Index of the visible step."""
        return self._step

    def go(self, index: int) -> None:
        """Show step *index*."""
        self._step = max(0, min(len(STEPS) - 1, index))
        self.stack.setCurrentIndex(self._step)
        self.back.setVisible(self._step > 0)
        self.skip.setVisible(self._step == 0)
        self.next.setText("Done" if self._step == len(STEPS) - 1 else ("Save names" if STEPS[self._step] == "names" else "Next"))
        self.dots.setText(f"Step {self._step + 1} of {len(STEPS)}")

    def _on_next(self) -> None:
        if STEPS[self._step] == "names":
            self.apply_names()
        if self._step >= len(STEPS) - 1:
            self.finish()
        else:
            self.go(self._step + 1)

    def apply_names(self) -> int:
        """Rename desktops whose field changed; returns how many were renamed."""
        d = self._ctx.desktops
        done = 0
        names = d.names()
        for index, field in self.name_fields:
            text = field.text().strip()
            if index < len(names) and text and text != names[index]:
                try:
                    d.rename(index, text)
                    done += 1
                except Exception as err:  # noqa: BLE001 - DesktopError is user-facing
                    self._ctx.toast(str(err), "error")
                    break
        return done

    def finish(self) -> None:
        """Mark done and close."""
        self._mark_done()
        self.close_sheet()

    def _mark_done(self) -> None:
        if not self._ctx.settings.onboarded:
            self._ctx.settings.update(onboarded=True)
