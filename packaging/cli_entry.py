"""PyInstaller entry point of the command line (``wsm.exe``, a console program), used by ``wsm.spec``."""

from __future__ import annotations

from wsm.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
