"""The ``wsm`` command line (direct mode on the fake backend) and the demo-data seeder."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from conftest import FAKE_NOW
from tools.seed_demo import DEMO_DESKTOPS, DEMO_MACROS, seed_demo
from wsm import cli
from wsm.core import analytics as an
from wsm.data.repository import Repository


@pytest.fixture(autouse=True)
def _qt_app(qapp: Any) -> None:
    """The CLI makes a QCoreApplication when there is none; give it the test QApplication."""


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = cli.main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


def test_parser_reference() -> None:
    parser = cli.build_parser()
    for argv, command in (
        (["list"], "list"),
        (["switch", "2"], "switch"),
        (["move-window", "3", "--follow"], "move-window"),
        (["rename", "1", "Code"], "rename"),
        (["remove", "2", "--yes"], "remove"),
        (["stats", "--days", "30"], "stats"),
        (["--json", "next"], "next"),
    ):
        assert parser.parse_args(argv).command == command
    assert parser.parse_args(["move-window", "3", "--follow"]).follow is True
    assert parser.parse_args(["pin", "--app"]).app is True
    with pytest.raises(SystemExit):
        parser.parse_args(["switch"])


def test_no_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys)
    assert code == cli.EXIT_USAGE and "usage: wsm" in out


def test_list_and_current(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "list")
    assert code == 0
    assert out.splitlines() == ["● 1  Code", "  2  Browser", "  3  Music"]
    code, out, _ = run(capsys, "current")
    assert out.strip() == "1  Code"
    code, out, _ = run(capsys, "--json", "list")
    assert json.loads(out)["desktops"][2]["name"] == "Music"


def test_switch_records_history(capsys: pytest.CaptureFixture[str], data_dir: Path) -> None:
    code, out, _ = run(capsys, "switch", "mus")
    assert code == 0 and out.strip() == "Switched to 3 · Music"
    repo = Repository(data_dir / "wsm.db")
    try:
        assert [(s.to_index, s.to_name, s.source) for s in repo.switches(datetime.now().date(), datetime.now().date())] == [(2, "Music", "cli")]
    finally:
        repo.close()


def test_tracking_off_is_respected(capsys: pytest.CaptureFixture[str], data_dir: Path) -> None:
    (data_dir / "settings.json").write_text(json.dumps({"tracking_enabled": False}), encoding="utf-8")
    assert run(capsys, "next")[0] == 0
    repo = Repository(data_dir / "wsm.db")
    try:
        assert repo.switch_count() == 0
    finally:
        repo.close()


def test_errors_and_exit_codes(capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = run(capsys, "switch", "nowhere")
    assert code == cli.EXIT_FAIL and "No desktop is called" in err
    code, out, _ = run(capsys, "--json", "switch", "9")
    assert code == cli.EXIT_FAIL and json.loads(out)["ok"] is False
    code, _, err = run(capsys, "macro", "Go live")
    assert code == cli.EXIT_NO_APP and "isn't running" in err
    code, _, err = run(capsys, "remove", "2")  # stdin isn't a terminal under pytest
    assert code == cli.EXIT_USAGE and "--yes" in err


def test_desktop_management(capsys: pytest.CaptureFixture[str]) -> None:
    # Each direct call starts a fresh fake backend, so every command stands alone.
    assert run(capsys, "new", "Chat")[1].strip() == "Created 4 · Chat"
    assert run(capsys, "rename", "browser", "Web")[1].strip() == "Renamed desktop 2 to Web"
    assert run(capsys, "remove", "music", "--yes")[1].strip() == "Removed 3 · Music; its windows moved next door"


def test_stats_without_history(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "stats")
    assert code == 0 and "No history yet" in out


def test_stats_summary(capsys: pytest.CaptureFixture[str], data_dir: Path) -> None:
    repo = Repository(data_dir / "wsm.db")
    try:
        seed_demo(repo, datetime.now().replace(microsecond=0), days=20)
    finally:
        repo.close()
    code, out, _ = run(capsys, "stats", "--days", "7")
    assert code == 0
    assert out.startswith("Workspace Manager — the last 7 days")
    for heading in ("Desktop switches", "Time tracked", "Time saved (est.)", "assumes 2 s per action", "Time per desktop", "How you switched"):
        assert heading in out
    code, out, _ = run(capsys, "--json", "stats", "--days", "1")
    data = json.loads(out)
    assert data["days"] == 1 and data["seconds_per_action_assumed"] == 2
    assert {"switches", "tracked_seconds", "estimated_seconds_saved", "streak_days", "time_per_desktop"} <= set(data)


# --------------------------------------------------------------------------- seed_demo


def test_seed_demo_is_deterministic_and_bounded(tmp_path: Path) -> None:
    def seeded(name: str) -> tuple[dict[str, int], Repository]:
        repo = Repository(tmp_path / f"{name}.db")
        return seed_demo(repo, FAKE_NOW, days=30), repo

    counts_a, a = seeded("a")
    counts_b, b = seeded("b")
    try:
        assert counts_a == counts_b
        assert counts_a["macros"] == len(DEMO_MACROS) == 9
        assert counts_a["workspaces"] == 2
        assert counts_a["switches"] > 100 and counts_a["spans"] > 50 and counts_a["actions"] > 10
        start = FAKE_NOW.date() - timedelta(days=40)
        switches = a.switches(start, FAKE_NOW.date())
        assert all(s.at <= FAKE_NOW for s in switches)
        assert all(s.at.tzinfo is None for s in switches)
        assert {s.to_name for s in switches} <= set(DEMO_DESKTOPS)
        spans = a.spans(start, FAKE_NOW.date())
        assert all(s.ended_at <= FAKE_NOW and s.seconds > 0 for s in spans)
        actions = a.actions(start, FAKE_NOW.date())
        summary = an.summarize(spans, switches, actions, start, FAKE_NOW.date())
        assert summary.saved_seconds > 0 and summary.active_days >= 15
        assert a.kv_get("tip_rename_dismissed") is True
        assert [w.name for w in a.workspaces()] == ["Coding", "Streaming"]
        for m in a.macros():
            from wsm.core.steps import validate_step

            assert all(validate_step(s) == [] for s in m.steps), m.name
    finally:
        a.close()
        b.close()


def test_seed_demo_can_skip_macros(tmp_path: Path, qapp: Any) -> None:
    repo = Repository(tmp_path / "x.db")
    try:
        counts = seed_demo(repo, FAKE_NOW, days=3, with_macros=False, with_workspaces=False)
        assert counts["macros"] == 0 and counts["workspaces"] == 0
        assert repo.macros() == []
    finally:
        repo.close()
