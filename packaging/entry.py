"""PyInstaller entry point of the app (``Workspace Manager.exe``), used by ``wsm.spec``.

It lives outside the package on purpose: PyInstaller puts the entry script's folder on its module
search path, and ``wsm/`` holds modules named ``platform``, ``log`` and ``paths`` that would then
shadow the standard library's during the build's import analysis.
"""

from __future__ import annotations

from wsm.app import main

if __name__ == "__main__":
    raise SystemExit(main())
