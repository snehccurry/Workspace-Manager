# Architecture

Workspace Manager is a PySide6 app in one package, `wsm/`. Its layers depend only downward:

```
ui/            pages, overlays (dock, quick panel, deck, HUD, onboarding),        ← Qt widgets
               widgets, theme
services/      desktops, tracker, hotkeys, macros, workspaces, obs, actions,      ← Qt objects, no widgets
               quick, commands, single_instance, websocket
data/          SQLite repository, settings.json store, exports, 1.x migration
platform/      VirtualDesktopAccessor backend, Win32 input and windows, launcher, ← the only ctypes code
               autostart (Run key), DPAPI secrets, system controls
core/          pure logic: shortcuts, targets, steps, actions, analytics, models, ← no Qt, no I/O
               quick (usage maths, focus timer, panel placement)
```

`wsm/app.py` wires everything together and `wsm/cli.py` is the `wsm` command line. One
`AppContext` (`wsm/context.py`) carries the clock, repository, settings, theme, desktop service
and feature services. The app-wide signal bus `AppEvents` has these signals:

- `data_changed`
- `navigate`
- `toast`
- `summon_dock`
- `toggle_deck`

## Start-up

`app.main()`:

1. sets the AppUserModelID;
2. takes the single-instance lock (a second launch sends `show` and exits);
3. sets up logging and the `QApplication`;
4. starts the command server, registers the fonts, then builds the context and the window;
5. creates the tray and calls `start_services()`;
6. shows the window and runs onboarding.

Only after `start_services()` do the polling timers, the tracker, global shortcuts and raw mouse
input, the OBS connection and the dock run.

`start_services(ctx, start_timers=False)` builds the same object graph without starting any of
that. The tests, the screenshot tool and `--self-test` use it this way.

## Virtual desktops

`platform/desktops.py` defines the `DesktopBackend` protocol. It has two implementations:

- **`VdaBackend`** calls `VirtualDesktopAccessor.dll` (bundled in `wsm/assets`) through ctypes.
  It covers count, current, switch, create, remove, names, moving windows, and pinning windows
  and apps.
- **`FakeBackend`** keeps desktops and windows in memory. It is used for tests, screenshots,
  `--self-test` and `WSM_BACKEND=fake` demos.

`services/desktops.DesktopService` wraps the backend:

- It caches the desktop list (re-read every 2 s and after every change).
- It polls the current desktop every 300 ms, so switches made with Windows' own shortcuts show
  up as `external`.
- It resolves targets (number, name or prefix, next/prev/last).
- It emits `current_changed(old, new, source)`.

Every switch carries a **source**: dock, hotkey, mouse, tray, cli, macro, workspace, app or
external. Insights uses the source, and so does the on-screen label.

## Input

`platform/native_input.WinInput` owns a hidden message window. It registers global shortcuts
with `RegisterHotKey` (with `MOD_NOREPEAT`). It watches the configured mouse button through Raw
Input (`RIDEV_INPUTSINK`), which observes the click but does not swallow it.

`services/hotkeys.HotkeyService` turns the settings into registrations:

- It gives every action a status: ok, unbound, invalid, reserved, duplicate, in use or off.
- It suspends all shortcuts while the shortcut recorder listens.
- It can grab a temporary key, such as Esc while the deck is open.

`FakeInput` replaces the Win32 parts in tests.

`services/actions.ActionDispatcher` performs an action id (`desktop:3`, `next`, `move_next`,
`pin_window`, `pin_app`, `dock`, `deck`, `macro:<id>`) the same way for shortcuts, the tray and
the dock.

## Macros and workspaces

- A macro is an ordered list of step dicts. `core/steps.py` defines the step types, their fields
  and validation.
- `services/macros.StepExecutor` performs one step; `MacroRunner` chains steps with `QTimer`.
  The pause between steps is 150 ms, and *Wait* steps pause longer. The UI never blocks.
- `services/workspaces.WorkspaceLauncher` plans a workspace as a list of operations: create,
  rename, switch, open, settle, return. It runs them on the same timer pattern. Windows opens a
  new window on the desktop you're looking at, so the launcher switches before opening things.

## OBS

`services/websocket.py` is a small RFC 6455 client on `QTcpSocket`; the PySide6-Essentials wheel
has no QtWebSockets.

`services/obs.py` speaks obs-websocket v5:

