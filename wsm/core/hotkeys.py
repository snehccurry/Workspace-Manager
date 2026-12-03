"""Keyboard shortcuts as plain data: parsing, canonical text, Win32 codes and conflict detection.

A shortcut is stored as text such as ``"Ctrl+Alt+Right"``: modifiers in the fixed order
Ctrl, Alt, Shift, Win, then exactly one key. This module is pure (no Qt), so the settings
validator, the command line, the recorder widget and the tests all share one definition.

Conflict detection (:func:`find_conflicts`) reports, per action:

* ``duplicate`` — another Workspace Manager action uses the same shortcut (error);
* ``reserved``  — Windows itself uses it (e.g. Win+Tab, Ctrl+Win+Left) (error);
* ``altgr``     — a Ctrl+Alt+<character> shortcut while the keyboard layout has an AltGr key,
  where Ctrl+Alt types characters such as ``@`` or ``€`` (warning; only with ``altgr_layout``).

A shortcut that another *program* has already registered can only be found by trying to register
it, so that is reported by the hotkey service at run time (``in_use``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

__all__ = [
    "MODIFIERS",
    "KEY_NAMES",
    "Hotkey",
    "HotkeyError",
    "Conflict",
    "parse",
    "normalize",
    "is_valid",
    "find_conflicts",
    "RESERVED",
    "MOD_ALT",
    "MOD_CONTROL",
    "MOD_SHIFT",
    "MOD_WIN",
    "MOD_NOREPEAT",
]

#: Canonical modifier order.
MODIFIERS: tuple[str, ...] = ("Ctrl", "Alt", "Shift", "Win")

_MOD_ALIASES = {
    "ctrl": "Ctrl",
    "control": "Ctrl",
    "ctl": "Ctrl",
    "alt": "Alt",
    "option": "Alt",
    "shift": "Shift",
    "win": "Win",
    "windows": "Win",
    "meta": "Win",
    "super": "Win",
    "cmd": "Win",
}

# Win32 RegisterHotKey modifier flags.
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_MOD_FLAGS = {"Ctrl": MOD_CONTROL, "Alt": MOD_ALT, "Shift": MOD_SHIFT, "Win": MOD_WIN}


def _build_keys() -> dict[str, int]:
    keys: dict[str, int] = {}
    for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        keys[c] = ord(c)
    for d in "0123456789":
        keys[d] = ord(d)
    for n in range(1, 25):
        keys[f"F{n}"] = 0x6F + n  # F1 = 0x70
    for n in range(10):
        keys[f"Num{n}"] = 0x60 + n
    keys.update(
        {
            "Left": 0x25,
            "Up": 0x26,
            "Right": 0x27,
            "Down": 0x28,
            "Space": 0x20,
            "Enter": 0x0D,
            "Tab": 0x09,
            "Esc": 0x1B,
            "Backspace": 0x08,
            "Home": 0x24,
            "End": 0x23,
            "PageUp": 0x21,
            "PageDown": 0x22,
            "Insert": 0x2D,
            "Delete": 0x2E,
            "Pause": 0x13,
            "PrintScreen": 0x2C,
            "NumMultiply": 0x6A,
            "NumAdd": 0x6B,
            "NumSubtract": 0x6D,
            "NumDecimal": 0x6E,
            "NumDivide": 0x6F,
            ";": 0xBA,
            "=": 0xBB,
            ",": 0xBC,
            "-": 0xBD,
            ".": 0xBE,
            "/": 0xBF,
            "`": 0xC0,
            "[": 0xDB,
            "\\": 0xDC,
            "]": 0xDD,
            "'": 0xDE,
        }
    )
    return keys


#: Key name → Windows virtual-key code.
KEY_NAMES: dict[str, int] = _build_keys()

_KEY_ALIASES = {
    "escape": "Esc",
    "return": "Enter",
    "del": "Delete",
    "ins": "Insert",
    "pgup": "PageUp",
    "pgdn": "PageDown",
    "pagedown": "PageDown",
    "pageup": "PageUp",
    "arrowleft": "Left",
    "arrowright": "Right",
    "arrowup": "Up",
    "arrowdown": "Down",
    "spacebar": "Space",
    "prtsc": "PrintScreen",
    "printscreen": "PrintScreen",
    "plus": "=",
    "minus": "-",
    "comma": ",",
    "period": ".",
    "slash": "/",
    "semicolon": ";",
    "backslash": "\\",
    "quote": "'",
    "backquote": "`",
    "grave": "`",
}
_KEY_LOOKUP = {k.lower(): k for k in KEY_NAMES}

#: Keys that are fine without a modifier (they type nothing and few programs use them).
_STANDALONE_OK = frozenset({f"F{n}" for n in range(13, 25)} | {"Pause"})

#: Characters a Ctrl+Alt (= AltGr) combination may type on non-US layouts.
_ALTGR_SENSITIVE = frozenset(
    set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789") | {";", "=", ",", "-", ".", "/", "`", "[", "\\", "]", "'"}
)


class HotkeyError(ValueError):
    """The text is not a valid shortcut; ``str(err)`` is a short, user-facing reason."""


@dataclass(frozen=True)
class Hotkey:
    """A parsed shortcut: a set of modifiers and one key."""

    modifiers: frozenset[str]
    key: str

    def text(self) -> str:
        """Canonical text, e.g. ``"Ctrl+Alt+Right"``."""
        mods = [m for m in MODIFIERS if m in self.modifiers]
        return "+".join([*mods, self.key])

    def __str__(self) -> str:
        return self.text()

    def parts(self) -> list[str]:
        """Modifiers then key, for drawing key caps."""
        return [m for m in MODIFIERS if m in self.modifiers] + [self.key]

    def win32(self) -> tuple[int, int]:
        """``(modifier flags, virtual-key code)`` for ``RegisterHotKey`` (MOD_NOREPEAT included)."""
        flags = MOD_NOREPEAT
        for m in self.modifiers:
            flags |= _MOD_FLAGS[m]
        return flags, KEY_NAMES[self.key]


def _canonical_key(token: str) -> str:
    t = token.strip()
    if not t:
        raise HotkeyError("Missing key")
    low = t.lower()
    if low in _KEY_ALIASES:
        return _KEY_ALIASES[low]
    if low in _KEY_LOOKUP:
        return _KEY_LOOKUP[low]
    if low.startswith("numpad") and low[6:].isdigit():
        return f"Num{int(low[6:])}"
    raise HotkeyError(f"Unknown key “{t}”")


def parse(text: str) -> Hotkey:
    """Parse ``"ctrl + alt + right"`` → ``Hotkey({Ctrl, Alt}, "Right")``.

    Raises :class:`HotkeyError` for empty text, unknown names, two keys, a modifier with no key,
    or a plain character key without any modifier.
    """
    if not isinstance(text, str) or not text.strip():
        raise HotkeyError("Empty shortcut")
    raw = text.strip()
    # A trailing "+" key ("Ctrl++") is written with the "=" key name instead.
    tokens = [t.strip() for t in raw.split("+")]
    if any(t == "" for t in tokens):
        raise HotkeyError("Use “=” for the plus key")
    mods: set[str] = set()
    key: str | None = None
    for tok in tokens:
        alias = _MOD_ALIASES.get(tok.lower())
        if alias is not None:
            if alias in mods:
                raise HotkeyError(f"{alias} appears twice")
            mods.add(alias)
            continue
        if key is not None:
            raise HotkeyError("Only one key can follow the modifiers")
        key = _canonical_key(tok)
    if key is None:
        raise HotkeyError("Add a key after the modifiers")
    if not mods and key not in _STANDALONE_OK:
        raise HotkeyError("Add Ctrl, Alt, Shift or Win")
    if mods == {"Shift"} and key not in _STANDALONE_OK and not key.startswith("F"):
        raise HotkeyError("Shift alone would block typing; add Ctrl, Alt or Win")
    return Hotkey(frozenset(mods), key)


def normalize(text: str) -> str:
    """Canonical text for *text* (raises :class:`HotkeyError`); ``""`` stays ``""`` (unbound)."""
    if text == "":
        return ""
    return parse(text).text()


def is_valid(text: str) -> bool:
    """True for ``""`` (unbound) or a parseable shortcut."""
    if text == "":
        return True
    try:
        parse(text)
    except HotkeyError:
        return False
    return True


#: Shortcuts Windows (or the shell) owns, with what they do. Registering them either fails or
#: breaks a system feature, so the shortcut editor refuses them.
RESERVED: dict[str, str] = {
    "Alt+Tab": "Windows switches apps with it",
    "Alt+Shift+Tab": "Windows switches apps with it",
    "Alt+F4": "Windows closes windows with it",
    "Alt+Esc": "Windows cycles windows with it",
    "Ctrl+Esc": "Windows opens Start with it",
    "Ctrl+Shift+Esc": "Windows opens Task Manager with it",
    "Win+Tab": "Windows opens Task View with it",
    "Ctrl+Win+Left": "Windows switches desktops with it",
    "Ctrl+Win+Right": "Windows switches desktops with it",
    "Ctrl+Win+D": "Windows creates a desktop with it",
    "Ctrl+Win+F4": "Windows closes the desktop with it",
    "Win+D": "Windows shows the desktop with it",
    "Win+E": "Windows opens File Explorer with it",
    "Win+L": "Windows locks the computer with it",
    "Win+R": "Windows opens Run with it",
    "Win+I": "Windows opens Settings with it",
    "Win+S": "Windows opens Search with it",
    "Win+V": "Windows opens the clipboard with it",
    "Win+X": "Windows opens the Quick Link menu with it",
    "Win+A": "Windows opens Quick Settings with it",
    "Win+N": "Windows opens notifications with it",
    "Win+Left": "Windows snaps windows with it",
    "Win+Right": "Windows snaps windows with it",
    "Win+Up": "Windows maximizes windows with it",
    "Win+Down": "Windows minimizes windows with it",
    "Win+Shift+S": "Windows takes screenshots with it",
    "Win+PrintScreen": "Windows takes screenshots with it",
    "Win+.": "Windows opens the emoji panel with it",
    "Win+;": "Windows opens the emoji panel with it",
    "Win+Space": "Windows switches keyboard layouts with it",
    "Win+Shift+Left": "Windows moves windows between monitors with it",
    "Win+Shift+Right": "Windows moves windows between monitors with it",
}


@dataclass(frozen=True)
class Conflict:
    """One problem with an action's shortcut. ``level`` is ``"error"`` or ``"warning"``."""

    kind: str  # duplicate | reserved | altgr
    level: str
    message: str
    other: str | None = None  # the other action id for duplicates


