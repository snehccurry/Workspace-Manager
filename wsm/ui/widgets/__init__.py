"""Workspace Manager widget kit — import everything from here::

    from wsm.ui.widgets import Button, Card, ChipGroup, TextField, ...

Conventions shared by every widget:

* Colours are read from ``theme.current().palette`` at paint time, so widgets follow theme
  switches without rebuilding.
* Programmatic setters (``set_value``, ``set_mask``, ``set_time_str`` …) never emit the
  change signal; user interaction does. (Qt-native ``toggled`` on Toggle/Checkbox is the
  exception — use ``clicked`` for user-only changes.)
* Custom focusable widgets show a 2 px accent focus ring (offset 2 px) only for keyboard focus.
"""

from __future__ import annotations

from wsm.ui.widgets.banner import BANNER_TONES, InlineBanner
from wsm.ui.widgets.buttons import SIZES as BUTTON_SIZES
from wsm.ui.widgets.buttons import VARIANTS as BUTTON_VARIANTS
from wsm.ui.widgets.buttons import Button, IconButton, LinkButton
from wsm.ui.widgets.card import Card
from wsm.ui.widgets.checkbox import Checkbox
from wsm.ui.widgets.chips import Chip, ChipGroup, DayChips, SegmentedControl, normalize_options
from wsm.ui.widgets.empty_state import EmptyState, IconMedallion
from wsm.ui.widgets.inputs import (
    FieldFrame,
    Slider,
    Stepper,
    TextArea,
    TextField,
    TimeField,
    WheelGuard,
    install_wheel_guard,
    style_completer,
)
from wsm.ui.widgets.labels import (
    BADGE_TONES,
    Badge,
    Caption,
    ElidedLabel,
    Heading,
    Kbd,
    Label,
    Micro,
    SectionHeader,
)
from wsm.ui.widgets.list_row import ListRow
from wsm.ui.widgets.menu import Menu, is_windows_11, round_window_corners
from wsm.ui.widgets.page import PageHeader, PageScroll
from wsm.ui.widgets.popover import Popover
from wsm.ui.widgets.popup import PRIORITIES, FloatingPanel, PopupStack, compute_layout, paint_shadow
from wsm.ui.widgets.progress_ring import ProgressRing
from wsm.ui.widgets.select import Select
from wsm.ui.widgets.settings_row import Divider, SettingsGroup, SettingsRow
from wsm.ui.widgets.sheet import ConfirmSheet, SheetContent, SheetHost
from wsm.ui.widgets.toast import TOAST_KINDS, ToastHost
from wsm.ui.widgets.toggle import Toggle

__all__ = [
    "BADGE_TONES",
    "BANNER_TONES",
    "BUTTON_SIZES",
    "BUTTON_VARIANTS",
    "PRIORITIES",
    "TOAST_KINDS",
    "Badge",
    "Button",
    "Caption",
    "Card",
    "Checkbox",
    "Chip",
    "ChipGroup",
    "ConfirmSheet",
    "DayChips",
    "Divider",
    "ElidedLabel",
    "EmptyState",
    "FieldFrame",
    "FloatingPanel",
    "Heading",
    "IconButton",
    "IconMedallion",
    "InlineBanner",
    "Kbd",
    "Label",
    "LinkButton",
    "ListRow",
    "Menu",
    "Micro",
    "PageHeader",
    "PageScroll",
    "Popover",
    "PopupStack",
    "ProgressRing",
    "SectionHeader",
    "SegmentedControl",
    "Select",
    "SettingsGroup",
    "SettingsRow",
    "SheetContent",
    "SheetHost",
    "Slider",
    "Stepper",
    "TextArea",
    "TextField",
    "TimeField",
    "ToastHost",
    "Toggle",
    "WheelGuard",
    "compute_layout",
    "install_wheel_guard",
    "is_windows_11",
    "normalize_options",
    "paint_shadow",
    "round_window_corners",
    "style_completer",
]
