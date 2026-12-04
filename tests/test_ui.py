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


def _panel_fixture(ctx: AppContext) -> Any:
    from wsm.ui.overlays.quick_panel import CARD_H, CARD_W

    panel = ctx.panel
    assert panel.sizeHint().width() > CARD_W and panel.sizeHint().height() > CARD_H
    return panel


def test_quick_panel_opens_beside_the_dock(ctx: AppContext, qtbot: Any) -> None:
    from wsm.ui.overlays.base import SHADOW

    panel = _panel_fixture(ctx)
    ctx.dock.apply_mode()
    assert ctx.dock.bar.panel_rect() is not None
    with qtbot.waitSignal(ctx.events.toggle_panel):
        ctx.dock.bar.panel_requested.emit()  # the dock's button
    assert panel.isVisible() and ctx.dock.bar.panel_open
    qtbot.waitUntil(lambda: panel.pos() + QPoint(SHADOW, SHADOW) == panel.target()[0], timeout=2000)  # slid in
    dock = panel.dock_rect()
    card = panel.card_pos()
    assert dock is not None
    if panel.side == "right":
        assert card.x() >= dock.right and card.y() == dock.y
    assert ctx.quick.sampling  # live usage only while open
    for key in ("controls", "performance", "focus", "desktops"):
        panel.show_tab(key)
        assert panel.current_tab() == key
        _render(panel)
    assert ctx.settings.quick_tab == "desktops"  # remembered
    ctx.events.toggle_panel.emit()
    qtbot.waitUntil(lambda: not panel.isVisible(), timeout=2000)
    assert not ctx.quick.sampling and not ctx.dock.bar.panel_open
    panel.open()
    assert panel.current_tab() == "desktops"
    panel.dismiss()


def test_quick_panel_without_the_dock_uses_the_screen_edge(ctx: AppContext) -> None:
    panel = _panel_fixture(ctx)
    ctx.settings.update(dock_enabled=False)
    ctx.dock.hide()
    assert panel.dock_rect() is None
    panel.open()
    assert panel.side == "left"
    panel.dismiss()


@pytest.mark.parametrize("theme_name", ["dark", "light"])
def test_quick_panel_controls_act(ctx: AppContext, theme_name: str) -> None:
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent

    ctx.settings.update(theme=theme_name)
    panel = _panel_fixture(ctx)
    system = ctx.quick.system
    ctx.dock.apply_mode()
    ctx.settings.update(quick_tab="controls")
    panel.open()
    assert all(t.isVisibleTo(panel) for t in panel.all_tiles())
    panel.tile_awake.click()
    assert ctx.settings.keep_awake and system.awake
    panel.tile_dark.click()
    assert system.dark is False
    panel.tile_autohide.click()
    assert ctx.settings.dock_mode == "autohide"
    panel.tile_keys.click()
    assert ctx.settings.hotkeys_enabled is False
    panel.tile_focus.click()
    assert ctx.quick.timer.running and panel.tile_focus.isChecked()
    panel.tile_focus.click()
    assert not ctx.quick.timer.running
    panel.tile_mute.click()
    assert system.vol == (42, True) and panel.tile_mute.state_text() == "Muted"
    panel.volume.slider.setValue(70)
    assert system.vol == (70, False)
    assert panel.bright.isVisibleTo(panel)
    panel.bright.slider.valueReleased.emit(30)  # released at the slider's current value
    assert system.bright == panel.bright.slider.value()
    _render(panel)
    # Keyboard: Ctrl+Tab moves to the next tab, Esc closes.
    panel.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier))
    assert panel.current_tab() == "performance"
    panel.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_4, Qt.KeyboardModifier.ControlModifier))
    assert panel.current_tab() == "desktops"
    panel.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    assert panel._closing or not panel.isVisible()  # noqa: SLF001


def test_quick_panel_hides_what_the_pc_cannot_do(ctx: AppContext) -> None:
    panel = _panel_fixture(ctx)
    system = ctx.quick.system
    system.vol = system.bright = system.dark = system.batt = system.gpu_busy = None
    system.mode = None
    system.plans = system.plans[:1]
    ctx.quick.refresh_brightness()
    ctx.settings.update(quick_tab="controls")
    panel.open()
    assert not panel.tile_mute.isVisibleTo(panel) and not panel.tile_dark.isVisibleTo(panel)
    assert not panel.volume.isVisibleTo(panel) and not panel.bright.isVisibleTo(panel)
    panel.show_tab("performance")
    assert panel.cpu.isVisibleTo(panel) and panel.memory.isVisibleTo(panel)
    assert not panel.gpu.isVisibleTo(panel) and not panel.battery.isVisibleTo(panel)
    assert not panel.power_label.isVisibleTo(panel)
    _render(panel)
    panel.dismiss()


def test_quick_panel_power_and_desktops(ctx: AppContext, backend: FakeBackend) -> None:
    from wsm.core.quick import BALANCED_SCHEME, POWER_MODES

    panel = _panel_fixture(ctx)
    system = ctx.quick.system
    ctx.settings.update(quick_tab="performance")
    panel.open()
    assert panel.power_modes.isVisibleTo(panel) and panel.power_modes.value() == POWER_MODES[1][0]
    panel.power_modes.valueChanged.emit(POWER_MODES[0][0])
    assert system.mode == POWER_MODES[0][0]
    system.plan = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
    ctx.quick.power_changed.emit()
    assert panel.plans_box.isVisibleTo(panel) and panel.plans.count() == 3
    panel.plans.itemAt(0).widget().click()
    assert system.plan == BALANCED_SCHEME
    panel.show_tab("desktops")
    assert panel.desk_rows.count() == 3
    panel.desk_rows.itemAt(1).widget().click()
    assert backend.current() == 1
    panel.new_desktop.click()
    assert backend.count() == 4 and panel.desk_rows.count() == 4
    panel.dismiss()


def test_panel_action_and_command(ctx: AppContext) -> None:
    from wsm.services.commands import app_command

    toggled: list[int] = []
    ctx.events.toggle_panel.connect(lambda: toggled.append(1))
    assert ctx.actions.run("panel")
    assert app_command(ctx, {"cmd": "panel"})["ok"]
    assert toggled == [1, 1]
    ctx.settings.update(dock_panel_button=False)
    assert ctx.dock.bar.panel_rect() is None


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
