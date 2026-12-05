"""Windows integration behind small, testable interfaces.

* :mod:`~wsm.platform.desktops` — the virtual-desktop backend (the bundled
  VirtualDesktopAccessor.dll, or an in-memory fake for tests and demos).
* :mod:`~wsm.platform.win32` — the foreground window, sending keys, the keyboard layout.
* :mod:`~wsm.platform.native_input` — global hotkeys (``RegisterHotKey``) and the mouse button
  that summons the dock (Raw Input), both delivered through Qt's event loop.
* :mod:`~wsm.platform.autostart` — launch at login (the HKCU Run key).
* :mod:`~wsm.platform.secrets` — protecting the OBS password with Windows DPAPI.
* :mod:`~wsm.platform.launcher` — opening apps, folders, websites and commands.

Every module guards Windows-only calls behind ``sys.platform`` checks and never raises into the
app: unsupported features report themselves as unavailable.
"""
