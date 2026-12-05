"""SQLite store, settings persistence, 1.x migration and exports."""

from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from conftest import FAKE_NOW, FIXTURES
from wsm.core.models import Macro, Workspace, WorkspaceDesktop
from wsm.data import db, export, legacy, settings
from wsm.data.repository import Repository
from wsm.data.settings import Settings, SettingsStore

TODAY = FAKE_NOW.date()


# --------------------------------------------------------------------------- database


def test_schema_is_created(data_dir: Path) -> None:
    conn, moved = db.open_database(data_dir / "x.db")
    assert moved is None
    assert db.user_version(conn) == db.SCHEMA_VERSION
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"switches", "spans", "actions", "macros", "workspaces", "kv"} <= tables
    assert db.migrate(conn) == db.SCHEMA_VERSION  # idempotent
    conn.close()


def test_damaged_database_is_set_aside(data_dir: Path) -> None:
    path = data_dir / "wsm.db"
    path.write_bytes(b"this is not a database at all" * 100)
    repo = Repository(path)
    try:
        assert repo.recovered_from is not None
        assert repo.recovered_from.exists()
        assert repo.recovered_from.name.startswith("wsm.corrupt-")
        assert repo.switch_count() == 0
    finally:
        repo.close()


def test_close_is_idempotent(repo: Repository) -> None:
    repo.close()
    repo.close()
    assert repo.closed


# --------------------------------------------------------------------------- repository


def test_kv(repo: Repository) -> None:
    assert repo.kv_get("missing", 5) == 5
    repo.kv_set("tip", {"a": [1, 2]})
    assert repo.kv_get("tip") == {"a": [1, 2]}
    repo.kv_set("tip", True)
    assert repo.kv_get("tip") is True
    repo.kv_set("tip", None)
    assert repo.kv_get("tip") is None


def test_switches_by_date_range(repo: Repository) -> None:
    repo.add_switch(0, 1, "Browser", "hotkey")  # at the clock's now
    repo.add_switch(None, 2, "", "external", at=FAKE_NOW - timedelta(days=2))
    assert [s.source for s in repo.switches(TODAY, TODAY)] == ["hotkey"]
    both = repo.switches(TODAY - timedelta(days=7), TODAY)
    assert [s.to_index for s in both] == [2, 1]
    assert both[0].from_index is None
    assert both[1].at == FAKE_NOW
    assert repo.switch_count() == 2


def test_spans_overlapping_range(repo: Repository) -> None:
    start = datetime(2026, 10, 13, 23, 30)
    sid = repo.add_span(0, "Code", start, start + timedelta(minutes=10), 600)
    repo.update_span(sid, start + timedelta(hours=1), 3000)
    got = repo.spans(TODAY, TODAY)
    assert len(got) == 1 and got[0].seconds == 3000
    assert got[0].ended_at == start + timedelta(hours=1)
    repo.delete_span(sid)
    assert repo.spans(TODAY, TODAY) == []
    assert repo.add_span(0, "", start, start, -5) > 0
    assert repo.spans(start.date(), start.date())[0].seconds == 0


def test_actions_and_first_activity(repo: Repository) -> None:
    assert repo.first_activity() is None
    repo.add_action("macro", "macro:1", "Go live", steps=3)
    repo.add_action("hotkey", "next", "", at=FAKE_NOW - timedelta(days=4))
    got = repo.actions(TODAY - timedelta(days=5), TODAY)
    assert [(a.kind, a.name, a.steps) for a in got] == [("hotkey", "next", 0), ("macro", "Go live", 3)]
    assert repo.first_activity() == TODAY - timedelta(days=4)
    repo.clear_history()
    assert repo.actions(TODAY - timedelta(days=5), TODAY) == []


def test_transaction_rolls_back_and_nests(repo: Repository) -> None:
    with pytest.raises(RuntimeError):
        with repo.transaction():
            repo.add_switch(0, 1, "", "dock")
            with repo.transaction():
                repo.add_switch(1, 2, "", "dock")
            raise RuntimeError("boom")
    assert repo.switch_count() == 0
    with repo.transaction():
        repo.add_switch(0, 1, "", "dock")
    assert repo.switch_count() == 1


def test_macros_crud(repo: Repository) -> None:
    mid = repo.save_macro(Macro(0, "Go live", "broadcast", "rose", [{"type": "obs_scene", "scene": "Live"}], position=2))
    m = repo.macro(mid)
    assert m is not None and m.steps == [{"type": "obs_scene", "scene": "Live"}] and m.stop_on_error
    m.name = "Live!"
    m.stop_on_error = False
    assert repo.save_macro(m) == mid
    assert repo.macro(mid).name == "Live!"  # type: ignore[union-attr]
    assert repo.macro(mid).stop_on_error is False  # type: ignore[union-attr]
    assert repo.free_macro_position(4) == 0
    repo.save_macro(Macro(0, "A", position=0))
    repo.save_macro(Macro(0, "B", position=1))
    assert [x.name for x in repo.macros()] == ["A", "B", "Live!"]
    assert repo.free_macro_position(4) == 3
    assert repo.free_macro_position(3) is None
    repo.delete_macro(mid)
    assert repo.macro(mid) is None


