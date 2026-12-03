"""UI smoke tests: every page, the dock, the macro deck, the HUD, the recorder, onboarding and the
tray icon — built on the fake backend, rendered offscreen with ``grab()``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QWidget

from conftest import FAKE_NOW
from tools.seed_demo import seed_demo
from wsm.context import AppContext
from wsm.core.models import Macro
from wsm.platform.desktops import FakeBackend
from wsm.ui.main_window import PAGE_KEYS


def _render(widget: QWidget) -> None:
    pix = widget.grab()
    assert not pix.isNull() and pix.width() > 0 and pix.height() > 0


@pytest.fixture
def shown(ctx: AppContext, qtbot: Any) -> AppContext:
    ctx.window.resize(1180, 760)
    ctx.window.show_main(activate=False)
    qtbot.waitExposed(ctx.window)
    return ctx


@pytest.mark.parametrize("theme_name", ["dark", "light"])
def test_every_page_builds_and_renders(shown: AppContext, theme_name: str) -> None:
    ctx = shown
    seed_demo(ctx.repo, FAKE_NOW, days=30)
    ctx.settings.update(theme=theme_name)
    ctx.events.data_changed.emit("all")
    for key in PAGE_KEYS:
        ctx.window.show_page(key)
        assert ctx.window.current_page() == key
        page = ctx.window.page(key)
        if hasattr(page, "refresh"):
            page.refresh()
        _render(page)
    _render(ctx.window)


def test_empty_state_pages(shown: AppContext) -> None:
    for key in PAGE_KEYS:
        ctx_page = shown.window.page(key)
        shown.window.show_page(key)
        _render(ctx_page)


def test_desktops_page_follows_the_backend(shown: AppContext, backend: FakeBackend) -> None:
    page = shown.window.page("desktops")
    shown.window.show_page("desktops")
    page.switch_to(2)
    assert backend.current() == 2
    backend.names.append("Notes")
    shown.desktops.refresh()
    page.refresh()
    _render(page)


def test_insights_ranges_and_export(shown: AppContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from wsm.ui import dialogs

    seed_demo(shown.repo, FAKE_NOW, days=40)
    page = shown.window.page("insights")
    shown.window.show_page("insights")
    for days in (7, 30):
        page.set_range(days)
        page.refresh()
        _render(page)
    target = tmp_path / "switches.csv"
    monkeypatch.setattr(dialogs, "get_save_path", lambda *_a, **_k: str(target))
    page._export("switches")
    assert target.read_text(encoding="utf-8-sig").startswith("time,from_desktop")
    json_target = tmp_path / "all.json"
    monkeypatch.setattr(dialogs, "get_save_path", lambda *_a, **_k: str(json_target))
    page._export("json")
    assert '"macros"' in json_target.read_text(encoding="utf-8")


def test_shortcut_page_refuses_conflicts(shown: AppContext) -> None:
    page = shown.window.page("shortcuts")
    shown.window.show_page("shortcuts")
    before = shown.settings.hotkeys["deck"]
    page.set_binding("deck", "Ctrl+Alt+Right")  # already "Next desktop"
    assert shown.settings.hotkeys["deck"] == before
    page.set_binding("deck", "Ctrl+Alt+J")
    assert shown.settings.hotkeys["deck"] == "Ctrl+Alt+J"
    page.set_binding("deck", "")
    assert shown.settings.hotkeys["deck"] == ""


def test_shortcut_recorder(qtbot: Any) -> None:
    from wsm.ui.shortcut_recorder import ShortcutRecorder

    listening: list[bool] = []
    rec = ShortcutRecorder("Ctrl+Alt+M", on_listen=listening.append)
    qtbot.addWidget(rec)
    rec.show()
    recorded: list[str] = []
    refused: list[str] = []
    rec.recorded.connect(recorded.append)
    rec.refused.connect(refused.append)
    rec.start()
    assert rec.is_listening() and listening == [True]
    qtbot.keyClick(rec, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
    assert recorded == ["Ctrl+Alt+K"]
    assert not rec.is_listening() and rec.value() == "Ctrl+Alt+K"
    rec.start()
    qtbot.keyClick(rec, Qt.Key.Key_Escape)
    assert not rec.is_listening() and rec.value() == "Ctrl+Alt+K"
    rec.start()
    qtbot.keyClick(rec, Qt.Key.Key_Backspace)
    assert recorded[-1] == "" and rec.value() == ""
    rec.start()
    qtbot.keyClick(rec, Qt.Key.Key_Q)  # no modifier
    assert refused
    rec.stop()
    _render(rec)


def test_dock(ctx: AppContext, backend: FakeBackend, qtbot: Any) -> None:
    dock = ctx.dock
    ctx.dock.apply_mode()
    assert dock.isVisible()
    assert len(dock.bar.items()) == 3 and dock.bar.current() == 0
    _render(dock)
    switched: list[str] = []
    ctx.desktops.current_changed.connect(lambda _a, _b, s: switched.append(s))
    dock.bar.activated.emit(2)
    assert backend.current() == 2 and switched == ["dock"]
    assert dock.bar.current() == 2
    for key, value in (("dock_show_names", False), ("dock_show_numbers", False), ("dock_collapsed", True)):
        ctx.settings.update(**{key: value})
        _render(dock)
    ctx.settings.update(dock_mode="autohide")
    qtbot.waitUntil(lambda: not dock.isVisible(), timeout=2000)  # fades out
    ctx.events.summon_dock.emit(True)
    assert dock.isVisible() and dock.summoned
    ctx.settings.update(dock_enabled=False)
    qtbot.waitUntil(lambda: not dock.isVisible(), timeout=2000)


def test_dock_drag_saves_position(ctx: AppContext) -> None:
    ctx.dock.apply_mode()
    ctx.dock.move(ctx.dock.pos() + QPoint(40, 30))
    ctx.dock.bar.drag_finished.emit()
    saved = ctx.repo.kv_get("dock_position")
    assert isinstance(saved, dict) and {"x", "y"} <= set(saved)


def test_macro_deck(ctx: AppContext, qtbot: Any) -> None:
    deck = ctx.deck
    deck.open()
    assert deck.isVisible() and deck.empty.isVisible()
    _render(deck)
    deck.dismiss()
    mid = ctx.repo.save_macro(Macro(0, "Wait", "clock", "teal", [{"type": "wait", "ms": 20}]))
    ctx.events.data_changed.emit("macros")
    ctx.events.toggle_deck.emit()
    assert deck.isVisible() and deck.grid.isVisible()
    assert deck.grid.macro_at_slot(0).id == mid  # type: ignore[union-attr]
    _render(deck)
    for size in ("3x2", "8x4"):
        ctx.settings.update(deck_size=size)
        _render(deck)
    with qtbot.waitSignal(ctx.macros.finished, timeout=2000) as sig:
        deck.grid.key_clicked.emit(mid)  # the deck closes first, then the macro runs
    assert sig.args[1] is True
    qtbot.waitUntil(lambda: not deck.isVisible(), timeout=2000)
    ctx.events.toggle_deck.emit()
    assert deck.isVisible()
    ctx.events.toggle_deck.emit()
    qtbot.waitUntil(lambda: not deck.isVisible(), timeout=2000)


def test_hud(ctx: AppContext) -> None:
    ctx.hud.show_desktop(2, "Browser")
    assert ctx.hud.text() == "2 · Browser"
    _render(ctx.hud)
    ctx.hud.show_message("Pinned to all desktops", "success")
    assert ctx.hud.text() == "Pinned to all desktops"
    _render(ctx.hud)


def test_macro_editor_validates_and_saves(shown: AppContext) -> None:
    from wsm.ui.pages.macro_editor import MacroEditorSheet

    sheet = MacroEditorSheet(shown)
    shown.window.show_sheet(sheet)
    assert sheet.save() is False  # no name, no steps
    sheet.name.setText("Docs")
    sheet.steps.add_step("url")
    assert sheet.save() is False  # the address is still empty
    sheet.steps.rows[0].editors["url"].put("docs.python.org")
    assert sheet.save() is True
    saved = shown.repo.macros()
    assert [m.name for m in saved] == ["Docs"]
    assert saved[0].steps == [{"type": "url", "url": "https://docs.python.org"}]
    _render(sheet)


def test_workspace_editor_and_templates(shown: AppContext) -> None:
    page = shown.window.page("workspaces")
    shown.window.show_page("workspaces")
    page.from_template("Coding")
    _render(shown.window)
    shown.window.close_sheet()


def test_onboarding_renames_and_finishes(ctx: AppContext, backend: FakeBackend) -> None:
    from wsm.ui.overlays.onboarding import STEPS, OnboardingSheet

    ctx.settings.update(onboarded=False)
    backend.names[:] = ["", "", ""]
    ctx.desktops.refresh()
    sheet = OnboardingSheet(ctx)
    ctx.window.show_main(activate=False)
    ctx.window.show_sheet(sheet)
    for i in range(len(STEPS)):
        sheet.go(i)
        _render(sheet)
    sheet.go(1)
    sheet.name_fields[0][1].setText("Code")
    sheet.name_fields[2][1].setText("  Music ")
    sheet.next.click()
    assert backend.names == ["Code", "", "Music"]
    assert sheet.step() == 2
    sheet.next.click()
    assert ctx.settings.onboarded is True


def test_first_start_shows_onboarding(ctx: AppContext) -> None:
    from wsm import app as appmod

    ctx.settings.update(onboarded=False)
    ctx.window.show_main(activate=False)
    appmod.after_show(ctx)
    assert ctx.window.has_sheet()


def test_tray_pixmaps() -> None:
    from wsm.ui import tray

    for number in (1, 9, 12):
        for size in tray.ICON_SIZES:
            pix = tray.render_tray_pixmap(size, number)
            assert pix.width() == size and not pix.isNull()
            img = pix.toImage()
            assert img.pixelColor(size // 2, size // 2) != QColor(0, 0, 0, 0)
    assert not tray.tray_icon_for(3).isNull()


def test_tray_menu(ctx: AppContext) -> None:
    from wsm.ui.tray import Tray

    t = Tray(ctx)
    t.rebuild_menu()
    t.refresh(force=True)
    assert "Code" in t.tooltip()


def test_theme_and_accent_switching(ctx: AppContext) -> None:
    from wsm.ui import theme

    for name in ("light", "dark"):
        ctx.settings.update(theme=name)
        assert theme.palette() is not None
    for accent in ("indigo", "sky"):
        ctx.settings.update(accent=accent)
    ctx.settings.update(animations=False)
    from wsm.ui import animations

    assert animations.motion_enabled() is False


def test_self_test_passes(qapp: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from wsm.selftest import _ENV, run_self_test

    for key in (*_ENV, "WSM_DATA_DIR"):  # restored after the test
        monkeypatch.setenv(key, __import__("os").environ.get(key, ""))
    report = tmp_path / "report.txt"
    assert run_self_test([str(report)]) == 0, report.read_text(encoding="utf-8")
    text = report.read_text(encoding="utf-8")
    assert text.rstrip().endswith("PASSED") and "ok    page insights" in text
