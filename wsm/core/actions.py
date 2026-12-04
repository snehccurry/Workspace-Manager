"""Global shortcut actions: ids, labels and the default bindings.

An *action id* names something a global shortcut can do: ``desktop:3`` (switch to desktop 3),
``next``, ``prev``, ``last``, ``move_next``, ``move_prev``, ``dock``, ``panel``, ``deck``,
``pin_window`` or ``macro:<id>``. Bindings are stored in settings as ``{action id: shortcut text}``; ``""``
means unbound.
"""

from __future__ import annotations

__all__ = [
    "MAX_DESKTOP_SHORTCUTS",
    "FIXED_ACTIONS",
    "DEFAULT_BINDINGS",
    "ACTION_GROUPS",
    "action_label",
    "is_action_id",
    "macro_action",
    "macro_id_of",
    "effective_bindings",
]

#: Desktops 1–9 get their own "switch to" shortcut.
MAX_DESKTOP_SHORTCUTS = 9

#: (action id, label) for everything except macros, in display order.
FIXED_ACTIONS: tuple[tuple[str, str], ...] = (
    *((f"desktop:{n}", f"Switch to desktop {n}") for n in range(1, MAX_DESKTOP_SHORTCUTS + 1)),
    ("next", "Next desktop"),
    ("prev", "Previous desktop"),
    ("last", "Back to the last desktop"),
    ("move_next", "Move the active window to the next desktop"),
    ("move_prev", "Move the active window to the previous desktop"),
    ("pin_window", "Pin or unpin the active window on all desktops"),
    ("pin_app", "Pin or unpin every window of the active app on all desktops"),
    ("dock", "Show or hide the dock at the cursor"),
    ("panel", "Open or close the quick panel"),
    ("deck", "Open the macro deck"),
)

_LABELS = dict(FIXED_ACTIONS)

#: Shortcuts on a fresh install. Ctrl+Alt combinations stay clear of everything Windows uses.
DEFAULT_BINDINGS: dict[str, str] = {
    **{f"desktop:{n}": f"Ctrl+Alt+{n}" for n in range(1, MAX_DESKTOP_SHORTCUTS + 1)},
    "next": "Ctrl+Alt+Right",
    "prev": "Ctrl+Alt+Left",
    "last": "Ctrl+Alt+Backspace",
    "move_next": "Ctrl+Alt+Shift+Right",
    "move_prev": "Ctrl+Alt+Shift+Left",
    "pin_window": "Ctrl+Alt+P",
    "pin_app": "Ctrl+Alt+Shift+P",
    "dock": "Ctrl+Alt+Space",
    "panel": "Ctrl+Alt+Q",
    "deck": "Ctrl+Alt+M",
}

#: Sections of the Shortcuts page: (title, action ids).
ACTION_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Switch desktops", ("next", "prev", "last", *(f"desktop:{n}" for n in range(1, MAX_DESKTOP_SHORTCUTS + 1)))),
    ("Windows", ("move_next", "move_prev", "pin_window", "pin_app")),
    ("Dock, quick panel & macro deck", ("dock", "panel", "deck")),
)


def macro_action(macro_id: int) -> str:
    """Action id of a macro's shortcut."""
    return f"macro:{int(macro_id)}"


def macro_id_of(action: str) -> int | None:
    """Macro id from ``macro:<id>`` (None for other actions)."""
    if action.startswith("macro:"):
        tail = action[6:]
        if tail.isdigit():
            return int(tail)
    return None


def is_action_id(action: str) -> bool:
    """True for a known fixed action or ``macro:<id>``."""
    return action in _LABELS or macro_id_of(action) is not None


def action_label(action: str, macro_names: dict[int, str] | None = None) -> str:
    """Human label: ``"Next desktop"``, ``"Macro: Stream setup"``."""
    if action in _LABELS:
        return _LABELS[action]
    mid = macro_id_of(action)
    if mid is not None:
        name = (macro_names or {}).get(mid)
        return f"Macro: {name}" if name else "Macro"
    return action


def effective_bindings(stored: dict[str, str]) -> dict[str, str]:
    """The defaults overlaid with what the user stored (``""`` = deliberately unbound)."""
    return {**DEFAULT_BINDINGS, **stored}
