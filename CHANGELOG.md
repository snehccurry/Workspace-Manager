# Changelog

All notable changes to Workspace Manager. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/).

## [2.0.0] — 2026-12-05

A complete rebuild. The Tkinter dock of 1.x is replaced by a PySide6 app with a layered package
(`wsm/`), a local SQLite store, a test suite and a Windows build.

### Added

- **Main window** with six pages (Desktops, Macro deck, Workspaces, Shortcuts, Insights,
  Settings), light and dark themes (or follow Windows), six accent colours with *sky* as the
  default, and an option to turn animations off.
- **Desktops page.** Create, rename and remove desktops, see today's time on each, and the
  shortcuts for moving and pinning windows.
- **Floating dock.**
  - Every desktop as a button, numbered and named; drag it anywhere and it remembers the spot.
  - *Always visible* or *Auto-hide*: auto-hide shows it when summoned or when the pointer
    touches the top edge of the screen above it.
  - Compact mode shows only the current desktop until you hover.
  - A right-click menu for new and rename, display options, the deck and hiding the dock.
- **Quick panel.** A panel that slides out beside the dock, opened from the dock's sliders
  button, Ctrl+Alt+Q, the tray, the dock menu or `wsm panel`. Esc or a click outside closes it.
  - *Controls:* keep awake, Windows dark mode, mute, sound and display brightness, dock
    auto-hide, pausing global shortcuts, and the focus timer.
  - *Performance:* live CPU (with a short history), memory, GPU and battery, and the Windows 11
    power mode or, when it isn't available, the power plans.
  - *Focus:* a 15–90 minute timer with a notification at the end that can keep the PC awake.
  - *Desktops:* switch, create, launch a workspace, open the macro deck or the app.
  - Uses only what Windows provides, without administrator rights; a control the PC can't
    offer (brightness on a desktop monitor, battery, GPU counters, power modes) is left out.
  - Remembers its tab, opens on whichever side of the dock has room, and works from the
    keyboard (Tab, arrows, Ctrl+Tab, Ctrl+1–4).
- **Summon the dock at the pointer** with mouse button 4 (the default) or 5, or Ctrl + middle
  click, or with a shortcut.
- **Global shortcuts** for every action: desktops 1–9, next, previous, back to the last desktop,
  move the active window left or right, pin a window, pin an app, the dock, the quick panel and
  the macro deck.
  - A recorder captures new shortcuts.
  - Conflict detection catches duplicates and shortcuts Windows reserves, and warns about
    Ctrl+Alt on AltGr keyboard layouts.
  - Each shortcut shows a status, including when another app has already taken it.
- **Macro deck.** A Stream Deck–style grid (3×2 up to 8×4) of macros with icons and colours.
  - Open it from a shortcut, the tray or the dock; drag keys to rearrange them.
  - A macro chains steps: launch an app, open a website, open a folder, run a command, press
    a shortcut, type text, switch desktop, move the active window, switch the OBS scene,
    launch a workspace, or wait.
  - Each macro can have its own global shortcut.
- **Workspaces.** Named sets of desktops with what to open on each. One click creates missing
  desktops, names them, opens the apps, sites, folders and commands on the right desktop, and
  ends where you choose. Starts from Coding, Streaming or Study templates.
- **OBS Studio integration** over obs-websocket v5 (OBS 28+).
  - Pick a scene for each desktop; switching desktops switches the scene, and macros can switch
    scenes too.
  - The password is stored with Windows DPAPI.
  - When OBS isn't running, the app retries quietly; it never shows an error popup.
- **Command line `wsm`.** list, current, switch, next, prev, back, move-window, pin, new,
  rename, remove, macro, workspace, dock, panel and stats, with `--json`.
  - Goes through the running app when there is one, so the dock updates and Insights credits
    *Command line*.
  - Without the app it talks to Windows directly.
- **Insights.** Local-only usage history.
  - Desktop switches, active time (idle time left out), time per desktop, how you switch, top
    macros and shortcuts, and a weekday × hour heatmap.
  - 7- and 30-day ranges compared with the period before, a day streak, and a time-saved
    estimate that states its assumption.
  - CSV and JSON export.
- **Privacy controls.** Recording can be turned off and history cleared. The idle threshold and
  the seconds-per-action assumption are adjustable. Window titles stay out of the log unless you
  opt in.
- **Tray icon** showing the current desktop number, with a menu to switch desktops, launch
  workspaces, open the deck, and toggle the dock or global shortcuts.
- **A brief on-screen label** when you switch with a shortcut, the mouse or the command line.
- **First-run welcome** in three steps: what's where, name your desktops, and the shortcuts and
  mouse button.
- **Start with Windows**, start in the tray, and close to the tray.
- **Single instance:** a second launch shows the running window.
- **Rotating logs** (1 MB × 3), plus *Open logs folder* and *Open data folder* in Settings.
- **`--self-test`:** a headless check of the whole app, also run on every CI build.
- **Tests, CI and packaging.**
  - 283 tests run on an in-memory desktop backend.
  - GitHub Actions runs Ruff, the tests on Windows (Python 3.10 and 3.13) and a PyInstaller
    build with `Workspace Manager.exe` and `wsm.exe`.

### Changed

- Settings from 1.x (`config.json`: animations, show labels, auto-hide) are carried over on the
  first start; the old file is only read.
- The project is now MIT-licensed, with its own app icon.

### Removed

- The Tkinter app (`desktop_switcher.py`, `desktop_switcher_gui.py`) and its dependencies
  (BlurWindow, Heema, Pillow, PyAudio, pynput, TinyDB, tkextrafont).

## [1.x] — 2024

The original Tkinter dock: a desktop menu near the cursor on mouse button 4, keyboard shortcuts
for desktops and an animations toggle.
