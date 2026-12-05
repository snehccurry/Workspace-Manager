<div align="center">

<img src="wsm/assets/icon.png" width="96" height="96" alt="Workspace Manager logo: three stacked sky-blue desktop cards on a dark tile">

<h1>Workspace Manager</h1>

<p><strong>Your Windows 11 virtual desktops, one click or one key away.</strong></p>

<p>A floating dock, global shortcuts, a Stream Deck–style macro deck, one-click workspaces,<br>
OBS scene switching, a command line and private, local insights.</p>

<p>
<a href="https://github.com/snehccurry/Workspace-Manager/actions/workflows/ci.yml"><img src="https://github.com/snehccurry/Workspace-Manager/actions/workflows/ci.yml/badge.svg" alt="CI status"></a>
<a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-1E9BD7" alt="MIT License"></a>
</p>

<p>
<a href="https://github.com/snehccurry/Workspace-Manager/releases/latest"><strong>Download for Windows</strong></a> ·
<a href="#features">Features</a> ·
<a href="#download--install">Install</a> ·
<a href="#keyboard-shortcuts">Shortcuts</a> ·
<a href="#command-line">Command line</a> ·
<a href="CHANGELOG.md">Changelog</a>
</p>

<img src="docs/mockups/01-hero.webp" width="900" alt="Workspace Manager on a laptop: the dock with four named desktops above the Desktops page, and the macro deck floating beside it">

</div>

## What you get

- **A desktop for each kind of work.** Code, Browser, Chat and Music each live on their own named desktop, and a small dock shows them all by name.
- **Any desktop in one key.** Ctrl+Alt+1…9 from any app, a mouse button that brings the dock to your pointer, or `wsm switch music` in a terminal.
- **Your setup back in one click.** A workspace opens your apps, sites and folders on the right desktops.
- **Repeated chores on one key.** A Stream Deck–style macro deck switches the desktop, changes the OBS scene and presses a shortcut in one go.
- **A private picture of your day.** Where your time goes and how you switch, as a weekly heatmap, kept on your computer.

## Why Workspace Manager

Windows 11 has virtual desktops, but getting around them is clumsy. Ctrl+Win+Arrow only goes left
or right, Task View takes a detour, and "Desktop 3" says nothing about what's on it. Workspace
Manager makes desktops something you actually use:

- **See them.** A small dock shows every desktop by name. Click one to go there.
- **Jump straight there.** Ctrl+Alt+1…9, a mouse button that brings the dock to your pointer,
  or `wsm switch music` in a terminal.
- **Set them up in one go.** A workspace opens your apps, sites and folders on the right
  desktops. A macro chains steps behind one key: switch desktop, change the OBS scene, press a
  shortcut.
- **Know your habits.** Insights shows where your time goes and how you switch. Everything stays
  on your computer.

Workspace Manager 2.0 is a complete rebuild of the original Tkinter dock. See
[what changed](CHANGELOG.md).

## Screenshots

Framed mockups of the real app, rendered from the screenshots in [`docs/screenshots/`](docs/screenshots) (sample data on simulated desktops).

<p>
<img src="docs/mockups/02-dock-and-desktops.webp" width="49%" alt="The dock floating above the Desktops page in light mode, with each desktop's time today and its Ctrl+Alt shortcut">
<img src="docs/mockups/03-quick-panel.webp" width="49%" alt="The quick panel open beside the dock: Keep awake, Dark mode, Focus, Mute, Dock auto-hide and Shortcuts tiles with sound and brightness sliders, and its Performance tab with CPU, memory, GPU and battery">
<img src="docs/mockups/04-macro-deck.webp" width="49%" alt="The macro editor for 'Go live' with its steps, and the macro deck overlay with nine coloured keys">
<img src="docs/mockups/05-workspaces-and-obs.webp" width="49%" alt="The Workspaces page with the Coding workspace, and the OBS Studio settings mapping each desktop to a scene">
<img src="docs/mockups/06-insights.webp" width="49%" alt="The Insights page in light and dark mode: switches, time tracked, time per desktop and a weekday by hour heatmap">
<img src="docs/mockups/07-shortcuts-and-cli.webp" width="49%" alt="The Shortcuts page with Ctrl+Alt key caps for every action, next to a PowerShell window running wsm list, switch and stats">
</p>