def find_conflicts(
    bindings: Mapping[str, str],
    labels: Mapping[str, str] | None = None,
    *,
    altgr_layout: bool = False,
) -> dict[str, list[Conflict]]:
    """Problems per action id for ``{action id: shortcut text}`` (empty / invalid texts are skipped).

    *labels* maps action ids to human names used in duplicate messages ("Also used by Next desktop").
    *altgr_layout* is True when the active keyboard layout types characters with AltGr (= Ctrl+Alt).
    """
    labels = labels or {}
    canon: dict[str, Hotkey] = {}
    for action, text in bindings.items():
        if not text:
            continue
        try:
            canon[action] = parse(text)
        except HotkeyError:
            continue
    by_text: dict[str, list[str]] = {}
    for action, hk in canon.items():
        by_text.setdefault(hk.text(), []).append(action)
    out: dict[str, list[Conflict]] = {}
    for action, hk in canon.items():
        problems: list[Conflict] = []
        for other in by_text[hk.text()]:
            if other != action:
                name = labels.get(other, other)
                problems.append(Conflict("duplicate", "error", f"Also used by {name}", other))
        reserved = RESERVED.get(hk.text())
        if reserved:
            problems.append(Conflict("reserved", "error", reserved))
        if (
            altgr_layout
            and hk.modifiers >= {"Ctrl", "Alt"}
            and "Win" not in hk.modifiers
            and hk.key in _ALTGR_SENSITIVE
        ):
            problems.append(
                Conflict("altgr", "warning", "Your keyboard layout may type a character with Ctrl+Alt (AltGr) here")
            )
        if problems:
            out[action] = problems
    return out
