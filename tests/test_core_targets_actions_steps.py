"""Desktop targets, action ids and macro steps (all pure)."""

from __future__ import annotations

import pytest

from wsm.core import actions, steps, targets
from wsm.core.targets import TargetError

NAMES = ["Code", "Browser", "", "Bridge"]


# --------------------------------------------------------------------------- targets


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        ("1", 0),
        (2, 1),
        ("#4", 3),
        ("code", 0),
        ("BROWSER", 1),
        ("Desktop 3", 2),
        ("bro", 1),
        ("next", 2),
        ("prev", 0),
        ("previous", 0),
    ],
)
def test_resolve(target: object, expected: int) -> None:
    assert targets.resolve(target, NAMES, 1) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("target", "message"),
    [
        ("", "No desktop"),
        ("9", "no desktop 9"),
        ("0", "no desktop 0"),
        ("br", "could be Browser, Bridge"),
        ("zzz", "No desktop is called"),
        ("last", "no previous desktop"),
    ],
)
def test_resolve_errors(target: str, message: str) -> None:
    with pytest.raises(TargetError, match=message):
        targets.resolve(target, NAMES, 1)


def test_resolve_last_uses_previous() -> None:
    assert targets.resolve("last", NAMES, 1, previous=3) == 3
    assert targets.resolve("back", NAMES, 1, previous=0) == 0


def test_resolve_duplicate_names_need_a_number() -> None:
    with pytest.raises(TargetError, match="More than one"):
        targets.resolve("code", ["Code", "code"], 0)


def test_resolve_no_desktops() -> None:
    with pytest.raises(TargetError):
        targets.resolve("1", [], 0)


def test_step_index_wrap_and_clamp() -> None:
    assert targets.step_index(2, 3, 1, True) == 0
    assert targets.step_index(0, 3, -1, True) == 2
    assert targets.step_index(2, 3, 1, False) == 2
    assert targets.step_index(0, 3, -1, False) == 0
    assert targets.resolve("next", ["a", "b"], 1, wrap=False) == 1


def test_display_name() -> None:
    assert targets.display_name(0, "  ") == "Desktop 1"
    assert targets.display_name(4, " Music ") == "Music"
    assert targets.display_name(1, None) == "Desktop 2"


# --------------------------------------------------------------------------- actions


def test_macro_action_ids() -> None:
    aid = actions.macro_action(12)
    assert aid == "macro:12"
    assert actions.macro_id_of(aid) == 12
    assert actions.macro_id_of("macro:x") is None
    assert actions.macro_id_of("next") is None
    assert actions.is_action_id("next")
    assert actions.is_action_id("macro:3")
    assert not actions.is_action_id("teleport")


def test_action_labels() -> None:
    assert actions.action_label("next") == "Next desktop"
    assert actions.action_label("desktop:4") == "Switch to desktop 4"
    assert actions.action_label("macro:3", {3: "Go live"}) == "Macro: Go live"
    assert actions.action_label("macro:9") == "Macro"
    assert actions.action_label("other") == "other"


def test_effective_bindings_overlay() -> None:
    eff = actions.effective_bindings({"next": "", "macro:1": "Ctrl+Alt+G"})
    assert eff["next"] == ""
    assert eff["prev"] == actions.DEFAULT_BINDINGS["prev"]
    assert eff["macro:1"] == "Ctrl+Alt+G"


def test_action_groups_cover_every_fixed_action() -> None:
    grouped = [a for _title, ids in actions.ACTION_GROUPS for a in ids]
    assert sorted(grouped) == sorted(a for a, _ in actions.FIXED_ACTIONS)


# --------------------------------------------------------------------------- steps


@pytest.mark.parametrize("kind", steps.STEP_ORDER)
def test_new_step_has_defaults(kind: str) -> None:
    step = steps.new_step(kind)
    assert step["type"] == kind
    for f in steps.STEP_TYPES[kind].fields:
        assert f.key in step


def test_validate_step_reports_problems() -> None:
    assert steps.validate_step("nope") == ["Not a step"]
    assert "Unknown step type" in steps.validate_step({"type": "fly"})[0]
    assert steps.validate_step(steps.new_step("launch")) == ["Program is empty"]
    assert steps.validate_step({"type": "launch", "path": "notepad"}) == []
    assert steps.validate_step({"type": "keys", "keys": "ctrl+banana"})[0].startswith("Keys:")
    assert steps.validate_step({"type": "url", "url": "github.com"}) == []
    assert steps.validate_step({"type": "url", "url": "https://"}) == ["Address: not a web address"]
    assert steps.validate_step({"type": "wait", "ms": 70_000}) == ["Milliseconds: 0–60000 ms"]
    assert steps.validate_step({"type": "wait", "ms": "5"}) == ["Milliseconds: 0–60000 ms"]
    assert steps.validate_step({"type": "move_window", "target": "2", "follow": "yes"}) == ["Go with it: expected on or off"]
    assert steps.validate_step({"type": "command", "command": "git pull"}) == []


def test_clean_step_strips_normalizes_and_drops_unknown_fields() -> None:
    cleaned = steps.clean_step({"type": "url", "url": "  example.com/docs ", "junk": 1})
    assert cleaned == {"type": "url", "url": "https://example.com/docs"}
    keys = steps.clean_step({"type": "keys", "keys": "shift+ctrl+t"})
    assert keys["keys"] == "Ctrl+Shift+T"


def test_normalize_url() -> None:
    assert steps.normalize_url("github.com") == "https://github.com"
    assert steps.normalize_url("http://x.org") == "http://x.org"
    assert steps.normalize_url("mailto:a@b.c") == "mailto:a@b.c"
    assert steps.normalize_url("ms-settings:display") == "ms-settings:display"
    assert steps.normalize_url("  ") == ""


@pytest.mark.parametrize(
    ("step", "text"),
    [
        ({"type": "launch", "path": "C:\\Program Files\\Code\\Code.exe", "args": "--new-window"}, "Launch Code.exe --new-window"),
        ({"type": "url", "url": "www.github.com/snehccurry"}, "Open github.com/snehccurry"),
        ({"type": "folder", "path": "C:\\Users\\me\\Projects\\"}, "Open folder Projects"),
        ({"type": "command", "command": "git pull"}, "Run git pull"),
        ({"type": "keys", "keys": "Ctrl+Shift+T"}, "Press Ctrl+Shift+T"),
        ({"type": "text", "text": "hello"}, "Type “hello”"),
        ({"type": "switch", "target": "2"}, "Switch to desktop 2"),
        ({"type": "switch", "target": "last"}, "Switch to the last desktop"),
        ({"type": "move_window", "target": "next", "follow": True}, "Move window to the next desktop and follow"),
        ({"type": "move_window", "target": "Music", "follow": False}, "Move window to desktop Music"),
        ({"type": "obs_scene", "scene": "Live"}, "OBS scene “Live”"),
        ({"type": "workspace", "name": "Coding"}, "Launch workspace Coding"),
        ({"type": "wait", "ms": 1500}, "Wait 1.5 s"),
    ],
)
def test_describe_step(step: dict, text: str) -> None:
    assert steps.describe_step(step) == text


def test_describe_step_shortens_long_text() -> None:
    text = steps.describe_step({"type": "command", "command": "x" * 200})
    assert len(text) <= 48
    assert text.endswith("…")
