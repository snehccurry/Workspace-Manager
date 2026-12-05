"""Main-window pages (see ``ui.main_window``).

``PAGES`` lists ``(key, label, icon, shortcut)`` in sidebar order; the page classes live in their
own modules and are imported lazily by the main window.
"""

from __future__ import annotations

__all__ = ["PAGES", "PAGE_KEYS", "page_label"]

#: (key, sidebar label, icon name, shortcut) in sidebar order.
PAGES: tuple[tuple[str, str, str, str], ...] = (
    ("desktops", "Desktops", "desktops", "Ctrl+1"),
    ("macros", "Macro deck", "bolt", "Ctrl+2"),
    ("workspaces", "Workspaces", "layers", "Ctrl+3"),
    ("shortcuts", "Shortcuts", "keyboard", "Ctrl+4"),
    ("insights", "Insights", "chart", "Ctrl+5"),
    ("settings", "Settings", "settings", "Ctrl+6"),
)

PAGE_KEYS: tuple[str, ...] = tuple(p[0] for p in PAGES)


def page_label(key: str) -> str:
    """Human label for a page key ("insights" → "Insights")."""
    for k, label, _icon, _sc in PAGES:
        if k == key:
            return label
    raise KeyError(key)
