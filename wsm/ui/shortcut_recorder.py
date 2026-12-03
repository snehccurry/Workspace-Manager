"""ShortcutRecorder: click, press the keys, done.

Shows the current shortcut as key caps (or "Not set"). Clicking starts listening ("Press keys…");
the global shortcuts are released meanwhile, so pressing an existing one records it instead of
running it. Esc cancels, Backspace / Delete clears. A combination that isn't a usable shortcut
(a letter without Ctrl/Alt/Win, Shift alone) is refused with the reason.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFocusEvent, QFontMetrics, QKeyEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QWidget

from wsm.core import hotkeys
from wsm.ui import fonts, theme
from wsm.ui.widgets._common import HoverFader, KeyboardFocusMixin, fill_rounded

__all__ = ["ShortcutRecorder", "key_name_for", "modifiers_for"]

_VK_TO_NAME = {vk: name for name, vk in hotkeys.KEY_NAMES.items()}

_QT_KEYS: dict[int, str] = {
    int(Qt.Key.Key_Left): "Left",
    int(Qt.Key.Key_Right): "Right",
    int(Qt.Key.Key_Up): "Up",
    int(Qt.Key.Key_Down): "Down",
    int(Qt.Key.Key_Space): "Space",
    int(Qt.Key.Key_Return): "Enter",
    int(Qt.Key.Key_Enter): "Enter",
    int(Qt.Key.Key_Tab): "Tab",
    int(Qt.Key.Key_Home): "Home",
    int(Qt.Key.Key_End): "End",
    int(Qt.Key.Key_PageUp): "PageUp",
    int(Qt.Key.Key_PageDown): "PageDown",
    int(Qt.Key.Key_Insert): "Insert",
    int(Qt.Key.Key_Pause): "Pause",
    int(Qt.Key.Key_Print): "PrintScreen",
    int(Qt.Key.Key_Semicolon): ";",
    int(Qt.Key.Key_Equal): "=",
    int(Qt.Key.Key_Comma): ",",
    int(Qt.Key.Key_Minus): "-",
    int(Qt.Key.Key_Period): ".",
    int(Qt.Key.Key_Slash): "/",
    int(Qt.Key.Key_QuoteLeft): "`",
    int(Qt.Key.Key_BracketLeft): "[",
    int(Qt.Key.Key_Backslash): "\\",
    int(Qt.Key.Key_BracketRight): "]",
    int(Qt.Key.Key_Apostrophe): "'",
}
_MODIFIER_KEYS = {
    int(Qt.Key.Key_Control),
    int(Qt.Key.Key_Alt),
    int(Qt.Key.Key_Shift),
    int(Qt.Key.Key_Meta),
    int(Qt.Key.Key_AltGr),
    int(Qt.Key.Key_Super_L),
    int(Qt.Key.Key_Super_R),
}


def modifiers_for(mods: Qt.KeyboardModifier) -> list[str]:
    """Qt modifiers → our names in canonical order."""
    out = []
    if mods & Qt.KeyboardModifier.ControlModifier:
        out.append("Ctrl")
    if mods & Qt.KeyboardModifier.AltModifier:
        out.append("Alt")
    if mods & Qt.KeyboardModifier.ShiftModifier:
        out.append("Shift")
    if mods & Qt.KeyboardModifier.MetaModifier:
        out.append("Win")
    return out


def key_name_for(qt_key: int, native_vk: int = 0, keypad: bool = False) -> str | None:
    """Our key name for a key press: from the Windows virtual-key code when known (layout
    independent), else from the Qt key."""
    if native_vk and native_vk in _VK_TO_NAME:
        return _VK_TO_NAME[native_vk]
    if int(Qt.Key.Key_A) <= qt_key <= int(Qt.Key.Key_Z):
        return chr(qt_key)
    if int(Qt.Key.Key_0) <= qt_key <= int(Qt.Key.Key_9):
        return f"Num{chr(qt_key)}" if keypad else chr(qt_key)
    if int(Qt.Key.Key_F1) <= qt_key <= int(Qt.Key.Key_F24):
        return f"F{qt_key - int(Qt.Key.Key_F1) + 1}"
    return _QT_KEYS.get(qt_key)


class ShortcutRecorder(KeyboardFocusMixin, QAbstractButton):
    """Emits ``recorded(text)`` with a canonical shortcut ("" = cleared) and ``refused(reason)``."""

    recorded = Signal(str)
    refused = Signal(str)
    listening_changed = Signal(bool)

    def __init__(
        self,
        value: str = "",
        parent: QWidget | None = None,
        *,
        on_listen: Callable[[bool], None] | None = None,
        min_width: int = 168,
    ) -> None:
        super().__init__(parent)
        self._value = value
        self._listening = False
        self._partial = ""
        self._error = False
        self._on_listen = on_listen
        self._min_width = min_width
        self._hover = HoverFader(self, 120)
        self._ring_radius = 8.0
        self.setFixedHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.clicked.connect(self.start)
        self._sync_name()

    # ------------------------------------------------------------------ API
    def value(self) -> str:
        """The shortcut shown ("" = not set)."""
        return self._value

    def set_value(self, value: str) -> None:
        """Show *value* (no signal)."""
        self._value = value
        self._error = False
        self._sync_name()
        self.updateGeometry()
        self.update()

    def set_error(self, error: bool) -> None:
        """Danger outline (a conflict)."""
        self._error = error
        self.update()

    def is_listening(self) -> bool:
        """True while waiting for keys."""
        return self._listening

    def start(self) -> None:
        """Listen for the next shortcut."""
        if self._listening:
            return
        self._listening = True
        self._partial = ""
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        self.grabKeyboard()
        if self._on_listen is not None:
            self._on_listen(True)
        self.listening_changed.emit(True)
        self._sync_name()
        self.update()

    def stop(self) -> None:
        """Stop listening (keeps the value)."""
        if not self._listening:
            return
        self._listening = False
        self._partial = ""
        self.releaseKeyboard()
        if self._on_listen is not None:
            self._on_listen(False)
        self.listening_changed.emit(False)
        self._sync_name()
        self.update()

    def _sync_name(self) -> None:
        text = "Listening for a shortcut" if self._listening else (f"Shortcut {self._value}" if self._value else "No shortcut")
        self.setAccessibleName(text)
        self.setToolTip("Press the keys, Esc to cancel, Backspace to clear" if self._listening else "Click to change")

    # ------------------------------------------------------------------ keys
    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if not self._listening:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and not event.modifiers():
                self.start()
                event.accept()
                return
            super().keyPressEvent(event)
            return
        event.accept()
        key = int(event.key())
        mods = modifiers_for(event.modifiers())
        if key in _MODIFIER_KEYS:
            self._partial = "+".join(mods) + ("+…" if mods else "")
            self.update()
            return
        if not mods and key == int(Qt.Key.Key_Escape):
            self.stop()
            return
        if not mods and key in (int(Qt.Key.Key_Backspace), int(Qt.Key.Key_Delete)):
            self._value = ""
            self.stop()
            self.recorded.emit("")
            return
        name = key_name_for(key, int(event.nativeVirtualKey() or 0), bool(event.modifiers() & Qt.KeyboardModifier.KeypadModifier))
        if name is None:
            self.refused.emit("That key can't be used in a shortcut")
            return
        text = "+".join([*mods, name])
        try:
            canonical = hotkeys.normalize(text)
        except hotkeys.HotkeyError as err:
            self._partial = ""
            self.update()
            self.refused.emit(str(err))
            return
        self._value = canonical
        self.stop()
        self.recorded.emit(canonical)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if self._listening:
            mods = modifiers_for(event.modifiers())
            self._partial = "+".join(mods) + ("+…" if mods else "")
            self.update()
            event.accept()
            return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802
        self.stop()
        super().focusOutEvent(event)

    # ------------------------------------------------------------------ paint
    def _caps(self) -> list[str]:
        if self._listening:
            return [p for p in self._partial.split("+") if p] if self._partial else []
        return hotkeys.parse(self._value).parts() if self._value and hotkeys.is_valid(self._value) else []

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = QFontMetrics(fonts.font(12, 600))
        caps = hotkeys.parse(self._value).parts() if self._value and hotkeys.is_valid(self._value) else []
        w = sum(fm.horizontalAdvance(c) + 14 for c in caps) + 4 * max(0, len(caps) - 1) + 24
        return QSize(max(self._min_width, w), 34)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        pal = theme.palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        t = self._hover.value
        border = pal.danger if self._error else pal.accent if self._listening else theme.mix(pal.border, pal.border_strong, t)
        fill_rounded(p, r, 8.0, pal.accent_soft if self._listening else pal.input, border, 1.5 if self._listening or self._error else 1.0)
        caps = self._caps()
        f = fonts.font(12, 600)
        fm = QFontMetrics(f)
        x = 10.0
        if not caps:
            p.setFont(fonts.font(13, 500 if self._listening else 400))
            p.setPen(QColor(pal.accent if self._listening else pal.text_subtle))
            p.drawText(r.adjusted(12, 0, -8, 0), int(Qt.AlignmentFlag.AlignVCenter), "Press keys…" if self._listening else "Not set")
            p.end()
            return
        p.setFont(f)
        for i, cap in enumerate(caps):
            w = fm.horizontalAdvance(cap) + 14
            if x + w > self.width() - 6:
                break
            cr = QRectF(x, (self.height() - 22) / 2, w, 22)
            if cap == "…":
                p.setPen(QColor(pal.text_muted))
                p.drawText(cr, int(Qt.AlignmentFlag.AlignCenter), cap)
            else:
                fill_rounded(p, cr, 5.0, pal.surface_alt, pal.border_strong)
                p.setPen(QColor(pal.text))
                p.drawText(cr, int(Qt.AlignmentFlag.AlignCenter), cap)
            x += w + 4
            if i < len(caps) - 1:
                pass
        p.end()
