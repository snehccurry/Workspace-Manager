"""The quick panel: a slide-out control surface beside the dock, like a handheld's quick menu.

Open it with the button on the dock, Ctrl+Alt+Q (Settings → Shortcuts), the tray menu or
``wsm panel``. It slides out beside the dock (or in from the right edge of the screen when the
dock isn't showing), takes the keyboard so every control works with Tab, Space, the arrow keys
and Esc, and hands the focus back to your window when it closes. A rail of tabs on its left:

* **Controls** — Keep awake, Windows dark mode, dock auto-hide and mute switches; volume and
  brightness sliders.
* **Performance** — live CPU (with a short history), memory, GPU and battery, and the Windows
  power mode or power plan.
* **Focus** — a focus timer that can keep the PC awake while it runs.
* **Desktops** — switch or add desktops, launch workspaces, open the macro deck.

Anything the PC can't do (no battery, no adjustable brightness, no GPU counters, a single power
plan) is left out rather than shown with made-up values. The last tab used is remembered, as are
Keep awake and the focus length. Ctrl+Tab / Ctrl+Shift+Tab or Ctrl+1–4 change tabs.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QKeyEvent, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from wsm.core.quick import FOCUS_PRESETS, PANEL_TABS, Rect, format_countdown, memory_text, place_panel
from wsm.platform import win32
from wsm.ui import animations, fonts, icons, theme
from wsm.ui.overlays.base import SHADOW, OverlayWindow, screen_at
from wsm.ui.widgets._common import HoverFader, KeyboardFocusMixin, fill_rounded
from wsm.ui.widgets.buttons import Button, IconButton
from wsm.ui.widgets.chips import SegmentedControl
from wsm.ui.widgets.inputs import Slider
from wsm.ui.widgets.labels import Caption, Kbd, Label
from wsm.ui.widgets.toggle import Toggle

if TYPE_CHECKING:
    from wsm.context import AppContext
    from wsm.services.quick import QuickControls

__all__ = ["QuickPanelWindow", "Meter", "Sparkline", "Tile", "RowButton", "CARD_W", "CARD_H"]

log = logging.getLogger(__name__)

RAIL_W = 60
CONTENT_W = 316
CARD_W = RAIL_W + CONTENT_W
CARD_H = 470
PAD = 16
SLIDE = 26
SLIDE_MS = 230
OUTSIDE_POLL_MS = 80
DOCK_GAP = 8


# =========================================================================== small widgets


class RailButton(KeyboardFocusMixin, QAbstractButton):
    """A tab on the rail: an icon in a rounded square, accent when selected."""

    SIZE = 44

    def __init__(self, icon: str, label: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._icon = icon
        self._hover = HoverFader(self, 120)
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setToolTip(label)
        self.setAccessibleName(label)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._ring_radius = 12.0

    def enterEvent(self, event: Any) -> None:  # noqa: N802
        self._hover.set_target(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        self._hover.set_target(0.0)
        super().leaveEvent(event)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        pal = theme.palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        if self.isChecked():
            fill_rounded(p, r, 11.0, pal.accent_soft)
        elif self._hover.value > 0:
            fill_rounded(p, r, 11.0, theme.with_alpha(pal.hover, self._hover.value))
        color = QColor(pal.accent if self.isChecked() else pal.text if self._hover.value > 0.5 else pal.text_muted)
        pm = icons.pixmap(self._icon, 20, color, self.devicePixelRatioF())
        p.drawPixmap(int(r.center().x() - 10), int(r.center().y() - 10), pm)
        p.end()


class Tile(KeyboardFocusMixin, QAbstractButton):
    """A quick-toggle tile: icon, title and state ("On" / "Off"), accent while on."""

    H = 70

    def __init__(self, icon: str, title: str, parent: QWidget | None = None, *, on_text: str = "On", off_text: str = "Off") -> None:
        super().__init__(parent)
        self._icon = icon
        self._title = title
        self._on_text, self._off_text = on_text, off_text
        self._hover = HoverFader(self, 120)
        self.setCheckable(True)
        self.setFixedHeight(self.H)
        self.setMinimumWidth(120)
        self.setAccessibleName(title)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._ring_radius = 12.0

    def set_icon_name(self, name: str) -> None:
        """Swap the glyph (e.g. speaker / muted speaker)."""
        if name != self._icon:
            self._icon = name
            self.update()

    def set_texts(self, on_text: str, off_text: str) -> None:
        """Change what the tile says when on / off (e.g. the focus countdown)."""
        if (on_text, off_text) != (self._on_text, self._off_text):
            self._on_text, self._off_text = on_text, off_text
            self.update()

    def state_text(self) -> str:
        """What the tile says under its title."""
        return self._on_text if self.isChecked() else self._off_text

    def enterEvent(self, event: Any) -> None:  # noqa: N802
        self._hover.set_target(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        self._hover.set_target(0.0)
        super().leaveEvent(event)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        pal = theme.palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        on = self.isChecked()
        h = self._hover.value
        if on:
            fill_rounded(p, r, 12.0, theme.mix(pal.accent_soft, pal.accent, 0.08 * h), pal.accent_border)
        else:
            fill_rounded(p, r, 12.0, theme.mix(pal.surface_alt if pal.is_dark else pal.surface, pal.hover, h), pal.border_strong if pal.is_dark else pal.border)
        pm = icons.pixmap(self._icon, 20, QColor(pal.accent if on else pal.text_muted), self.devicePixelRatioF())
        p.drawPixmap(12, 12, pm)
        p.setFont(fonts.font(13, 600))
        p.setPen(QColor(pal.text))
        fm = QFontMetrics(p.font())
        p.drawText(QRectF(12, 35, r.width() - 20, 17), int(Qt.AlignmentFlag.AlignVCenter), fm.elidedText(self._title, Qt.TextElideMode.ElideRight, int(r.width() - 20)))
        p.setFont(fonts.font(12, 500, tabular=True))
        p.setPen(QColor(pal.accent if on else pal.text_muted))
        p.drawText(QRectF(12, 52, r.width() - 20, 15), int(Qt.AlignmentFlag.AlignVCenter), self.state_text())
        p.end()


class Meter(QWidget):
    """Label · value on one line, an optional detail line, and a slim bar."""

    def __init__(self, label: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._label = label
        self._value: int | None = None
        self._text = ""
        self._detail = ""
        self._tone = "accent"
        self.setFixedHeight(42)
        self.setAccessibleName(label)

    def set_value(self, value: int | None, text: str | None = None, detail: str = "", tone: str = "accent") -> None:
        """*value* 0–100 for the bar; *text* defaults to ``"N%"``."""
        self._value = value
        self._text = text if text is not None else ("" if value is None else f"{value}%")
        self._detail = detail
        self._tone = tone
        self.setAccessibleDescription(" ".join(x for x in (self._text, detail) if x))
        self.update()

    def value_text(self) -> str:
        """The number shown on the right."""
        return self._text

    def detail(self) -> str:
        """The muted text after the label."""
        return self._detail

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        pal = theme.palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w = self.width()
        p.setFont(fonts.font(13, 600))
        p.setPen(QColor(pal.text))
        label_w = QFontMetrics(p.font()).horizontalAdvance(self._label)
        p.drawText(QRectF(0, 2, w, 20), int(Qt.AlignmentFlag.AlignVCenter), self._label)
        if self._detail:
            p.setFont(fonts.font(12, 500))
            p.setPen(QColor(pal.text_muted))
            p.drawText(QRectF(label_w + 8, 2, w - label_w - 60, 20), int(Qt.AlignmentFlag.AlignVCenter), self._detail)
        p.setFont(fonts.font(13, 600, tabular=True))
        p.setPen(QColor(pal.text))
        p.drawText(QRectF(0, 2, w, 20), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight), self._text)
        bar = QRectF(0, 28, w, 6)
        fill_rounded(p, bar, 3.0, pal.track)
        if self._value is not None and self._value > 0:
            colour = {"warning": pal.warning, "success": pal.success}.get(self._tone, pal.accent)
            fill_rounded(p, QRectF(0, 28, max(6.0, w * self._value / 100.0), 6), 3.0, colour)
        p.end()


class Sparkline(QWidget):
    """The last few CPU samples as a line with a soft fill (0–100 scale)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._values: list[int] = []
        self._capacity = 40
        self.setFixedHeight(40)

    def set_values(self, values: Sequence[int], capacity: int = 40) -> None:
        """Replace the samples (oldest first)."""
        self._values = list(values)
        self._capacity = max(2, capacity)
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        pal = theme.palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        fill_rounded(p, r, 8.0, theme.mix(pal.panel, pal.bg, 0.4) if pal.is_dark else pal.surface_alt)
        values = self._values[-self._capacity :]
        if len(values) == 1:
            values = values * 2  # a flat start until the next sample arrives
        if len(values) >= 2:
            inner = r.adjusted(4, 5, -4, -4)
            step = inner.width() / (self._capacity - 1)
            x0 = inner.right() - step * (len(values) - 1)
            pts = [QPointF(x0 + i * step, inner.bottom() - inner.height() * max(0, min(100, v)) / 100.0) for i, v in enumerate(values)]
            line = QPainterPath(pts[0])
            for pt in pts[1:]:
                line.lineTo(pt)
            area = QPainterPath(line)
            area.lineTo(pts[-1].x(), inner.bottom())
            area.lineTo(pts[0].x(), inner.bottom())
            area.closeSubpath()
            p.fillPath(area, theme.with_alpha(pal.accent, 0.16))
            pen = QPen(QColor(pal.accent))
            pen.setWidthF(1.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(line)
        p.end()


class RowButton(KeyboardFocusMixin, QAbstractButton):
    """A list row: optional number tile or icon, title, muted detail and a trailing hint."""

    H = 40

    def __init__(
        self,
        title: str,
        parent: QWidget | None = None,
        *,
        number: int | None = None,
        icon: str | None = None,
        detail: str = "",
        trailing: str = "",
        selected: bool = False,
        height: int = 40,
        outlined: bool = False,
    ) -> None:
        super().__init__(parent)
        self.H = height
        self._outlined = outlined
        self._title, self._number, self._icon = title, number, icon
        self._detail, self._trailing = detail, trailing
        self._selected = selected
        self._hover = HoverFader(self, 120)
        self.setFixedHeight(self.H)
        self.setMinimumWidth(60)
        self.setAccessibleName(title)
        self.setAccessibleDescription(" ".join(x for x in (detail, "current" if selected else "") if x))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._ring_radius = 10.0

    @property
    def selected(self) -> bool:
        """Is this the current one (desktop, power plan)?"""
        return self._selected

    def enterEvent(self, event: Any) -> None:  # noqa: N802
        self._hover.set_target(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        self._hover.set_target(0.0)
        super().leaveEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        pal = theme.palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        r = QRectF(self.rect())
        if self._selected:
            fill_rounded(p, r, 10.0, pal.accent_soft, pal.accent_border if self._outlined else None)
        else:
            if self._hover.value > 0:
                fill_rounded(p, r, 10.0, theme.with_alpha(pal.hover, self._hover.value))
            if self._outlined:
                fill_rounded(p, r, 10.0, None, pal.border_strong if pal.is_dark else pal.border)
        x = 10.0
        if self._number is not None:
            tile = QRectF(x, (self.H - 22) / 2, 22, 22)
            fill_rounded(p, tile, 6.0, pal.accent if self._selected else pal.track)
            p.setFont(fonts.font(12, 700, tabular=True))
            p.setPen(QColor(pal.accent_text if self._selected else pal.text_muted))
            p.drawText(tile, int(Qt.AlignmentFlag.AlignCenter), str(self._number))
            x += 32
        elif self._icon:
            pm = icons.pixmap(self._icon, 18, QColor(pal.accent if self._selected else pal.text_muted), self.devicePixelRatioF())
            p.drawPixmap(int(x), int((self.H - 18) / 2), pm)
            x += 28
        right = r.right() - 10
        if self._trailing:
            p.setFont(fonts.font(12, 600))
            p.setPen(QColor(pal.accent if self._selected or self._hover.value > 0.5 else pal.text_subtle))
            tw = QFontMetrics(p.font()).horizontalAdvance(self._trailing)
            p.drawText(QRectF(right - tw, 0, tw, self.H), int(Qt.AlignmentFlag.AlignVCenter), self._trailing)
            right -= tw + 10
        f = fonts.font(13, 600 if self._selected else 500)
        p.setFont(f)
        p.setPen(QColor(pal.text))
        title_w = right - x
        if self._detail:
            fm = QFontMetrics(f)
            title = fm.elidedText(self._title, Qt.TextElideMode.ElideRight, int(title_w * 0.66))
            p.drawText(QRectF(x, 0, title_w, self.H), int(Qt.AlignmentFlag.AlignVCenter), title)
            dx = x + fm.horizontalAdvance(title) + 8
            p.setFont(fonts.font(12, 500))
            p.setPen(QColor(pal.text_muted))
            detail = QFontMetrics(p.font()).elidedText(self._detail, Qt.TextElideMode.ElideRight, int(right - dx))
            p.drawText(QRectF(dx, 0, right - dx, self.H), int(Qt.AlignmentFlag.AlignVCenter), detail)
        else:
            title = QFontMetrics(f).elidedText(self._title, Qt.TextElideMode.ElideRight, int(title_w))
            p.drawText(QRectF(x, 0, title_w, self.H), int(Qt.AlignmentFlag.AlignVCenter), title)
        p.end()


class _SliderRow(QWidget):
    """Icon button · slider · value, e.g. the volume row (the button mutes)."""

    def __init__(self, icon: str, tip: str, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.button = IconButton(icon, tip, 32, self)
        lay.addWidget(self.button)
        self.slider = Slider(0, 100, 0, self)
        self.slider.setAccessibleName(name)
        self.slider.setPageStep(10)
        self.slider.setSingleStep(2)
        lay.addWidget(self.slider, 1)
        self.value = Label("", "label", self)
        self.value.setFont(fonts.font(13, 600, tabular=True))
        self.value.setFixedWidth(34)
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.value)
        self.slider.valueChanged.connect(lambda v: self.value.setText(str(v)))

    def set_level(self, level: int) -> None:
        """Move the slider without emitting (programmatic)."""
        self.slider.blockSignals(True)
        self.slider.setValue(int(level))
        self.slider.blockSignals(False)
        self.value.setText(str(int(level)))


def _section(text: str, parent: QWidget) -> Label:
    return Label(text.upper(), "micro", parent, tone="subtle")


def _clear(layout: Any) -> None:
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.deleteLater()


def _scroll(page: QWidget, parent: QWidget) -> QScrollArea:
    area = QScrollArea(parent)
    area.setWidget(page)
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
    area.viewport().setAutoFillBackground(False)
    page.setAutoFillBackground(False)
    return area


# =========================================================================== the panel


class QuickPanelWindow(OverlayWindow):
    """Rail of tabs + header + the tab pages. See the module docstring."""

    radius = 16.0

    def __init__(self, ctx: AppContext) -> None:
        pin = None
        backend = ctx.desktops.backend
        if backend is not None:
            pin = lambda hwnd: backend.set_window_pinned(hwnd, True)  # noqa: E731
        super().__init__(pin=pin, padding=0, focusable=True)
        self._ctx = ctx
        assert ctx.quick is not None, "start_services creates ctx.quick before the panel"
        self.quick: QuickControls = ctx.quick
        self.setAccessibleName("Quick panel")
        self.side = "right"
        self._esc_id: int | None = None
        self._armed = False
        self._was_active = False
        self._previous: int | None = None
        #: Is a mouse button held right now? (replaced by a stub in fake mode)
        self.mouse_probe: Callable[[], bool] = win32.mouse_button_down
        #: The window that had the keyboard before the panel opened, and how to give it back.
        self.foreground_probe: Callable[[], int | None] = win32.foreground_window
        self.restore_focus: Callable[[int | None], object] = win32.set_foreground

        root = QHBoxLayout(self)
        root.setContentsMargins(SHADOW, SHADOW, SHADOW, SHADOW)
        root.setSpacing(0)
        self.rail = QWidget(self)
        self.rail.setFixedWidth(RAIL_W)
        rl = QVBoxLayout(self.rail)
        rl.setContentsMargins(8, 14, 8, 14)
        rl.setSpacing(6)
        self.tabs: dict[str, RailButton] = {}
        for key, label, icon in PANEL_TABS:
            b = RailButton(icon, label, self.rail)
            b.clicked.connect(lambda _c=False, k=key: self.show_tab(k))
            rl.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)
            self.tabs[key] = b
        rl.addStretch(1)
        root.addWidget(self.rail)

        body = QWidget(self)
        bl = QVBoxLayout(body)
        bl.setContentsMargins(PAD, 12, 10, PAD)
        bl.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = Label("", "h2", body)
        self.title.setFont(fonts.font(15, 600))
        head.addWidget(self.title)
        head.addStretch(1)
        self.esc = Kbd("Esc", body)
        head.addWidget(self.esc)
        self.close_btn = IconButton("x", "Close the quick panel", 28, body)
        self.close_btn.clicked.connect(self.dismiss)
        head.addWidget(self.close_btn)
        bl.addLayout(head)
        self.stack = QStackedWidget(body)
        bl.addWidget(self.stack, 1)
        root.addWidget(body, 1)
        self.setFixedSize(CARD_W + 2 * SHADOW, CARD_H + 2 * SHADOW)

        self._pages: dict[str, int] = {}
        for key, build in (
            ("controls", self._build_controls),
            ("performance", self._build_performance),
            ("focus", self._build_focus),
            ("desktops", self._build_desktops),
        ):
            page = QWidget()
            build(page)
            self._pages[key] = self.stack.addWidget(_scroll(page, self.stack))

        self._outside = QTimer(self)
        self._outside.setInterval(OUTSIDE_POLL_MS)
        self._outside.timeout.connect(self._check_outside)
        q = self.quick
        q.usage_changed.connect(self._update_usage)
        q.audio_changed.connect(self._update_audio)
        q.brightness_changed.connect(self._update_brightness)
        q.power_changed.connect(self._update_power)
        q.focus_changed.connect(self._update_focus)
        q.dark_mode_changed.connect(self._update_tiles)
        ctx.events.toggle_panel.connect(self.toggle)
        ctx.settings.changed.connect(self._on_setting)
        ctx.desktops.desktops_changed.connect(lambda: self._refresh_desktops() if self.isVisible() else None)
        ctx.desktops.current_changed.connect(lambda *_a: self._refresh_desktops() if self.isVisible() else None)
        ctx.events.data_changed.connect(lambda kind: self._refresh_desktops() if self.isVisible() and kind in ("workspaces", "all") else None)
        ctx.theme.changed.connect(self.update)
        self.show_tab(ctx.settings.quick_tab, remember=False, animate=False)

    # ================================================================== pages
    def _build_controls(self, page: QWidget) -> None:
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 6, 4)
        lay.setSpacing(10)
        self.tiles_box = QWidget(page)
        self.tiles = QGridLayout(self.tiles_box)
        self.tiles.setContentsMargins(0, 0, 0, 0)
        self.tiles.setHorizontalSpacing(8)
        self.tiles.setVerticalSpacing(8)
        self.tile_awake = Tile("coffee", "Keep awake", self.tiles_box)
        self.tile_awake.setToolTip("Keep the PC and the display from going to sleep")
        self.tile_awake.clicked.connect(lambda on: self.quick.set_keep_awake(on))
        self.tile_dark = Tile("moon", "Dark mode", self.tiles_box, on_text="Dark", off_text="Light")
        self.tile_dark.setToolTip("Switch Windows between dark and light mode")
        self.tile_dark.clicked.connect(self._on_dark)
        self.tile_autohide = Tile("dock", "Dock auto-hide", self.tiles_box)
        self.tile_autohide.setToolTip("Hide the dock until you summon it")
        self.tile_autohide.clicked.connect(lambda on: self._ctx.settings.update(dock_mode="autohide" if on else "pinned"))
        self.tile_mute = Tile("volume_off", "Mute", self.tiles_box, on_text="Muted", off_text="Sound on")
        self.tile_mute.setToolTip("Mute or unmute the speakers")
        self.tile_mute.clicked.connect(lambda _on: self._toggle_mute())
        self.tile_focus = Tile("clock", "Focus", self.tiles_box)
        self.tile_focus.setToolTip("Start or stop a focus session (length on the Focus tab)")
        self.tile_focus.clicked.connect(lambda on: self.quick.start_focus() if on else self.quick.stop_focus())
        self.tile_keys = Tile("keyboard", "Shortcuts", self.tiles_box, on_text="On", off_text="Paused")
        self.tile_keys.setToolTip("Turn Workspace Manager's global shortcuts off and on (e.g. while gaming)")
        self.tile_keys.clicked.connect(lambda on: self._ctx.settings.update(hotkeys_enabled=bool(on)))
        lay.addWidget(self.tiles_box)

        self.sound_label = _section("Sound", page)
        lay.addSpacing(4)
        lay.addWidget(self.sound_label)
        self.volume = _SliderRow("volume", "Mute or unmute", "Volume", page)
        self.volume.button.clicked.connect(self._toggle_mute)
        self.volume.slider.valueChanged.connect(self.quick.set_volume)
        lay.addWidget(self.volume)
        self.display_label = _section("Display", page)
        lay.addWidget(self.display_label)
        self.bright = _SliderRow("sun", "Brightness", "Brightness", page)
        self.bright.button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.bright.button.setEnabled(False)
        self._bright_debounce = QTimer(self)
        self._bright_debounce.setSingleShot(True)
        self._bright_debounce.setInterval(140)
        self._bright_debounce.timeout.connect(lambda: self.quick.set_brightness(self.bright.slider.value()))
        self.bright.slider.valueChanged.connect(lambda _v: self._bright_debounce.start())
        self.bright.slider.valueReleased.connect(lambda _v: (self._bright_debounce.stop(), self.quick.set_brightness(self.bright.slider.value())))
        lay.addWidget(self.bright)
        self.display_label.hide()
        self.bright.hide()
        lay.addStretch(1)

    def _build_performance(self, page: QWidget) -> None:
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 6, 4)
        lay.setSpacing(10)
        self.cpu = Meter("CPU", page)
        lay.addWidget(self.cpu)
        self.spark = Sparkline(page)
        lay.addWidget(self.spark)
        self.memory = Meter("Memory", page)
        lay.addWidget(self.memory)
        self.gpu = Meter("GPU", page)
        lay.addWidget(self.gpu)
        self.battery = Meter("Battery", page)
        lay.addWidget(self.battery)
        lay.addSpacing(4)
        self.power_label = _section("Power mode", page)
        lay.addWidget(self.power_label)
        self.power_modes = SegmentedControl([], None, page, size="sm", stretch=True)
        self.power_modes.setAccessibleName("Power mode")
        self.power_modes.valueChanged.connect(lambda guid: self.quick.set_power("mode", str(guid)))
        lay.addWidget(self.power_modes)
        self.plans_box = QWidget(page)
        self.plans = QGridLayout(self.plans_box)
        self.plans.setContentsMargins(0, 0, 0, 0)
        self.plans.setHorizontalSpacing(6)
        self.plans.setVerticalSpacing(4)
        lay.addWidget(self.plans_box)
        lay.addStretch(1)

    def _build_focus(self, page: QWidget) -> None:
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 6, 4)
        lay.setSpacing(10)
        self.countdown = Label("25:00", "display_sm", page)
        self.countdown.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.countdown.setAccessibleName("Time left")
        lay.addSpacing(6)
        lay.addWidget(self.countdown)
        self.focus_status = Caption("", page)
        self.focus_status.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(self.focus_status)
        self.focus_bar = Meter("", page)
        self.focus_bar.setFixedHeight(36)
        lay.addWidget(self.focus_bar)
        lay.addWidget(_section("Length in minutes", page))
        self.presets = SegmentedControl([(m, str(m)) for m in FOCUS_PRESETS], None, page, size="sm", stretch=True)
        self.presets.setAccessibleName("Focus length")
        self.presets.valueChanged.connect(lambda m: self._ctx.settings.update(focus_minutes=int(m)))
        lay.addWidget(self.presets)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.focus_start = Button("Start focus", "primary", "play", parent=page)
        self.focus_start.clicked.connect(lambda: self.quick.start_focus())
        row.addWidget(self.focus_start, 1)
        self.focus_more = Button("5 min", "secondary", "plus", parent=page)
        self.focus_more.setToolTip("Add 5 minutes")
        self.focus_more.setAccessibleName("Add 5 minutes")
        self.focus_more.clicked.connect(lambda: self.quick.add_focus(5))
        row.addWidget(self.focus_more)
        self.focus_stop = Button("Stop", "secondary", "stop", parent=page)
        self.focus_stop.clicked.connect(self.quick.stop_focus)
        row.addWidget(self.focus_stop)
        lay.addLayout(row)
        awake = QHBoxLayout()
        awake.setSpacing(10)
        text = QVBoxLayout()
        text.setSpacing(0)
        text.addWidget(Label("Keep the PC awake", "label", page))
        text.addWidget(Caption("While a session runs", page))
        awake.addLayout(text, 1)
        self.focus_awake = Toggle(self._ctx.settings.focus_keep_awake, page, accessible_name="Keep the PC awake while focusing")
        self.focus_awake.clicked.connect(lambda on: self._ctx.settings.update(focus_keep_awake=bool(on)))
        awake.addWidget(self.focus_awake, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addSpacing(4)
        lay.addLayout(awake)
        lay.addStretch(1)
        self._update_focus()

    def _build_desktops(self, page: QWidget) -> None:
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 2, 6, 4)
        lay.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(_section("Desktops", page))
        head.addStretch(1)
        self.new_desktop = Button("New", "ghost", "plus", "sm", page)
        self.new_desktop.setAccessibleName("New desktop")
        self.new_desktop.clicked.connect(self._new_desktop)
        head.addWidget(self.new_desktop)
        lay.addLayout(head)
        self.desk_box = QWidget(page)
        self.desk_rows = QVBoxLayout(self.desk_box)
        self.desk_rows.setContentsMargins(0, 0, 0, 0)
        self.desk_rows.setSpacing(2)
        lay.addWidget(self.desk_box)
        lay.addSpacing(6)
        lay.addWidget(_section("Workspaces", page))
        self.ws_box = QWidget(page)
        self.ws_rows = QVBoxLayout(self.ws_box)
        self.ws_rows.setContentsMargins(0, 0, 0, 0)
        self.ws_rows.setSpacing(2)
        lay.addWidget(self.ws_box)
        lay.addStretch(1)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.deck_btn = Button("Macro deck", "secondary", "grid", "sm", page)
        self.deck_btn.clicked.connect(self._open_deck)
        foot.addWidget(self.deck_btn, 1)
        self.open_btn = Button("Open the app", "secondary", "external", "sm", page)
        self.open_btn.setAccessibleName("Open Workspace Manager")
        self.open_btn.clicked.connect(self._open_app)
        foot.addWidget(self.open_btn, 1)
        lay.addSpacing(6)
        lay.addLayout(foot)

    # ================================================================== tabs
    def current_tab(self) -> str:
        """Key of the tab showing."""
        index = self.stack.currentIndex()
        return next((k for k, i in self._pages.items() if i == index), PANEL_TABS[0][0])

    def show_tab(self, key: str, *, remember: bool = True, animate: bool = True) -> None:
        """Switch to tab *key* (remembered for next time)."""
        if key not in self._pages:
            key = PANEL_TABS[0][0]
        self.tabs[key].setChecked(True)
        self.title.setText(next(label for k, label, _i in PANEL_TABS if k == key))
        if animate and self.isVisible():
            animations.cross_fade(self.stack, self._pages[key], 160)
        else:
            self.stack.setCurrentIndex(self._pages[key])
        if remember:
            self._ctx.settings.update(quick_tab=key)
        self._refresh_tab(key)

    def step_tab(self, delta: int) -> None:
        """Next / previous tab, wrapping."""
        keys = [k for k, _l, _i in PANEL_TABS]
        i = (keys.index(self.current_tab()) + delta) % len(keys)
        self.show_tab(keys[i])
        if self.isVisible():
            self.tabs[keys[i]].setFocus(Qt.FocusReason.TabFocusReason)

    def _refresh_tab(self, key: str) -> None:
        if key == "controls":
            self._update_tiles()
            self._update_audio()
            self._update_brightness()
        elif key == "performance":
            self._update_usage()
            self._update_power()
        elif key == "focus":
            self._update_focus()
        elif key == "desktops":
            self._refresh_desktops()

    # ================================================================== updates
    def _relayout_tiles(self, tiles: list[Tile]) -> None:
        for t in self.all_tiles():
            self.tiles.removeWidget(t)
            t.setVisible(t in tiles)
        for i, t in enumerate(tiles):
            self.tiles.addWidget(t, i // 2, i % 2)

    def all_tiles(self) -> list[Tile]:
        """Every quick toggle, in grid order (some may be hidden)."""
        return [self.tile_awake, self.tile_dark, self.tile_focus, self.tile_mute, self.tile_autohide, self.tile_keys]

    def _update_tiles(self) -> None:
        s = self._ctx.settings
        q = self.quick
        self.tile_awake.setChecked(bool(s.keep_awake))
        self.tile_keys.setChecked(bool(s.hotkeys_enabled))
        self._update_focus_tile()
        dark = q.dark_mode()
        if dark is not None:
            self.tile_dark.setChecked(dark)
        self.tile_autohide.setChecked(s.dock_mode == "autohide")
        audio = q.audio()
        if audio is not None:
            self.tile_mute.setChecked(audio[1])
            self.tile_mute.set_icon_name("volume_off" if audio[1] else "volume")
        hidden = set()
        if dark is None:
            hidden.add(self.tile_dark)
        if audio is None:
            hidden.add(self.tile_mute)
        if not (s.dock_enabled and self._ctx.desktops.available):
            hidden.add(self.tile_autohide)
        if self._ctx.hotkeys is None:
            hidden.add(self.tile_keys)
        self._relayout_tiles([t for t in self.all_tiles() if t not in hidden])

    def _update_focus_tile(self) -> None:
        q = self.quick
        running = q.timer.running
        self.tile_focus.setChecked(running)
        left = format_countdown(q.focus_remaining()) + " left" if running else ""
        self.tile_focus.set_texts(left, f"{self._ctx.settings.focus_minutes} min")

    def _update_audio(self) -> None:
        audio = self.quick.audio()
        has = audio is not None
        self.sound_label.setVisible(has)
        self.volume.setVisible(has)
        if audio is None:
            return
        level, muted = audio
        self.volume.set_level(level)
        self.volume.button.set_icon_name("volume_off" if muted else "volume")
        self.volume.button.set_tooltip("Unmute" if muted else "Mute")
        self.tile_mute.setChecked(muted)
        self.tile_mute.set_icon_name("volume_off" if muted else "volume")

    def _update_brightness(self) -> None:
        level = self.quick.brightness()
        show = level is not None
        self.display_label.setVisible(show)
        self.bright.setVisible(show)
        if level is not None and not self.bright.slider.isSliderDown() and not self._bright_debounce.isActive():
            self.bright.set_level(level)

    def _update_usage(self) -> None:
        u = self.quick.usage
        has_cpu = u.cpu is not None or bool(self.quick.cpu_history)
        self.cpu.setVisible(has_cpu)
        self.spark.setVisible(has_cpu)
        self.cpu.set_value(u.cpu, None if u.cpu is not None else "…")
        self.spark.set_values(list(self.quick.cpu_history))
        if u.memory is not None:
            used, total = u.memory
            pct = round(100 * used / total) if total else 0
            self.memory.set_value(pct, detail=memory_text(used, total), tone="warning" if pct >= 90 else "accent")
        self.memory.setVisible(u.memory is not None)
        self.gpu.setVisible(u.gpu is not None)
        if u.gpu is not None:
            self.gpu.set_value(u.gpu)
        self.battery.setVisible(u.battery is not None)
        if u.battery is not None:
            pct, plugged = u.battery
            tone = "success" if plugged and pct >= 95 else "warning" if pct <= 20 and not plugged else "accent"
            self.battery.set_value(pct, detail="Plugged in" if plugged else "On battery", tone=tone)

    def _update_power(self) -> None:
        choice = self.quick.power_choice()
        self.power_label.setVisible(choice is not None)
        self.power_modes.setVisible(choice is not None and choice.kind == "mode")
        self.plans_box.setVisible(choice is not None and choice.kind == "plan")
        _clear(self.plans)
        if choice is None:
            return
        if choice.kind == "mode":
            self.power_label.setText("POWER MODE")
            self.power_modes.set_options(list(choice.options))
            self.power_modes.set_value(choice.current)
            return
        self.power_label.setText("POWER PLAN")
        for i, (guid, name) in enumerate(choice.options):
            row = RowButton(name, self.plans_box, selected=guid == choice.current, height=34, outlined=True)
            row.setToolTip(name)
            row.clicked.connect(lambda _c=False, g=guid: self.quick.set_power("plan", g))
            self.plans.addWidget(row, i // 2, i % 2)

    def _update_focus(self) -> None:
        q = self.quick
        s = self._ctx.settings
        running = q.timer.running
        if running:
            self.countdown.setText(format_countdown(q.focus_remaining()))
            ends = q.timer.ends_at
            self.focus_status.setText(f"Focusing until {ends:%H:%M}" if ends else "Focusing")
            self.focus_bar.set_value(round(100 * q.focus_progress()), "")
        else:
            self.countdown.setText(format_countdown(s.focus_minutes * 60))
            self.focus_status.setText("Pick a length and start")
            self.focus_bar.set_value(0, "")
        self.presets.set_value(s.focus_minutes if s.focus_minutes in FOCUS_PRESETS else None)
        self.presets.setEnabled(not running)
        self.focus_start.setVisible(not running)
        self.focus_more.setVisible(running)
        self.focus_stop.setVisible(running)
        self.focus_awake.setChecked(bool(s.focus_keep_awake))
        self._update_focus_tile()

    def _refresh_desktops(self) -> None:
        ctx = self._ctx
        _clear(self.desk_rows)
        d = ctx.desktops
        self.new_desktop.setVisible(d.available)
        if d.available:
            cur = d.current()
            for info in d.desktops():
                row = RowButton(info.label, self.desk_box, number=info.number, trailing="Current" if info.index == cur else "", selected=info.index == cur)
                row.clicked.connect(lambda _c=False, i=info.index: self._switch(i))
                self.desk_rows.addWidget(row)
        else:
            self.desk_rows.addWidget(Caption(ctx.backend_error or "Virtual desktops aren't available", self.desk_box))
        _clear(self.ws_rows)
        spaces = ctx.repo.workspaces()
        for ws in spaces:
            n = ws.item_count()
            row = RowButton(ws.name, self.ws_box, icon=ws.icon if icons.has(ws.icon) else "layers", detail=f"{n} item{'s' if n != 1 else ''}", trailing="Launch")
            row.setAccessibleName(f"Launch {ws.name}")
            row.clicked.connect(lambda _c=False, w=ws: self._launch(w))
            self.ws_rows.addWidget(row)
        if not spaces:
            self.ws_rows.addWidget(Caption("No workspaces yet. Make one in the app to open a whole set of apps in one go.", self.ws_box))
        for lay in (self.desk_rows, self.ws_rows):
            for i in range(lay.count()):
                w = lay.itemAt(i).widget()
                if isinstance(w, Caption):
                    w.setWordWrap(True)

    def _on_setting(self, key: str) -> None:
        if not self.isVisible():
            return
        if key in ("keep_awake", "dock_mode", "dock_enabled", "hotkeys_enabled"):
            self._update_tiles()
        elif key in ("focus_minutes", "focus_keep_awake"):
            self._update_focus()

    # ================================================================== actions
    def _toggle_mute(self) -> None:
        self.quick.toggle_mute()
        self._update_audio()

    def _on_dark(self, on: bool) -> None:
        if not self.quick.set_dark_mode(on):
            self._ctx.toast("Windows didn't accept the colour mode change", "warning")
        self._update_tiles()

    def _switch(self, index: int) -> None:
        try:
            self._ctx.desktops.switch(index, "dock")
        except Exception as err:  # noqa: BLE001 - DesktopError text is user-facing
            self._notify(str(err), "error")

    def _new_desktop(self) -> None:
        try:
            index = self._ctx.desktops.create("")
        except Exception as err:  # noqa: BLE001
            self._notify(str(err), "error")
            return
        self._notify(f"Created desktop {index + 1}", "success")

    def _launch(self, ws: Any) -> None:
        launcher = self._ctx.workspaces
        if launcher is None:
            return
        self.dismiss()
        try:
            if not launcher.launch(ws):
                self._notify("Another workspace is still launching", "info")
        except Exception as err:  # noqa: BLE001 - WorkspaceError text is user-facing
            self._notify(str(err), "error")

    def _open_deck(self) -> None:
        self.dismiss()
        QTimer.singleShot(80, self._ctx.events.toggle_deck.emit)

    def _open_app(self) -> None:
        self.dismiss(restore_focus=False)
        if self._ctx.window is not None:
            self._ctx.window.show_main()

    def _notify(self, text: str, kind: str) -> None:
        actions = self._ctx.actions
        if actions is not None:
            actions.notify(text, kind)
        else:
            self._ctx.toast(text, kind)

    # ================================================================== show / hide
    def toggle(self) -> None:
        """Open beside the dock, or close."""
        if self.isVisible() and not self._closing:
            self.dismiss()
        else:
            self.open()

    def dock_rect(self) -> Rect | None:
        """The dock's card on screen when it is showing."""
        dock = self._ctx.dock
        if dock is None or not dock.isVisible():
            return None
        pos, size = dock.card_pos(), dock.card_size()
        return Rect(pos.x(), pos.y(), size.width(), size.height())

    def target(self) -> tuple[QPoint, str]:
        """Where the card goes (top-left, screen coordinates) and the side it slides towards."""
        dock = self.dock_rect()
        anchor = QPoint(dock.x + 10, dock.y + 10) if dock is not None else QCursor.pos()
        screen = screen_at(anchor)
        geo = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        area = Rect(geo.x(), geo.y(), geo.width(), geo.height())
        rect, side = place_panel(dock, (CARD_W, CARD_H), area, gap=DOCK_GAP)
        return QPoint(rect.x, rect.y), side

    def open(self) -> None:
        """Slide out beside the dock and take the keyboard."""
        top_left, self.side = self.target()
        end = top_left - QPoint(SHADOW, SHADOW)
        self._previous = self.foreground_probe()
        self.show_tab(self._ctx.settings.quick_tab, remember=False, animate=False)
        self.quick.start_sampling()
        if self.current_tab() == "controls" or not self.quick.brightness_known:
            self.quick.refresh_brightness()
            self.quick.audio(refresh=True)
            self._refresh_tab(self.current_tab())
        dx, dy = {"right": (-SLIDE, 0), "left": (SLIDE, 0), "down": (0, -SLIDE), "up": (0, SLIDE)}[self.side]
        moving = animations.motion_enabled() and not self.isVisible()
        self.move(end + QPoint(dx, dy) if moving else end)
        self.present()
        if moving:
            animations.slide(self, None, end, SLIDE_MS)
        else:
            self.move(end)
        self.raise_()
        self.activateWindow()
        self.tabs[self.current_tab()].setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        hotkeys = self._ctx.hotkeys
        if hotkeys is not None and self._esc_id is None:
            self._esc_id = hotkeys.grab_temporary("Esc", self.dismiss)
        self._armed = not self.mouse_probe()
        self._was_active = False
        self._outside.start()
        dock = self._ctx.dock
        if dock is not None and hasattr(dock, "bar"):
            dock.bar.set_panel_open(True)

    def dismiss(self, restore_focus: bool = True) -> None:  # type: ignore[override]
        """Close, release Esc and give the keyboard back to the window you were in."""
        if not self.isVisible() or self._closing:
            return
        had_focus = self.isActiveWindow()
        self._release()
        super().dismiss()
        if restore_focus and had_focus and self._previous:
            self.restore_focus(self._previous)
        self._previous = None

    def _release(self) -> None:
        self._outside.stop()
        self.quick.stop_sampling()
        if self._esc_id is not None and self._ctx.hotkeys is not None:
            self._ctx.hotkeys.release_temporary(self._esc_id)
        self._esc_id = None
        dock = self._ctx.dock
        if dock is not None and hasattr(dock, "bar"):
            dock.bar.set_panel_open(False)

    def hideEvent(self, event: Any) -> None:  # noqa: N802
        self._release()
        super().hideEvent(event)

    def _check_outside(self) -> None:
        if QApplication.activePopupWidget() is not None:
            return
        down = self.mouse_probe()
        if not down:
            self._armed = True
            return
        pos = QCursor.pos()
        if not self._armed or self.geometry().contains(pos):
            return
        dock = self._ctx.dock
        if dock is not None and dock.isVisible() and dock.geometry().contains(pos):
            return  # the dock's own button toggles the panel
        self.dismiss(restore_focus=False)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        if event.type() == QEvent.Type.ActivationChange:
            if self.isActiveWindow():
                self._was_active = True
            elif self._was_active and self.isVisible() and QApplication.activePopupWidget() is None and QApplication.activeWindow() is None:
                # Another app took the keyboard (a click elsewhere, Alt+Tab).
                QTimer.singleShot(0, self, self._dismiss_if_inactive)
        super().changeEvent(event)

    def _dismiss_if_inactive(self) -> None:
        if not self.isActiveWindow():
            self.dismiss(restore_focus=False)

    # ================================================================== keyboard
    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        key, mods = event.key(), event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        if key == Qt.Key.Key_Escape:
            self.dismiss()
            return
        if ctrl and key in (Qt.Key.Key_Tab, Qt.Key.Key_PageDown):
            self.step_tab(1)
            return
        if ctrl and key in (Qt.Key.Key_Backtab, Qt.Key.Key_PageUp):
            self.step_tab(-1)
            return
        if ctrl and Qt.Key.Key_1 <= key <= Qt.Key.Key_4:
            keys = [k for k, _l, _i in PANEL_TABS]
            self.show_tab(keys[key - Qt.Key.Key_1])
            self.tabs[self.current_tab()].setFocus(Qt.FocusReason.TabFocusReason)
            return
        focus = QApplication.focusWidget()
        if isinstance(focus, RailButton) and key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.step_tab(-1 if key == Qt.Key.Key_Up else 1)
            return
        super().keyPressEvent(event)

    def event(self, event: QEvent) -> bool:
        # Ctrl+Tab would otherwise move the focus instead of reaching keyPressEvent.
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            if event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.keyPressEvent(event)
                return True
        return super().event(event)

    # ================================================================== paint
    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(CARD_W + 2 * SHADOW, CARD_H + 2 * SHADOW)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        pal = theme.palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.paint_card(p)
        card = self.card_rect()
        rail = QRectF(card.left(), card.top(), RAIL_W, card.height())
        clip = QPainterPath()
        clip.addRoundedRect(card.adjusted(1, 1, -1, -1), self.radius - 1, self.radius - 1)
        p.save()
        p.setClipPath(clip)
        p.fillRect(rail, QColor(pal.surface_alt if not pal.is_dark else pal.surface))
        p.restore()
        pen = QPen(QColor(pal.border))
        pen.setWidthF(1.0)
        p.setPen(pen)
        p.drawLine(QPointF(rail.right() + 0.5, card.top() + 1), QPointF(rail.right() + 0.5, card.bottom() - 1))
        p.end()
