"""Shared set-up for the tests: offscreen Qt, and settings kept in a temporary folder (never your real ones)."""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    # Qt's offscreen mode on Windows looks for fonts only in its own (empty) folder and falls back to a nameless
    # font with odd, very wide letters, so the layout tests measured text that no real screen shows. Point it at
    # the Windows fonts so the tests measure Segoe UI, as the real app does.
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    """Every test gets its own empty settings folder, and the old Text Viewer settings are never read."""
    cfg = tmp_path / "config"
    cfg.mkdir()
    monkeypatch.setenv("TEKPAD_CONFIG", str(cfg / "config.json"))
    monkeypatch.setenv("TEKPAD_LEGACY_CONFIG", "")
    yield cfg


@pytest.fixture(scope="session")
def app():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    a = QApplication.instance() or QApplication([])
    a.setStyle("Fusion")
    return a


def pump(secs: float = 0.15):
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    end = time.monotonic() + secs
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)


def flush_deletes():
    """Really delete widgets queued with deleteLater(). processEvents() alone never does this outside a running
    event loop, so closed windows piled up and every later test got slower (all their timers and repaints)."""
    from PySide6.QtCore import QCoreApplication, QEvent
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def look(isolated_config, font_size=10, ui_scale=100, theme="tektribe"):
    """Set the glass kit's look (theme, text size in points, interface scale in %) for the next window."""
    from tekpad.gui.theme import Appearance, ThemeManager, set_manager
    set_manager(ThemeManager(Appearance(theme=theme, font_size=font_size, ui_scale=ui_scale),
                             isolated_config / "appearance.json"))


@pytest.fixture
def make_window(app, isolated_config):
    """make_window(paths=(), width=1400, height=900, font_size=10, ui_scale=100, **settings)."""
    made = []

    def build(paths=(), width=1400, height=900, font_size=10, ui_scale=100, **settings):
        from tekpad.gui.theme.wheel import install_wheel_router
        from tekpad.gui.window import TekPadWindow
        from tekpad.settings import Settings
        look(isolated_config, font_size, ui_scale)
        s = Settings()
        s.watch_files = False
        for k, v in settings.items():
            setattr(s, k, v)
        win = TekPadWindow(s, open_paths=[str(p) for p in paths], restore=False, startup_checks=False)
        win.resize(width, height)
        win.show()
        install_wheel_router()
        assert win.wait_idle(20)
        pump()
        made.append(win)
        return win

    build.keep = made.append          # for windows a test makes itself, so they are cleaned up too

    yield build
    import shiboken6
    for w in made:
        if not shiboken6.isValid(w):         # the test already freed it
            continue
        w._quit_ok = True
        for d in list(w.docs):
            d.qdoc.setModified(False)
        w.close()
        w.deleteLater()
    flush_deletes()
    pump(0.02)
    flush_deletes()
