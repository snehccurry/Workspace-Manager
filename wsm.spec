# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: the one-folder Windows build of Workspace Manager.

    pip install -r requirements-dev.txt          # PyInstaller >= 6.10
    pyinstaller --noconfirm wsm.spec

Output: ``dist/WorkspaceManager/`` with two programs that share one ``_internal/`` folder:

* ``Workspace Manager.exe`` — the app (windowed, no console);
* ``wsm.exe`` — the command line (a console program), e.g. ``wsm switch 2`` or ``wsm stats``.

``_internal/`` holds Python, Qt and ``wsm/assets`` (VirtualDesktopAccessor.dll, the icons and the
Inter fonts); at run time ``sys._MEIPASS`` points there, which is what ``wsm.paths.asset()``
resolves against. No UPX (it trips antivirus heuristics).

* Every ``wsm`` module is bundled (``collect_submodules``): pages and services are imported
  lazily, so they must never depend on what the import analysis happens to reach.
* Qt pieces Workspace Manager never uses are left out: Qt's translations (the UI is English
  only), the software OpenGL fallback ``opengl32sw.dll`` (widgets are raster-painted) and the PDF
  image-format plugin with the Qt PDF library it drags in.
* Both executables get the app icon and a Windows version resource built from
  ``wsm.__version__`` and the copyright line of LICENSE.
"""

import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve()  # noqa: F821 - SPECPATH is injected by PyInstaller
NAME = "Workspace Manager"
FOLDER = "WorkspaceManager"
CLI_NAME = "wsm"
ICON = ROOT / "wsm" / "assets" / "icon.ico"


def _version() -> str:
    """``wsm.__version__``, read without importing the package."""
    text = (ROOT / "wsm" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
    if not match:
        raise SystemExit("wsm/__init__.py has no __version__")
    return match.group(1)


def _copyright() -> str:
    """The "Copyright ..." line of LICENSE (empty when there is none)."""
    try:
        lines = (ROOT / "LICENSE").read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    return next((line.strip() for line in lines if line.strip().lower().startswith("copyright")), "")


def _version_tuple(version: str) -> tuple:
    """"2.0.0" → (2, 0, 0, 0); "2.1.0rc1" → (2, 1, 0, 0)."""
    numbers = []
    for part in version.split(".")[:4]:
        match = re.match(r"\d+", part)
        numbers.append(min(int(match.group()), 0xFFFF) if match else 0)
    return tuple(numbers + [0] * (4 - len(numbers)))


def _version_resource(version: str, description: str, filename: str):
    """A Windows VERSIONINFO resource that always matches ``__version__``."""
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo,
        StringFileInfo,
        StringStruct,
        StringTable,
        VarFileInfo,
        VarStruct,
        VSVersionInfo,
    )

    numbers = _version_tuple(version)
    strings = {
        "FileDescription": description,
        "FileVersion": version,
        "InternalName": filename.rsplit(".", 1)[0],
        "LegalCopyright": _copyright(),
        "OriginalFilename": filename,
        "ProductName": NAME,
        "ProductVersion": version,
    }
    return VSVersionInfo(
        ffi=FixedFileInfo(
            filevers=numbers,
            prodvers=numbers,
            mask=0x3F,
            flags=0x0,
            OS=0x40004,  # VOS_NT_WINDOWS32
            fileType=0x1,  # VFT_APP
            subtype=0x0,
            date=(0, 0),
        ),
        kids=[
            StringFileInfo([StringTable("040904B0", [StringStruct(k, v) for k, v in strings.items() if v])]),
            VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),  # U.S. English, Unicode
        ],
    )


def _unused_qt(dest: str) -> bool:
    """True for bundled Qt files Workspace Manager never loads (see the module docstring)."""
    path = dest.replace("\\", "/").lower()
    name = path.rsplit("/", 1)[-1]
    if re.search(r"(^|/)pyside6/(qt/)?translations/", path):
        return True
    if name.startswith("opengl32sw"):
        return True
    if "/imageformats/" in path and "qpdf" in name:
        return True
    return bool(re.match(r"(lib)?qt6pdf[.d]", name))


VERSION = _version()
# The checkout must be importable for collect_submodules (pyinstaller.exe doesn't put the current
# folder on sys.path); an empty list would silently leave out everything imported lazily.
sys.path.insert(0, str(ROOT))
HIDDEN = collect_submodules("wsm")
if "wsm.cli" not in HIDDEN or "wsm.ui.pages.insights_page" not in HIDDEN:
    raise SystemExit(f"collect_submodules('wsm') found only {len(HIDDEN)} modules")
DATAS = [(str(ROOT / "wsm" / "assets"), "wsm/assets")]
EXCLUDES = ["tkinter", "_tkinter"]

app = Analysis(  # noqa: F821 - PyInstaller spec globals
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT)],
    datas=DATAS,
    hiddenimports=HIDDEN,
    excludes=EXCLUDES,
)
cli = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "cli_entry.py")],
    pathex=[str(ROOT)],
    datas=[],
    hiddenimports=HIDDEN,
    excludes=EXCLUDES,
)
for analysis in (app, cli):
    analysis.binaries = [e for e in analysis.binaries if not _unused_qt(e[0])]
    analysis.datas = [e for e in analysis.datas if not _unused_qt(e[0])]

app_exe = EXE(  # noqa: F821
    PYZ(app.pure),  # noqa: F821
    app.scripts,
    [],
    exclude_binaries=True,
    name=NAME,
    console=False,
    upx=False,
    icon=[str(ICON)],
    version=_version_resource(VERSION, NAME, f"{NAME}.exe"),
)
cli_exe = EXE(  # noqa: F821
    PYZ(cli.pure),  # noqa: F821
    cli.scripts,
    [],
    exclude_binaries=True,
    name=CLI_NAME,
    console=True,
    upx=False,
    icon=[str(ICON)],
    version=_version_resource(VERSION, f"{NAME} command line", f"{CLI_NAME}.exe"),
)

coll = COLLECT(  # noqa: F821
    app_exe,
    cli_exe,
    app.binaries,
    app.datas,
    cli.binaries,
    cli.datas,
    strip=False,
    upx=False,
    name=FOLDER,
)