Regenerate them with `node tools/mockups/generate.mjs` after `python tools/screenshots.py` (see [Development](#development)).

## Features

### The dock

<img src="docs/screenshots/dock-dark.png" width="900" alt="Four variations of the dock in dark mode: full with numbers and names, numbers only, compact showing only the current desktop, and the on-screen label '2 · Browser' that appears after a switch">

- **Every desktop as a button,** numbered and named. The highlight glides to the desktop you
  switch to, however you switched: the dock, a shortcut, Task View or a touchpad gesture.
- **Drag it anywhere** by its grip. It remembers the spot, per screen.
- **Always visible or auto-hide.** With *Auto-hide* the dock appears when you summon it or touch
  the top edge of the screen above it, and goes away once you've switched.
- **Summon it at the pointer** with **mouse button 4** (the default), button 5,
  Ctrl + middle click or Ctrl+Alt+Space. The mouse button keeps doing its usual job, such as Back
  in a browser.
- **Compact mode** shows only the current desktop until you hover it. Names or numbers can be
  hidden for a smaller bar.
- **Right-click it** for *New desktop*, *Rename this desktop…*, display options, the macro deck
  and *Hide the dock*.
- A brief **on-screen label** ("2 · Browser") confirms a switch made with a shortcut, the mouse
  or the command line. It can be turned off.

<p align="center">
<img src="docs/screenshots/dock-light.png" width="900" alt="The same four dock variations in light mode">
</p>

### Quick panel

<img src="docs/screenshots/quick-panel-dark.png" width="900" alt="The quick panel open to the right of the dock in dark mode: a rail with Controls, Performance, Focus and Desktops, six tiles (Keep awake, Dark mode, Focus, Mute, Dock auto-hide, Shortcuts), and Sound and Display brightness sliders">

A set-and-forget panel that slides out beside the dock, like the quick access menu on a handheld
console. Open it with the **sliders button** on the dock, **Ctrl+Alt+Q**, the tray, the dock menu
or `wsm panel`. It opens next to the dock (right, left, below or above, wherever there is room),
or at the right edge of the screen when the dock is hidden. It remembers the last tab.

- **Controls:**
  - *Keep awake* stops the PC sleeping and the screen turning off while it is on, and is
    restored when the app starts;
  - *Dark mode* switches Windows' own app and system theme;
  - *Mute*, plus **sound** and **display brightness** sliders;
  - *Dock auto-hide* and *Shortcuts* (pause all global shortcuts);
  - *Focus* starts or stops the focus timer.
- **Performance:** live CPU use with a short history graph, memory, GPU and battery. Below them,
  the **Windows 11 power mode** (Efficiency, Balanced, Performance) when the
  Balanced plan is active; otherwise your **power plans**, to switch between them.
- **Focus:** a timer of 15 to 90 minutes (5 minutes more at a time while it runs), with a
  notification at the end. It can keep the PC awake while it runs.
- **Desktops:** switch desktops, create one, launch a workspace, and open the macro deck or the
  main window.

Everything uses what Windows already has, without administrator rights. A control is left out
when the PC can't do it, instead of showing a value it can't read: no brightness slider on a
desktop monitor without brightness control, no battery on a desktop PC, no GPU line without the
GPU counters, and no power section when there's neither a power mode nor more than one plan.

**Keys:** <kbd>Esc</kbd> or a click outside closes it and gives the keyboard back to your window.
<kbd>Ctrl</kbd>+<kbd>Tab</kbd> and <kbd>Ctrl</kbd>+<kbd>1</kbd> … <kbd>4</kbd> change tabs, and
<kbd>Tab</kbd>, the arrow keys and <kbd>Space</kbd> work the controls. The dock button can be
hidden in Settings.

<p>
<img src="docs/screenshots/quick-panel-light.png" width="49%" alt="The quick panel in light mode beside the dock, on its Performance tab: CPU 23% with a history graph, memory 9.8 of 16 GB, GPU 14%, battery 76% and plugged in, and the power mode set to Balanced">
<img src="docs/screenshots/quick-panel-tabs-dark.png" width="49%" alt="Three of the quick panel's tabs in dark mode: Performance with CPU, memory, GPU, battery and power mode; Focus with a 25 minute session at 15:42 and a keep-awake switch; and Desktops with four desktops, two workspaces and buttons for the macro deck and the app">
</p>

### Desktops

<img src="docs/screenshots/desktops-light.png" width="900" alt="The Desktops page in light mode: four desktops with today's time and their shortcuts, and a card listing the shortcuts for moving the active window, pinning a window or a whole app, and jumping back to the last desktop">

- **Create, rename and remove desktops.** When you remove one, its windows move to the desktop
  next to it, as in Windows.
- **Today's time** on each desktop, its OBS scene, and its shortcut.
- **Move the active window** to the next or previous desktop (Ctrl+Alt+Shift+Right/Left).
  Workspace Manager can follow it there or stay where you are.
- **Pin a window** to every desktop (Ctrl+Alt+P), or **pin an app**: all of its windows, such as
  a chat app you always want at hand (Ctrl+Alt+Shift+P). Press again to unpin.
- **Back to the last desktop** (Ctrl+Alt+Backspace) flips between two desktops.

### Global shortcuts

<img src="docs/screenshots/shortcuts-dark.png" width="900" alt="The Shortcuts page in dark mode: the mouse button that shows the dock (Mouse button 4) and a list of actions such as Next desktop, Previous desktop, Back to the last desktop and Switch to desktop 1 to 5, each with its Ctrl+Alt key caps">

- **Every action has a shortcut that works from any app,** even while the window is hidden. See
  the [full list](#keyboard-shortcuts).
- **Click a shortcut to record a new one.** Press the keys, Esc to cancel, Backspace to clear.
- **Conflicts are caught before they bite:**
  - a shortcut another action already uses;
  - a shortcut Windows reserves (Win+Tab, Ctrl+Win+Left, Win+D …);
  - on keyboard layouts with AltGr, a warning for Ctrl+Alt+character combinations that can type
    characters such as @ or €.
- **A shortcut another program has already taken** is shown as *Taken by another app* instead of
  silently doing nothing.
- **One switch turns them all off,** from the page or the tray menu. *Reset all* restores the
  defaults.

### Macro deck

<p align="center">
<img src="docs/screenshots/macro-deck-dark.png" width="60%" alt="The macro deck overlay: a 5 by 3 grid of coloured keys named Code + docs, Go live, Be right back, Focus music, Send to Browser, Projects, Pull & test, Stand-up and Mail & calendar, with Close and Esc in the header">
</p>

A Stream Deck–style grid of macros. Open it with **Ctrl+Alt+M**, the tray or the dock menu, click
a key, and it runs. The deck closes first, so keys you send go to your own window. Esc or a
click outside closes it.

A **macro** is a chain of steps:

| Step | What it does |
|---|---|
| Launch an app | Starts a program, with optional arguments (`code`, `C:\Program Files\…\app.exe`) |
| Open a website | Opens an address in your browser (`github.com` becomes `https://github.com`) |
| Open a folder | Opens a folder in File Explorer |
| Run a command | Runs a command line, optionally in a folder and with a console window |
| Press a shortcut | Sends keys to the active window (`Ctrl+Shift+T`) |
| Type text | Types text into the active window |
| Switch desktop | Goes to a desktop by number, name, `next`, `prev` or `last` |
| Move the active window | Sends the active window to a desktop, and goes with it if you like |
| Switch OBS scene | Changes the OBS program scene (see [OBS](#obs-studio)) |
| Launch a workspace | Starts one of your [workspaces](#workspaces) |
| Wait | Pauses 0–60 000 ms, for slow apps |

<img src="docs/screenshots/macro-editor-dark.png" width="900" alt="The macro editor sheet for 'Go live': name, colour and icon pickers, a list of steps (Switch OBS scene to 'Starting soon', Wait, Switch to desktop 2, Press a shortcut) and a shortcut recorder">

- Steps run one after another without freezing anything. A short pause between steps lets new
  windows appear.
- A failing step stops the macro and shows why, for example *Step 2 (Launch obs64): Couldn't find
  obs64*. Tick *Keep going when a step fails* to run the rest anyway.
- **Each macro can have its own global shortcut.**
- On the **Macro deck page** you can:
  - pick the deck's size (3 × 2, 4 × 3, 5 × 3 or 8 × 4);
  - click an empty slot to add a macro;
  - drag a key to move it;
  - right-click a key to run, edit, duplicate or delete it.

<img src="docs/screenshots/macros-dark.png" width="900" alt="The Macro deck page: the deck grid with nine macros and a list of all macros with their steps and shortcuts">

### Workspaces

<img src="docs/screenshots/workspaces-dark.png" width="900" alt="The Workspaces page with two workspaces, Coding (four desktops: Code, Browser, Chat, Music) and Streaming, each card listing what opens on which desktop with a Launch button">

A **workspace** is a named set of desktops and what to open on each, such as *Coding*,
*Streaming* or *Study*. Launching one (from the page, the tray, a macro or `wsm workspace coding`):

1. creates desktops until there are enough (optional);
2. names them, e.g. Code, Browser, Chat (optional);
3. for each desktop, goes there and opens its apps, websites, folders and commands, then waits a
   moment (the *settle* time) so the new windows land on that desktop;
4. ends on the desktop you choose, or on the one you started from.

Start from the Coding, Streaming or Study template, or from scratch. If an app is missing, the
launch carries on with the rest and tells you what didn't open.

### OBS Studio

<img src="docs/screenshots/obs-settings-dark.png" width="900" alt="Settings, OBS Studio section: Connect to OBS switched on, status Connected, server 127.0.0.1 port 4455, a saved password, and a 'Scene for each desktop' list mapping Code to Live, Browser to Live, Chat to Be right back and Music to no scene">

Switch OBS scenes with your desktops. This needs OBS 28 or later, which has obs-websocket v5
built in.

1. In OBS: **Tools → WebSocket Server Settings → Enable WebSocket server**. Note the port (4455)
   and the password if authentication is on.
2. In Workspace Manager, open **Settings → OBS Studio**, turn on **Connect to OBS** and enter the
   server and password. The status line says **Connected**.
3. Under **Scene for each desktop**, pick a scene for each desktop. Going to that desktop switches
   OBS to that scene, whether you got there by shortcut, dock, macro, command line or Task View.
4. In macros, the **Switch OBS scene** step changes the scene on its own. For example, *Be right
   back* switches the scene and goes to your Chat desktop.

When OBS isn't running, nothing breaks and nothing pops up. Workspace Manager retries quietly in
the background (every 5 s, slowing to once a minute), and the status line says why it isn't
connected. The password is stored with Windows' DPAPI, so only your Windows account can read it.

### Insights

<img src="docs/screenshots/insights-dark.png" width="900" alt="The Insights page in dark mode for the last 7 days: stat cards for desktop switches, time tracked, time saved (estimate) and streak, bar charts of time and switches per day, time per desktop, how you switch, top macros and shortcuts, and a weekday-by-hour heatmap">

- **Desktop switches, active time and time per desktop,** for the last 7 or 30 days, compared
  with the period before.
- **How you switch:** shortcuts, dock, mouse button, macros, command line, tray, or Windows'
  own Task View and Ctrl+Win+Arrow.
- **Top macros and shortcuts,** and a **weekday × hour heatmap** of when you work.
- **Streak:** consecutive days you used your desktops. Today counts as soon as you start.
- **Time saved (estimate).** The assumption is stated next to the number, and you can change it.
  See [how it's calculated](#your-data--privacy).
- **Export** switches or time per desktop as CSV (opens in Excel), or everything as JSON.

<img src="docs/screenshots/insights-light.png" width="900" alt="The same Insights page in light mode">

### Settings, themes & the tray

<img src="docs/screenshots/settings-dark.png" width="900" alt="The Settings page: Appearance (theme System, Light or Dark, accent colour and animations), Dock (show, behaviour, numbers, names, compact, reset position) and Switching options">

- **Light and dark themes,** or follow Windows. Six accent colours, with *sky* as the default.
- **Animations** can be turned off: fades, the dock's gliding highlight and page transitions.
  They also start off if Windows' own animation setting is off.
- **Dock:** show or hide it, *always visible* or *auto-hide*, numbers, names, compact mode, the
  quick panel button and *Reset position*.
- **Switching:**
  - wrap around from the last desktop to the first;
  - go with a moved window;
  - show the desktop name when switching.
- **System:**
  - *Start with Windows*, which writes your user's Run key, the same as Task Manager's Startup
    apps;
  - *Start in the tray*;
  - *Close button hides to the tray*;
  - *Open logs folder* and *Open data folder*.
- **Tray icon:** it shows the number of the desktop you're on. Its menu can:
  - switch desktops or create a new one;
  - show or hide the dock;
  - open the macro deck or the quick panel, or launch a workspace;
  - turn global shortcuts on or off;
  - open Settings or quit.
- **Only one copy runs.** Starting it again brings the window forward.

### First start

<p align="center">
<img src="docs/screenshots/onboarding-welcome-dark.png" width="49%" alt="Welcome step: 'Welcome to Workspace Manager' with four features: the dock, global shortcuts, the macro deck and workspaces">
<img src="docs/screenshots/onboarding-names-dark.png" width="49%" alt="'Name your desktops' step: three fields with suggestions like Code, Browser and Music, and Back and Save names buttons">
</p>

A three-step welcome covers what's where, **naming your desktops** (names show in the dock and
the tray, and `wsm` finds desktops by name), the key shortcuts and the mouse button. Every step
can be skipped. Until your desktops have names, the Desktops page shows a tip to name them.
*Settings → About → Show the welcome again* brings it back.

## Download & install

**Requirements:** Windows 11, 64-bit.

1. Download `WorkspaceManager-<version>-windows-x64.zip` from the
   [latest release](https://github.com/snehccurry/Workspace-Manager/releases/latest).
2. Unzip it anywhere, for example to `%LOCALAPPDATA%\Programs\Workspace Manager`.
3. Run **Workspace Manager.exe**. Windows SmartScreen may warn about an unsigned app: choose
   *More info → Run anyway*.
4. Optional: add the folder to your `PATH` to use `wsm.exe` from any terminal.

The build is a folder, not an installer. To update, replace the folder. To uninstall:

1. Turn off *Start with Windows*.
2. Delete the folder.
3. Optionally delete your data in `%LOCALAPPDATA%\WorkspaceManager`.

### From source

```powershell
git clone https://github.com/snehccurry/Workspace-Manager.git
cd Workspace-Manager
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -e .            # installs PySide6-Essentials and the `wsm` / `workspace-manager` commands
workspace-manager           # or: pythonw -m wsm
```

## Keyboard shortcuts

**Global**: these work from any app and can all be changed on the Shortcuts page.

| Action | Default |
|---|---|
| Switch to desktop 1 … 9 | <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>1</kbd> … <kbd>9</kbd> |
| Next desktop · previous desktop | <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>→</kbd> · <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>←</kbd> |
| Back to the last desktop | <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>Backspace</kbd> |
| Move the active window to the next · previous desktop | <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>Shift</kbd>+<kbd>→</kbd> · <kbd>←</kbd> |
| Pin or unpin the active window on all desktops | <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>P</kbd> |
| Pin or unpin every window of the active app | <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>Shift</kbd>+<kbd>P</kbd> |
| Show or hide the dock at the pointer | <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>Space</kbd> or mouse button 4 |
| Open the macro deck | <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>M</kbd> |
| Open or close the quick panel | <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>Q</kbd> |
| Run a macro | Its own shortcut, set in the macro editor |

**In the window**

| Action | Keys |
|---|---|
| Desktops · Macro deck · Workspaces · Shortcuts · Insights · Settings | <kbd>Ctrl</kbd>+<kbd>1</kbd> … <kbd>6</kbd> (Settings also <kbd>Ctrl</kbd>+<kbd>,</kbd>) |
| New desktop, macro or workspace (on its page) | <kbd>Ctrl</kbd>+<kbd>N</kbd> |
| Keyboard shortcuts | <kbd>?</kbd> or <kbd>Ctrl</kbd>+<kbd>/</kbd> |
| Hide to the tray · quit | <kbd>Ctrl</kbd>+<kbd>W</kbd> · <kbd>Ctrl</kbd>+<kbd>Q</kbd> |
| Close the macro deck or the quick panel | <kbd>Esc</kbd> |
| Quick panel tabs | <kbd>Ctrl</kbd>+<kbd>Tab</kbd> · <kbd>Ctrl</kbd>+<kbd>1</kbd> … <kbd>4</kbd> |

Windows' own <kbd>Ctrl</kbd>+<kbd>Win</kbd>+<kbd>←</kbd>/<kbd>→</kbd> and Task View keep
working, and Workspace Manager follows along.

## Command line

<img src="docs/screenshots/cli-dark.png" width="640" alt="A PowerShell window running 'wsm list' (four desktops, the first marked current), 'wsm switch music' (Switched to 4 · Music) and 'wsm stats --days 7' with switches, time tracked, time saved, streak, time per desktop, how you switched and top macros">

`wsm` ships next to the app (`wsm.exe`). From source, it is installed with `pip install -e .`.
When Workspace Manager is running, commands go through it, so the dock updates at once and
Insights counts the switch as *Command line*. Without it, desktop commands talk to Windows
directly and still record the switch.

| Command | What it does |
|---|---|
| `wsm list` | Lists desktops; the current one is marked |
| `wsm current` | Prints the current desktop |
| `wsm switch TARGET` | Switches by number (`2`), name or part of one (`code`, `mus`), or `next`, `prev`, `last` |
| `wsm next` · `wsm prev` · `wsm back` | Next, previous, or the desktop you were on before |
| `wsm move-window TARGET [--follow]` | Moves the active window (when typed by hand, that's your terminal) |
| `wsm pin [--app]` | Pins or unpins the active window, or every window of its app, on all desktops |
| `wsm new [NAME]` | Creates a desktop |
| `wsm rename TARGET NAME` | Renames a desktop (`""` restores the default name) |
| `wsm remove TARGET [--yes]` | Removes a desktop; its windows move to the desktop next to it |
| `wsm macro NAME` | Runs a macro (needs the app running) |
| `wsm workspace NAME` | Launches a workspace (needs the app running) |
| `wsm dock` | Shows the dock at the pointer (needs the app running) |
| `wsm panel` | Opens or closes the quick panel (needs the app running) |
| `wsm stats [--days N]` | Usage summary from your local history (default 7 days) |

Add `--json` before the command for machine-readable output, e.g. `wsm --json list`. Exit
codes:

| Code | Meaning |
|---|---|
| `0` | OK |
| `1` | Failed |
| `2` | Usage error |
| `3` | The app isn't running (for app-only commands) |

Examples:

```powershell
wsm switch browser
wsm new "Design" ; wsm switch design
wsm move-window music --follow
wsm --json stats --days 30 | ConvertFrom-Json
```

## Your data & privacy

Everything Workspace Manager stores stays on your computer, in
`%LOCALAPPDATA%\WorkspaceManager`. There is no account, no cloud and no telemetry; it sends
nothing anywhere.

| File | What's in it |
|---|---|
| `settings.json` | Your settings and shortcuts (the OBS password is DPAPI-encrypted) |
| `wsm.db` | SQLite: macros, workspaces and the usage history below |
| `logs\wsm.log` | A rotating log (1 MB × 3) for troubleshooting |

**What the usage history records** (while *Settings → Insights & privacy → Record usage* is on):

- each desktop switch: when, from which desktop to which, and how;
- active time on each desktop. Time without keyboard or mouse input for longer than the *away*
  threshold (5 min by default) is left out, and so is sleep;
- which shortcuts, macros and workspaces you used, by name.

It **never** records window titles, window contents or keystrokes. The log names programs, not
window titles ("a window (chrome.exe)"). Window titles appear only if you turn on *Window titles
in the log* for troubleshooting.

**Turn it off** with *Record usage*. **Delete it** with *Clear history…*; your macros, workspaces
and settings stay. **Take it with you** with Insights → Export (CSV or JSON).

**How "time saved" is estimated.** Each desktop switch made with Workspace Manager counts as
**2 seconds** saved compared with doing it by hand, and so does each step a macro or workspace
runs. That covers the dock, shortcuts, the mouse button, the tray, the command line and the main
window. Switches made with Windows' own shortcuts or Task View don't count. Switches made by a
macro or workspace are counted once, as its steps. The 2 seconds is an assumption, not a
measurement: change it (0–10 s) under *Settings → Insights & privacy → Time saved per action*. The
same sentence appears next to the number in the app.

## Upgrading from 1.x

Start 2.0 once. If a 1.x `config.json` is found in the current folder, the program's folder or
the usual download folders, these settings are carried over:

- **animations**;
- **show labels**, which becomes *Desktop numbers*;
- **auto-hide**, which becomes the dock's *Auto-hide* behaviour.

The old file is only read, never changed. The 1.x app itself (`desktop_switcher_gui.py`) is no
longer part of the project.

## FAQ & troubleshooting

**A shortcut does nothing.** Open the Shortcuts page. A shortcut marked *Taken by another app* is
registered by another program, so pick another one. *Global shortcuts are off* means the switch at
the top of the page, or in the tray menu, is off. Some full-screen games and elevated (admin)
windows block global shortcuts while they have focus.

**A window won't move or pin.** Windows doesn't let other programs move or pin some windows, such
as Task Manager, apps running as administrator and some system dialogs. Running Workspace Manager
as administrator lets it handle elevated windows too.

**Can it set a different wallpaper per desktop?** No. Windows 11 has its own per-desktop
background (right-click a desktop in Task View → *Choose background*), but
VirtualDesktopAccessor.dll offers no way to set it from another program. Workspace Manager doesn't
fake it.

**"Virtual desktops aren't available".** VirtualDesktopAccessor relies on undocumented Windows
interfaces that occasionally change with a big Windows update. If the bundled DLL stops working
after an update, download the matching build from
[Ciantic/VirtualDesktopAccessor](https://github.com/Ciantic/VirtualDesktopAccessor/releases). Then
either replace `_internal\wsm\assets\VirtualDesktopAccessor.dll`, or point the `WSM_VDA_DLL`
environment variable at it. Windows 10 is not supported.

**The mouse button also goes Back in my browser.** That's on purpose: Workspace Manager only
watches the button and never takes it away from other apps. Choose *Ctrl + middle click* or *Off*
on the Shortcuts page if you prefer.

**OBS says "Wrong password" or "OBS isn't running".** Check *Tools → WebSocket Server Settings* in
OBS: the server must be enabled, and the port and password must match. *Connect now* retries
immediately.

**Where are the logs?** *Settings → System → Open logs folder*. Attach `wsm.log` when you
[report a problem](https://github.com/snehccurry/Workspace-Manager/issues).

**Can I try it without touching my desktops?** Yes. Set the environment variable
`WSM_BACKEND=fake` to run on pretend desktops, and `WSM_DATA_DIR` to a scratch folder to keep
your real data out of it.

## Build from source

```powershell
py -3.13 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
pyinstaller --noconfirm wsm.spec
dist\WorkspaceManager\wsm.exe --version
& "dist\WorkspaceManager\Workspace Manager.exe" --self-test report.txt   # exit code 0 = OK
```

The result is `dist\WorkspaceManager\`, containing `Workspace Manager.exe`, `wsm.exe` and the
shared `_internal\` folder. CI builds the same zip on every push and publishes it for `v*` tags.

## Development

```powershell
pip install -r requirements-dev.txt
python -m pytest -q                          # 283 tests, offscreen, on an in-memory desktop backend
ruff check wsm tools tests
python -m wsm --self-test                    # headless check of every page and overlay
python tools/seed_demo.py --data-dir %TEMP%\wsm-demo
$env:WSM_DATA_DIR="$env:TEMP\wsm-demo"; $env:WSM_BACKEND="fake"; python -m wsm   # sample data on simulated desktops
python tools/screenshots.py                  # re-render docs/screenshots (offscreen, sample data)
cd tools/mockups; npm install; node generate.mjs   # framed mockups -> docs/mockups (uses installed Chrome)
```

The tests never touch your real desktops, windows, shortcuts or registry: they run on fakes
behind the platform interfaces. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for how the
pieces fit together.

## Acknowledgments

- A huge thank you to **[Jari Pennanen (@Ciantic)](https://github.com/Ciantic)** for
  [VirtualDesktopAccessor](https://github.com/Ciantic/VirtualDesktopAccessor), the Rust DLL that
  powers every desktop switch in this app.
- [Qt for Python (PySide6)](https://doc.qt.io/qtforpython-6/) for the UI.
- [Inter](https://rsms.me/inter/) by Rasmus Andersson, bundled under the SIL Open Font License
  (`wsm/assets/fonts/OFL.txt`).
- The UI kit comes from its sibling project, [Madhura](https://github.com/snehccurry/Madhura).

Built by Abhay Gaur ([snehccurry](https://github.com/snehccurry)), founder of [Longai Industries](https://longai-industries.pages.dev/).

## License

[MIT](LICENSE) © 2024–2026 Федор Глеб | Abhay/Abhi Gaur
