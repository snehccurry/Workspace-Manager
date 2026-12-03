"""Shared pytest fixtures for Workspace Manager.

The environment is forced headless and harmless at import time (before any Qt import):

* ``QT_QPA_PLATFORM=offscreen`` — no windows on screen;
* ``WSM_NO_SINGLE_INSTANCE=1`` — no lock file, no IPC server;
* ``WSM_BACKEND=fake`` — an in-memory desktop backend, fake mouse input and a fake launcher, so
  no test can switch, create, rename or remove a real virtual desktop, move a real window or
  start a program;
* ``WSM_FORCE_TRAY=0`` — no tray icon.

Every test gets its own ``WSM_DATA_DIR`` under ``tmp_path``; the Windows autostart entry and the
1.x config search are patched out so a test can never touch the registry or the user's files.
"""

from __future__ import annotations

import gc
import os
import sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["WSM_NO_SINGLE_INSTANCE"] = "1"
os.environ["WSM_BACKEND"] = "fake"
os.environ["WSM_FORCE_TRAY"] = "0"

from collections.abc import Iterator  # noqa: E402
from datetime import datetime  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import TYPE_CHECKING, Any  # noqa: E402

import pytest  # noqa: E402

from wsm.core.clock import FakeClock  # noqa: E402

if TYPE_CHECKING:
    from wsm.context import AppContext
    from wsm.data.repository import Repository
    from wsm.data.settings import SettingsStore
    from wsm.platform.desktops import FakeBackend

#: Wednesday 2026-10-14 10:00 local — the canonical "now" for tests (naive, like the database).
FAKE_NOW = datetime(2026, 10, 14, 10, 0, 0)

FIXTURES = Path(__file__).parent / "fixtures"


def pytest_collection_finish(session: pytest.Session) -> None:
    """Freeze everything alive after collection so per-test ``gc.collect()`` stays cheap."""
    gc.collect()
    gc.freeze()


@pytest.fixture(autouse=True)
def _qt_hygiene() -> Iterator[None]:
    """After every test: hide popups, delete leftover parentless windows, collect garbage at a
    safe point and run the resulting deferred deletes, then reset the theme."""
    yield
    if "PySide6.QtWidgets" not in sys.modules:
        return
    from PySide6.QtCore import QCoreApplication, QEvent, Qt
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if not isinstance(app, QApplication):
        return
    popup = sys.modules.get("wsm.ui.widgets.popup")
    if popup is not None and hasattr(popup, "PopupStack"):
        popup.PopupStack.reset()
    for w in QApplication.topLevelWidgets():
        if w.windowType() == Qt.WindowType.Popup:
            if w.isVisible():
                w.hide()
        elif w.parent() is None:
            w.hide()
            w.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.freeze()
    theme = sys.modules.get("wsm.ui.theme")
    if theme is not None:
        theme.set_current(None)
    if app.styleSheet():
        app.setStyleSheet("")


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Fresh WSM_DATA_DIR; no registry writes; no search for a real 1.x config.json."""
    data = tmp_path / "wsm-data"
    data.mkdir()
    monkeypatch.setenv("WSM_DATA_DIR", str(data))
    from wsm.data import legacy
    from wsm.platform import autostart

    monkeypatch.setattr(legacy, "_default_roots", lambda: [])
    calls: list[bool] = []

    def fake_set_enabled(enabled: bool, *_a: Any, **_k: Any) -> bool:
        calls.append(bool(enabled))
        return True

    monkeypatch.setattr(autostart, "set_enabled", fake_set_enabled)
    autostart._test_calls = calls  # type: ignore[attr-defined]
    return data


@pytest.fixture
def data_dir(_isolated: Path) -> Path:
    """The per-test data directory (same as WSM_DATA_DIR)."""
    return _isolated


@pytest.fixture
def fake_clock() -> FakeClock:
    """FakeClock at Wednesday 2026-10-14 10:00 (naive)."""
    return FakeClock(FAKE_NOW)


@pytest.fixture
def repo(data_dir: Path, fake_clock: FakeClock) -> Iterator[Repository]:
    """Repository on a temp database file, using the fake clock."""
    from wsm.data.repository import Repository

    repository = Repository(data_dir / "wsm.db", clock=fake_clock)
    yield repository
    repository.close()


@pytest.fixture
def settings_store(qapp: Any, data_dir: Path) -> Iterator[SettingsStore]:
    """SettingsStore on a temp settings.json (flushed at teardown)."""
    from wsm.data.settings import SettingsStore

    store = SettingsStore(data_dir / "settings.json")
    yield store
    store.flush()


@pytest.fixture
def backend() -> FakeBackend:
    """Three named fake desktops, on the first one."""
    from wsm.platform.desktops import FakeBackend

    return FakeBackend(names=["Code", "Browser", "Music"], current_index=0)


@pytest.fixture
def ctx(qapp: Any, data_dir: Path, fake_clock: FakeClock, backend: FakeBackend) -> Iterator[AppContext]:
    """A full app context on the fake backend with every service built (no timers, no shortcuts
    registered, no OBS connection) and the main window created but hidden."""
    from wsm import app as appmod

    context = appmod.create_context(qapp, data_dir, fake_clock, tray_available=False, backend=backend, legacy_roots=[])
    context.settings.update(onboarded=True)
    window = appmod.create_main_window(context)
    window.quit_app = lambda: None  # type: ignore[method-assign]
    appmod.start_services(context, start_timers=False)
    yield context
    appmod.shutdown(context)