- the handshake is Hello → Identify → Identified, with the salted SHA-256 challenge when a
  password is set;
- `GetSceneList` lists scenes;
- `SetCurrentProgramScene` switches the scene.

When OBS isn't reachable the service retries with backoff (5 s up to 60 s). Errors appear only on
the status line in Settings.

## Storage

All files live under `%LOCALAPPDATA%\WorkspaceManager`, or `WSM_DATA_DIR` when set.

- **`settings.json`** — a frozen `Settings` dataclass with validators. `SettingsStore` emits
  `changed(key)` and writes atomically after a 300 ms debounce. The OBS password is stored with
  DPAPI (`platform/secrets.py`).
- **`wsm.db`** — SQLite in WAL mode, versioned with `PRAGMA user_version`. It holds these tables:
  - `switches`, `spans` (active time per desktop) and `actions` (shortcut uses, macro runs,
    workspace launches);
  - `macros` and `workspaces`;
  - a small `kv` table.

  Timestamps are naive local ISO strings. A damaged database is moved aside, and a new one is
  started.
- **`logs/wsm.log`** — rotating at 1 MB × 3, plus `crash.log`. Window titles are logged only with
  the opt-in setting (`log.window_label`).

`services/tracker.UsageTracker` adds active time on a 5 s tick:

- Idle stretches longer than the threshold are taken back.
- A gap of more than 90 s (sleep) closes the span.
- The open span is written every 30 s.

`core/analytics.py` turns rows into series, totals, streaks, the heatmap and the time-saved
estimate. The estimate counts switches made with the app plus every macro or workspace step,
times the configured seconds per action. Insights and `wsm stats` both use it.

## Command line and IPC

`services/single_instance.py` holds a `QLockFile` and runs a `QLocalServer` whose name is derived
from the user and the data folder. The protocol is one line each way: `show`, or
`cmd {json}` → `{json}`.

`wsm` sends commands to the running app when there is one. Otherwise it runs the desktop commands
itself (`services/commands.desktop_command`) and records the switch.

## UI

The widget kit (`ui/widgets`, `ui/theme.py`, `ui/fonts.py`) comes from the Madhura project. Its
building blocks are:

- labels with type roles;
- cards and settings rows;
- sheets (modal panels inside the window) and toasts;
- a menu, a select, toggles and a stepper;
- charts.

Themes are palettes plus generated QSS; Inter is bundled.

Overlays (`ui/overlays/`) are frameless, translucent, always-on-top tool windows that never take
focus. They pin themselves to every desktop so they follow you. Native window calls go through
`platform/windows.native_hwnd()`, which returns nothing unless Qt runs on its Windows platform
plugin.

The quick panel (`ui/overlays/quick_panel.py`) is the one overlay created with
`focusable=True`: it takes the keyboard while open and hands it back to the previous foreground
window when it closes. Its data comes from `services/quick.QuickControls`, which samples usage
once a second only while the panel is visible and runs slow calls (brightness over WMI) on a
worker thread. `platform/system.py` holds the Windows side, all through ctypes with no extra
dependencies: `GetSystemTimes`, `GlobalMemoryStatusEx`, the PDH `GPU Engine` counters,
`GetSystemPowerStatus`, the `powrprof` plan and power-mode overlay calls, Core Audio's
`IAudioEndpointVolume`, `WmiMonitorBrightness` through PowerShell, `SetThreadExecutionState`
and the `Personalize` registry values. Each probe returns `None` when the PC can't answer and
the panel hides that control. `FakeSystem` stands in for it in tests and screenshots.

## Tests and tools

- **`tests/`** — pytest and pytest-qt, offscreen. `conftest.py` forces `WSM_BACKEND=fake` and
  disables the single-instance server and the tray. It also gives each test its own data folder,
  replaces the autostart writer and disables the search for a 1.x config. No test touches a real
  desktop, window, shortcut or registry key. One test reads the real DLL (count, current, names),
  and it is skipped on CI.
- **`tools/seed_demo.py`** — deterministic demo history, macros and workspaces.
- **`tools/screenshots.py`** — renders the README images offscreen with `QWidget.grab()` on demo
  data and the fake backend. It never captures the screen.
- **`tools/make_assets.py`** — draws the app icon (`icon.ico`, `icon.png`).
- **`wsm.spec`** — the PyInstaller build. It produces `Workspace Manager.exe` and `wsm.exe`,
  which share one `_internal` folder.