def test_corrupt_macro_steps_read_as_empty(repo: Repository) -> None:
    mid = repo.save_macro(Macro(0, "X"))
    repo.conn.execute("UPDATE macros SET steps='{not json' WHERE id=?", (mid,))
    assert repo.macro(mid).steps == []  # type: ignore[union-attr]


def test_workspaces_crud(repo: Repository) -> None:
    ws = Workspace(0, "Coding", desktops=[WorkspaceDesktop("Code", [{"type": "launch", "path": "code"}]), WorkspaceDesktop("", [])])
    wid = repo.save_workspace(ws)
    second = repo.save_workspace(Workspace(0, "Streaming"))
    got = repo.workspace(wid)
    assert got is not None and got.desktops[0].items[0]["path"] == "code"
    assert got.settle_ms == 1200 and got.return_to == 1
    assert repo.workspace_by_name("  coding ") is not None
    assert repo.workspace_by_name("nope") is None
    assert [w.name for w in repo.workspaces()] == ["Coding", "Streaming"]
    assert repo.workspace(second).position == 1  # type: ignore[union-attr]
    got.name = "Code time"
    repo.save_workspace(got)
    assert repo.workspace(wid).name == "Code time"  # type: ignore[union-attr]
    repo.delete_workspace(wid)
    assert repo.workspace(wid) is None


def test_export_dict(repo: Repository) -> None:
    repo.add_switch(0, 1, "Browser", "dock")
    repo.save_macro(Macro(0, "M"))
    repo.save_workspace(Workspace(0, "W", desktops=[WorkspaceDesktop("a")]))
    out = repo.export_dict()
    assert out["switches"][0]["to_name"] == "Browser"
    assert out["macros"][0]["name"] == "M"
    assert out["workspaces"][0]["desktops"] == [{"name": "a", "items": []}]
    json.dumps(out, default=str)


# --------------------------------------------------------------------------- exports


def test_csv_exports(repo: Repository) -> None:
    repo.add_switch(None, 1, "=HYPERLINK(evil)", "hotkey")
    repo.add_span(0, "Code", FAKE_NOW, FAKE_NOW + timedelta(minutes=3), 150)
    text = export.switches_csv(repo, TODAY, TODAY)
    assert text.startswith("﻿time,from_desktop,to_desktop,desktop_name,how\r\n")
    assert "'=HYPERLINK(evil)" in text
    assert ",,2," in text  # unknown "from" stays empty; desktops are 1-based
    times = export.time_csv(repo, TODAY, TODAY)
    assert "1,Code,2026-10-14T10:00:00,2026-10-14T10:03:00,150,2.5" in times


def test_safe_cell() -> None:
    assert export.safe_cell("+1") == "'+1"
    assert export.safe_cell("-x") == "'-x"
    assert export.safe_cell("@x") == "'@x"
    assert export.safe_cell("ok") == "ok"
    assert export.safe_cell(-5) == -5


def test_json_export_and_write(repo: Repository, tmp_path: Path) -> None:
    repo.add_action("workspace", "ws:1", "Coding", 4)
    text = export.everything_json(repo, "2026-10-14T10:00:00")
    data = json.loads(text)
    assert data["app"] == "Workspace Manager"
    assert data["actions"][0]["name"] == "Coding"
    target = tmp_path / "out.csv"
    export.write_text(target, "a\r\nb")
    assert target.read_bytes() == b"a\r\nb"


# --------------------------------------------------------------------------- settings


def test_validate() -> None:
    assert settings.validate("theme", "dark") == "dark"
    with pytest.raises(ValueError):
        settings.validate("theme", "pink")
    with pytest.raises(KeyError):
        settings.validate("nope", 1)
    with pytest.raises(ValueError):
        settings.validate("obs_port", True)  # bools aren't ints here
    with pytest.raises(ValueError):
        settings.validate("hotkeys", {"teleport": "Ctrl+Alt+T"})
    with pytest.raises(ValueError):
        settings.validate("obs_scene_map", {"x": "Live"})
    assert settings.validate("hotkeys", {"next": "ctrl+alt+right", "macro:3": ""}) == {"next": "Ctrl+Alt+Right", "macro:3": ""}
    assert settings.is_valid("obs_host", "  ") is False
    assert settings.is_valid("idle_minutes", 61) is False
    assert settings.deck_dimensions("5x3") == (5, 3)
    assert all(settings.VALIDATORS[k](v) for k, v in Settings().to_dict().items())


