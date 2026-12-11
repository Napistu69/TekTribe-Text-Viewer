# PyInstaller spec for TekPad: one folder with a windowed TekPad.exe (one folder starts much faster than one file
# for a Qt app, and trips fewer antivirus false alarms). No UPX.
#
#   pyinstaller --noconfirm --clean tekpad.spec
#
# Built and checked on Windows only (build_windows.ps1 or the GitHub Windows runner). Not yet run for 0.3.0.
import os
import sys

from PyInstaller.utils.hooks import collect_submodules

block_cipher = None
here = os.path.abspath(SPECPATH)
is_win = sys.platform.startswith("win")

# One version for everything: tekpad/__init__.py -> the exe's Windows version resource.
sys.path.insert(0, os.path.join(here, "tools"))
import version_info as _vi  # noqa: E402

_workpath = workpath          # injected by PyInstaller into the spec namespace
os.makedirs(_workpath, exist_ok=True)
version_file = os.path.join(_workpath, "version_info.generated.txt")
with open(version_file, "w", encoding="utf-8") as _fh:
    _fh.write(_vi.render())

a = Analysis(
    [os.path.join(here, "app.py")],
    pathex=[here],
    binaries=[],
    datas=[(os.path.join(here, "assets", "icon.png"), "assets"),
           (os.path.join(here, "assets", "png"), os.path.join("assets", "png")),
           (os.path.join(here, "LICENSE"), "."),
           (os.path.join(here, "NOTICE"), ".")],
    # Pygments finds its language definitions by name at run time, and mistune loads its table / strikethrough /
    # task-list / url plug-ins by name, so list all of them explicitly.
    hiddenimports=collect_submodules("pygments.lexers") + collect_submodules("mistune") + collect_submodules("tekpad"),
    excludes=["tkinter", "numpy", "scipy", "pandas", "matplotlib", "PyQt5", "PyQt6", "PySide2",
              "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore", "PySide6.QtQuick3D",
              "PySide6.QtMultimedia", "PySide6.QtPdf", "PySide6.QtNetwork", "IPython", "pytest", "pydoc", "test",
              "lib2to3",
              # Pillow arrives with cairosvg (only for drawing the icon) and Pygments' optional picture output;
              # TekPad uses neither, and it is not in NOTICE.
              "PIL", "cairosvg", "cairocffi"],
    noarchive=False,
)
# Not needed: Qt's software OpenGL fallback (20 MB; TekPad draws with the normal raster painter).
DROP = {"opengl32sw.dll"}
a.binaries = [b for b in a.binaries if os.path.basename(b[0]).lower() not in DROP]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True,
    name="TekPad",
    console=False,               # GUI app, no console window
    upx=False,
    icon=os.path.join(here, "assets", "icon.ico") if is_win else None,
    version=version_file if is_win else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="TekPad", strip=False, upx=False)
