"""Start TekPad: the Qt application, the glass look (appearance.json) and the main window."""
from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from .. import APP_NAME, APP_USER_MODEL_ID, APP_VERSION, config
from .theme.manager import install
from .theme.wheel import install_wheel_router


def set_windows_app_id() -> None:
    """Tell Windows this process is TekPad, so the taskbar shows TekPad's own icon."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:  # noqa: BLE001  (cosmetic only)
        pass


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    set_windows_app_id()
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName("TekTribe")
    app.setStyle("Fusion")
    from .window import TekPadWindow, asset_path
    from PySide6.QtGui import QIcon
    app.setWindowIcon(QIcon(asset_path("icon.png")))
    install(config.config_dir())          # appearance.json lives next to TekPad's config.json
    install_wheel_router()
    files = [a for a in argv[1:] if not a.startswith("-")]
    win = TekPadWindow(open_paths=files)
    if win.settings.window_zoomed and win.settings.remember_window:
        win.showMaximized()
    else:
        win.show()
    return app.exec()
