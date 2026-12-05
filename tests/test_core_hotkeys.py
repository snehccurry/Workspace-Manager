"""Shortcut parsing, canonical text, Win32 codes and conflict detection."""

from __future__ import annotations

import pytest

from wsm.core import hotkeys
from wsm.core.actions import DEFAULT_BINDINGS, FIXED_ACTIONS
from wsm.core.hotkeys import MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, MOD_SHIFT, MOD_WIN, HotkeyError


@pytest.mark.parametrize(
    ("text", "canonical"),
    [
        ("ctrl+alt+right", "Ctrl+Alt+Right"),
        ("Alt + Ctrl + 1", "Ctrl+Alt+1"),
        ("shift+win+ctrl+f5", "Ctrl+Shift+Win+F5"),
        ("control+option+escape", "Ctrl+Alt+Esc"),
        ("meta+ctrl+pgdn", "Ctrl+Win+PageDown"),
        ("ctrl+alt+numpad7", "Ctrl+Alt+Num7"),
        ("ctrl+alt+plus", "Ctrl+Alt+="),
        ("F13", "F13"),
        ("pause", "Pause"),
        ("shift+f2", "Shift+F2"),
    ],
)
def test_normalize_canonical_order_and_aliases(text: str, canonical: str) -> None:
    assert hotkeys.normalize(text) == canonical


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("", "Empty"),
        ("   ", "Empty"),
        ("ctrl+", "plus key"),
        ("ctrl+alt", "Add a key"),
        ("ctrl+a+b", "Only one key"),
        ("ctrl+ctrl+a", "twice"),
        ("a", "Add Ctrl"),
        ("shift+a", "Shift alone"),
        ("ctrl+banana", "Unknown key"),
    ],
)
def test_parse_rejects_with_reason(text: str, reason: str) -> None:
    with pytest.raises(HotkeyError, match=reason):
        hotkeys.parse(text)


def test_normalize_keeps_unbound_empty() -> None:
    assert hotkeys.normalize("") == ""
    assert hotkeys.is_valid("")
    assert hotkeys.is_valid("Ctrl+Alt+M")
    assert not hotkeys.is_valid("Ctrl+Nope")


def test_win32_codes() -> None:
    flags, vk = hotkeys.parse("Ctrl+Alt+Right").win32()
    assert flags == MOD_NOREPEAT | MOD_CONTROL | MOD_ALT
    assert vk == 0x27
    flags, vk = hotkeys.parse("Shift+Win+F1").win32()
    assert flags == MOD_NOREPEAT | MOD_SHIFT | MOD_WIN
    assert vk == 0x70
    assert hotkeys.parse("Ctrl+Alt+5").win32()[1] == ord("5")


def test_parts_and_str() -> None:
    hk = hotkeys.parse("win+shift+ctrl+k")
    assert hk.parts() == ["Ctrl", "Shift", "Win", "K"]
    assert str(hk) == "Ctrl+Shift+Win+K"


def test_defaults_are_valid_and_conflict_free() -> None:
    for action, text in DEFAULT_BINDINGS.items():
        assert hotkeys.is_valid(text), action
    assert hotkeys.find_conflicts(DEFAULT_BINDINGS) == {}
    assert set(DEFAULT_BINDINGS) == {a for a, _ in FIXED_ACTIONS}


def test_duplicate_conflict_names_the_other_action() -> None:
    found = hotkeys.find_conflicts({"next": "Ctrl+Alt+Right", "deck": "alt+ctrl+right"}, {"next": "Next desktop", "deck": "Deck"})
    assert [c.kind for c in found["next"]] == ["duplicate"]
    assert found["next"][0].message == "Also used by Deck"
    assert found["deck"][0].other == "next"
    assert found["deck"][0].level == "error"


def test_reserved_conflict() -> None:
    found = hotkeys.find_conflicts({"next": "Ctrl+Win+Right"})
    assert found["next"][0].kind == "reserved"
    assert "Windows" in found["next"][0].message


def test_altgr_warning_only_on_altgr_layouts() -> None:
    bindings = {"desktop:1": "Ctrl+Alt+1", "next": "Ctrl+Alt+Right", "dock": "Ctrl+Alt+Win+Q"}
    assert hotkeys.find_conflicts(bindings) == {}
    found = hotkeys.find_conflicts(bindings, altgr_layout=True)
    assert set(found) == {"desktop:1"}
    assert found["desktop:1"][0].level == "warning"


def test_invalid_and_empty_bindings_are_skipped() -> None:
    assert hotkeys.find_conflicts({"a": "", "b": "nonsense+", "c": ""}) == {}
