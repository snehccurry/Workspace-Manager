"""Opening things: apps, websites, folders and commands (used by macros and workspaces).

:class:`ShellLauncher` uses the Windows shell (``os.startfile``), so it understands everything
the Run box does: full paths, shortcuts (``.lnk``), apps registered in *App Paths* such as
``chrome`` or ``code``, and URLs. Commands run through ``cmd.exe`` without a console window
unless the step asks for one. :class:`FakeLauncher` records calls for tests.
"""

from __future__ import annotations

import logging
import os
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

__all__ = ["Launcher", "LaunchError", "ShellLauncher", "FakeLauncher"]

log = logging.getLogger(__name__)

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_CONSOLE = 0x00000010


class LaunchError(RuntimeError):
    """Something couldn't be opened; ``str(err)`` is user-facing."""


class Launcher(Protocol):
    """What macros and workspaces can open."""

    def launch(self, path: str, args: str = "") -> None:
        """Start a program."""
        ...

    def open_url(self, url: str) -> None:
        """Open a website in the default browser."""
        ...

    def open_folder(self, path: str) -> None:
        """Open a folder in File Explorer."""
        ...

    def run_command(self, command: str, cwd: str = "", show_window: bool = False) -> None:
        """Run a shell command (fire and forget)."""
        ...


class ShellLauncher:
    """The real launcher (Windows shell; ``xdg-open``-free fallbacks elsewhere for development)."""

    def launch(self, path: str, args: str = "") -> None:
        target = os.path.expandvars(path.strip().strip('"'))
        if not target:
            raise LaunchError("No program given")
        try:
            if sys.platform == "win32":
                workdir = str(Path(target).parent) if os.path.isabs(target) else None
                os.startfile(target, "open", args or "", workdir)  # type: ignore[attr-defined]  # noqa: S606
            else:
                subprocess.Popen([target, *shlex.split(args)], start_new_session=True)  # noqa: S603
        except FileNotFoundError as err:
            raise LaunchError(f"Couldn't find {target}") from err
        except OSError as err:
            raise LaunchError(f"Couldn't start {target}: {err.strerror or err}") from err

    def open_url(self, url: str) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        if not QDesktopServices.openUrl(QUrl(url)):
            raise LaunchError(f"Couldn't open {url}")

    def open_folder(self, path: str) -> None:
        folder = os.path.expandvars(os.path.expanduser(path.strip().strip('"')))
        if not os.path.isdir(folder):
            raise LaunchError(f"The folder {folder} doesn't exist")
        if sys.platform == "win32":
            os.startfile(folder)  # type: ignore[attr-defined]  # noqa: S606
            return
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def run_command(self, command: str, cwd: str = "", show_window: bool = False) -> None:
        if not command.strip():
            raise LaunchError("No command given")
        workdir = os.path.expandvars(os.path.expanduser(cwd.strip())) if cwd.strip() else None
        if workdir and not os.path.isdir(workdir):
            raise LaunchError(f"The folder {workdir} doesn't exist")
        try:
            if sys.platform == "win32":
                if show_window:
                    subprocess.Popen(f'cmd.exe /k {command}', cwd=workdir, creationflags=CREATE_NEW_CONSOLE)  # noqa: S603
                else:
                    subprocess.Popen(  # noqa: S603
                        f"cmd.exe /c {command}",
                        cwd=workdir,
                        creationflags=CREATE_NO_WINDOW,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
            else:
                subprocess.Popen(command, shell=True, cwd=workdir, start_new_session=True)  # noqa: S602
        except OSError as err:
            raise LaunchError(f"Couldn't run the command: {err.strerror or err}") from err


@dataclass
class FakeLauncher:
    """Records what would have been opened; paths in *missing* raise LaunchError."""

    calls: list[tuple[str, ...]] = field(default_factory=list)
    missing: set[str] = field(default_factory=set)

    def _check(self, value: str) -> None:
        if value in self.missing:
            raise LaunchError(f"Couldn't find {value}")

    def launch(self, path: str, args: str = "") -> None:
        self._check(path)
        self.calls.append(("launch", path, args))

    def open_url(self, url: str) -> None:
        self._check(url)
        self.calls.append(("url", url))

    def open_folder(self, path: str) -> None:
        self._check(path)
        self.calls.append(("folder", path))

    def run_command(self, command: str, cwd: str = "", show_window: bool = False) -> None:
        self._check(command)
        self.calls.append(("command", command, cwd, str(show_window)))