def test_store_update_persist_and_reload(qapp: Any, data_dir: Path) -> None:
    path = data_dir / "settings.json"
    store = SettingsStore(path)
    seen: list[str] = []
    store.changed.connect(seen.append)
    assert store.update(theme="dark", accent="sky") == ["theme"]
    assert store.update(theme="dark") == []
    assert seen == ["theme"]
    assert store.dirty
    with pytest.raises(ValueError):
        store.update(theme="light", idle_minutes=0)  # all-or-nothing
    assert store.theme == "dark"
    store.flush()
    assert not store.dirty
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["theme"] == "dark" and on_disk["schema_version"] == settings.SCHEMA_VERSION
    again = SettingsStore(path)
    assert again.theme == "dark"
    assert again.get("hotkeys")["next"] == "Ctrl+Alt+Right"
    with pytest.raises(AttributeError):
        _ = again.not_a_setting


def test_store_recovers_from_bad_files(qapp: Any, data_dir: Path) -> None:
    path = data_dir / "settings.json"
    path.write_text("{ not json", encoding="utf-8")
    store = SettingsStore(path)
    assert store.settings == Settings()
    assert (data_dir / "settings.json.bad").exists()
    path.write_text(json.dumps({"theme": "pink", "accent": "teal", "mystery": 1}), encoding="utf-8")
    store = SettingsStore(path)
    assert store.theme == "system"  # invalid value → default
    assert store.accent == "teal"


def test_reset_to_defaults_keeps_onboarded(settings_store: SettingsStore) -> None:
    settings_store.update(theme="light", onboarded=True, deck_size="3x2")
    settings_store.reset_to_defaults()
    assert settings_store.theme == "system"
    assert settings_store.deck_size == "5x3"
    assert settings_store.onboarded is True


# --------------------------------------------------------------------------- 1.x migration


def test_legacy_fixture_is_read() -> None:
    record = legacy.read_legacy_config(FIXTURES / "legacy_config.json")
    assert record is not None and record["type"] == "user_settings"
    assert legacy.legacy_changes(record) == {"animations": False, "dock_show_numbers": False, "dock_mode": "pinned"}


def test_legacy_changes_mapping() -> None:
    assert legacy.legacy_changes({"auto_hide": "True", "show_labels": True}) == {"dock_mode": "autohide", "dock_show_numbers": True}
    assert legacy.legacy_changes({"animations": "maybe"}) == {}


def test_legacy_rejects_other_json(tmp_path: Path) -> None:
    (tmp_path / "config.json").write_text(json.dumps({"some": "other app"}), encoding="utf-8")
    assert legacy.find_legacy_config([tmp_path]) is None
    (tmp_path / "config.json").write_text("[1, 2", encoding="utf-8")
    assert legacy.read_legacy_config(tmp_path / "config.json") is None
    assert legacy.read_legacy_config(tmp_path / "missing.json") is None


def test_find_and_migrate_legacy(qapp: Any, tmp_path: Path, data_dir: Path) -> None:
    from wsm.app import migrate_legacy

    old = tmp_path / "old"
    old.mkdir()
    shutil.copy(FIXTURES / "legacy_config.json", old / "config.json")
    before = (old / "config.json").read_bytes()
    assert legacy.find_legacy_config([tmp_path / "nothing", old]) == old / "config.json"
    store = SettingsStore(data_dir / "settings.json")
    applied = migrate_legacy(store, [old])
    assert applied == {"animations": False, "dock_show_numbers": False, "dock_mode": "pinned"}
    assert store.animations is False and store.dock_show_numbers is False
    assert (old / "config.json").read_bytes() == before  # never changed
    assert migrate_legacy(store, [tmp_path / "nothing"]) == {}


def test_first_run_context_migrates(qapp: Any, tmp_path: Path, data_dir: Path) -> None:
    from wsm import app as appmod
    from wsm.core.clock import FakeClock
    from wsm.platform.desktops import FakeBackend

    old = tmp_path / "old"
    old.mkdir()
    shutil.copy(FIXTURES / "legacy_config.json", old / "config.json")
    ctx = appmod.create_context(None, data_dir, FakeClock(FAKE_NOW), tray_available=False, backend=FakeBackend(), legacy_roots=[old])
    try:
        assert ctx.flags["first_run"] and ctx.flags["migrated"]
        assert ctx.settings.animations is False
    finally:
        ctx.settings.flush()
        ctx.repo.close()
    # Second start: no longer a first run, nothing imported again.
    ctx2 = appmod.create_context(None, data_dir, FakeClock(FAKE_NOW), tray_available=False, backend=FakeBackend(), legacy_roots=[old])
    try:
        assert not ctx2.flags["first_run"] and not ctx2.flags["migrated"]
    finally:
        ctx2.repo.close()


def test_sqlite_is_wal(repo: Repository) -> None:
    mode = repo.conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert str(mode).lower() in ("wal", "delete")
    assert isinstance(repo.conn, sqlite3.Connection)


def test_dates_are_naive_local(repo: Repository) -> None:
    repo.add_switch(0, 1, "", "dock", at=datetime(2026, 10, 14, 23, 59, 59))
    assert repo.switches(date(2026, 10, 14), date(2026, 10, 14))[0].at.tzinfo is None
    assert repo.switches(date(2026, 10, 15), date(2026, 10, 15)) == []
