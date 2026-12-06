# PyInstaller spec for TekTribe Text Viewer.
#
#   pyinstaller --noconfirm --clean tektribe_text_viewer.spec
#
# One-file, windowed, no UPX (UPX-packed exes trip far more antivirus false positives).
# NOTE: written to match the audio converter's spec. It has not been run yet: the first real build happens
# on Windows (build_windows.bat) or on the GitHub Windows runner.
import os
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

block_cipher = None
here = os.path.abspath(SPECPATH)
is_win = sys.platform.startswith("win")

# One version for everything: text_viewer/__init__.py -> the exe's Windows version resource.
sys.path.insert(0, os.path.join(here, "tools"))
import version_info as _vi  # noqa: E402

_workpath = workpath          # injected by PyInstaller into the spec namespace
os.makedirs(_workpath, exist_ok=True)
version_file = os.path.join(_workpath, "version_info.generated.txt")
with open(version_file, "w", encoding="utf-8") as _fh:
    _fh.write(_vi.render())

# Optional drag-and-drop: bundled when the package is installed, silently skipped otherwise.
try:
    _dnd_data = collect_data_files("tkinterdnd2")
    _dnd_modules = ["tkinterdnd2"]
except Exception:
    _dnd_data, _dnd_modules = [], []

a = Analysis(
    [os.path.join(here, "app.py")],
    pathex=[here],
    binaries=[],
    datas=[(os.path.join(here, "assets", "icon.png"), "assets"),
           (os.path.join(here, "assets", "png"), os.path.join("assets", "png")),
           (os.path.join(here, "NOTICE"), ".")] + _dnd_data,
    # Pygments finds its language definitions by name at run time, and mistune loads its table / strikethrough /
    # task-list / url plug-ins by name, so list all of them explicitly.
    hiddenimports=["PIL._tkinter_finder"] + collect_submodules("pygments.lexers") + collect_submodules("mistune")
    + _dnd_modules,
    excludes=["numpy", "scipy", "pandas", "matplotlib", "PyQt5", "PyQt6", "PySide2", "PySide6",
              "IPython", "pytest", "pydoc", "test", "lib2to3", "setuptools", "pkg_resources"],
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="TekTribeTextViewer",
    console=False,               # GUI app, no console window
    upx=False,
    icon=os.path.join(here, "assets", "icon.ico") if is_win else None,
    version=version_file if is_win else None,
    runtime_tmpdir=None,
)
