"""ShortcutsSheet — the keys that work inside the Workspace Manager window.

Opened with ``?`` / ``Ctrl+/``. The global shortcuts (that work everywhere) live on the
Shortcuts page, where they can be changed; this sheet lists the in-window keys and points there.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from wsm.ui import fonts
from wsm.ui.widgets.buttons import Button
from wsm.ui.widgets.labels import Caption, Kbd, Label, Micro
from wsm.ui.widgets.sheet import SheetContent

__all__ = ["ShortcutsSheet", "SHORTCUT_GROUPS", "display_keys"]

#: (group title, ((description, keys), ...)).
SHORTCUT_GROUPS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    (
        "Pages",
        (
            ("Desktops", "Ctrl+1"),
            ("Macro deck", "Ctrl+2"),
            ("Workspaces", "Ctrl+3"),
            ("Shortcuts", "Ctrl+4"),
            ("Insights", "Ctrl+5"),
            ("Settings", "Ctrl+6"),
        ),
    ),
    (
        "Window",
        (
            ("New desktop · macro · workspace", "Ctrl+N"),
            ("Keyboard shortcuts", "?"),
            ("Hide to the tray", "Ctrl+W"),
            ("Quit Workspace Manager", "Ctrl+Q"),
        ),
    ),
    (
        "Macro deck",
        (
            ("Run a key", "Click"),
            ("Close the deck", "Esc"),
        ),
    ),
)

_ROW_HEIGHT = 30
_GROUP_GAP = 16


def display_keys(keys: str) -> str:
    """Display form of a shortcut (kept as one place to adapt key names)."""
    return keys


class _ShortcutRow(QWidget):
    """Description on the left, key caps on the right."""

    def __init__(self, text: str, keys: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(_ROW_HEIGHT)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        label = Label(text, "body", self)
        label.setFont(fonts.font(13))
        lay.addWidget(label, 1)
        self.kbd = Kbd(display_keys(keys), self)
        lay.addWidget(self.kbd, 0, Qt.AlignmentFlag.AlignVCenter)
        self.setAccessibleName(f"{text}: {display_keys(keys)}")


class ShortcutsSheet(SheetContent):
    """In-window shortcuts in two columns, plus a pointer to the global ones."""

    sheet_width = 640

    def __init__(self, parent: QWidget | None = None, *, on_global: object = None) -> None:
        super().__init__(parent)
        self.set_title("Keyboard shortcuts", "Global shortcuts work everywhere and are set on the Shortcuts page.")
        columns = QHBoxLayout()
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(40)
        self.rows: list[_ShortcutRow] = []
        split = ((0,), (1, 2))
        for group_indexes in split:
            col = QVBoxLayout()
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(2)
            for n, index in enumerate(group_indexes):
                title, items = SHORTCUT_GROUPS[index]
                if n:
                    col.addSpacing(_GROUP_GAP)
                col.addWidget(Micro(title, self))
                col.addSpacing(6)
                for text, keys in items:
                    row = _ShortcutRow(text, keys, self)
                    self.rows.append(row)
                    col.addWidget(row)
            col.addStretch(1)
            columns.addLayout(col, 1)
        self.body.addLayout(columns)
        self.body.addSpacing(8)
        self.body.addWidget(Caption("In the dock: click a desktop to switch, drag the grip to move it.", self))
        if callable(on_global):
            more = Button("Global shortcuts", "secondary", "keyboard", parent=self)
            more.clicked.connect(lambda: (self.close_sheet(), on_global()))  # type: ignore[operator]
            self.add_footer_button(more)
        done = Button("Done", "primary", parent=self)
        done.clicked.connect(self.close_sheet)
        self.add_footer_button(done, primary=True)
