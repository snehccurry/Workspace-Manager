"""OverlayWindow: the shared base of the dock, the macro deck, the quick panel and the switch HUD.

A frameless, always-on-top tool window that never takes keyboard focus (so a macro that presses
keys still reaches the window you were using), draws a rounded card with a soft shadow, fades in
and out (when animations are on) and pins itself to every virtual desktop so it follows you when
you switch. ``focusable=True`` (the quick panel) lets it take the keyboard so its controls can be
used with Tab, the arrow keys and Esc.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPaintEvent, QPen, QScreen
from PySide6.QtWidgets import QWidget

from wsm.ui import animations, theme
from wsm.ui.widgets._common import fill_rounded
from wsm.ui.widgets.popup import paint_shadow, reassert_topmost

__all__ = ["OverlayWindow", "SHADOW", "clamp_to_screen", "screen_at"]

log = logging.getLogger(__name__)

SHADOW = 14
FADE_MS = 140


def screen_at(pos: QPoint) -> QScreen | None:
    """The screen under *pos* (else the primary screen)."""
    return QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()


def clamp_to_screen(rect: QRect, area: QRect) -> QRect:
    """Move *rect* (keeping its size) so it lies inside *area* where possible."""
    x = min(max(rect.x(), area.left()), max(area.left(), area.right() - rect.width() + 1))
    y = min(max(rect.y(), area.top()), max(area.top(), area.bottom() - rect.height() + 1))
    return QRect(x, y, rect.width(), rect.height())


class OverlayWindow(QWidget):
    """Rounded, shadowed, non-activating top-most window. Put content in a layout on ``self``
    with :attr:`SHADOW` px margins (``content_margins()`` adds the inner padding)."""

    radius = 14.0

    def __init__(self, *, pin: Callable[[int], Any] | None = None, padding: int = 8, focusable: bool = False) -> None:
        flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.NoDropShadowWindowHint
        if not focusable:
            flags |= Qt.WindowType.WindowDoesNotAcceptFocus
        super().__init__(None, flags)
        self.focusable = focusable
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, not focusable)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._pin = pin
        self._pinned_hwnd: int | None = None
        self.padding = padding
        self._closing = False
        self._topmost = QTimer(self)
        self._topmost.setInterval(4000)
        self._topmost.timeout.connect(lambda: reassert_topmost(self))

    # ------------------------------------------------------------------ geometry helpers
    def content_margins(self) -> tuple[int, int, int, int]:
        """Layout margins: shadow + padding on every side."""
        m = SHADOW + self.padding
        return m, m, m, m

    def card_rect(self) -> QRectF:
        """The visible card inside the shadow margin."""
        return QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)

    def card_size(self) -> QSize:
        """Size of the visible card."""
        return QSize(max(0, self.width() - 2 * SHADOW), max(0, self.height() - 2 * SHADOW))

    def move_card_to(self, top_left: QPoint) -> None:
        """Move so the *card*'s top-left corner (not the shadow's) is at *top_left*."""
        self.move(top_left - QPoint(SHADOW, SHADOW))

    def card_pos(self) -> QPoint:
        """Top-left corner of the card on screen."""
        return self.pos() + QPoint(SHADOW, SHADOW)

    def place_near_cursor(self, *, above: bool = False, gap: int = 12) -> None:
        """Centre the card horizontally on the pointer, just below it (or above), on its screen."""
        self.adjustSize()
        cursor = QCursor.pos()
        screen = screen_at(cursor)
        area = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        size = self.card_size()
        x = cursor.x() - size.width() // 2
        y = cursor.y() - size.height() - gap if above else cursor.y() + gap
        if not above and y + size.height() > area.bottom():
            y = cursor.y() - size.height() - gap
        card = clamp_to_screen(QRect(x, y, size.width(), size.height()), area.adjusted(8, 8, -8, -8))
        self.move_card_to(card.topLeft())

    # ------------------------------------------------------------------ show / hide
    def present(self) -> None:
        """Show (without activating unless focusable); fade in."""
        self._closing = False
        animations.stop_animations(self)
        if animations.motion_enabled() and not self.isVisible():
            self.setWindowOpacity(0.0)
            self.show()
            animations.fade_in(self, FADE_MS)
        else:
            self.setWindowOpacity(1.0)
            self.show()
        reassert_topmost(self)
        self._topmost.start()
        self._pin_everywhere()

    def dismiss(self) -> None:
        """Fade out, then hide."""
        if not self.isVisible() or self._closing:
            return
        self._closing = True
        self._topmost.stop()
        if animations.motion_enabled():
            animations.fade_out(self, FADE_MS, on_finished=self._finish_hide)
        else:
            self._finish_hide()

    def _finish_hide(self) -> None:
        if self._closing:
            self.hide()
            self.setWindowOpacity(1.0)
        self._closing = False

    def _pin_everywhere(self) -> None:
        if self._pin is None:
            return
        from wsm.platform.windows import native_hwnd

        hwnd = native_hwnd(self)
        if hwnd is None or hwnd == self._pinned_hwnd:
            return
        try:
            if self._pin(hwnd):
                self._pinned_hwnd = hwnd
        except Exception:  # noqa: BLE001 - pinning is a nicety; the overlay works without it
            log.debug("Could not pin the overlay to all desktops", exc_info=True)

    # ------------------------------------------------------------------ paint
    def paint_card(self, p: QPainter) -> None:
        """Shadow + card background + hairline border."""
        pal = theme.palette()
        card = self.card_rect()
        paint_shadow(p, card.adjusted(-SHADOW, -SHADOW, SHADOW, SHADOW), self.radius, SHADOW, blur=18.0, offset_y=5.0)
        fill_rounded(p, card, self.radius, pal.panel)
        pen = QPen(QColor(pal.panel_border))
        pen.setWidthF(1.0)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(card.adjusted(0.5, 0.5, -0.5, -0.5), self.radius, self.radius)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.paint_card(p)
        p.end()
