"""Make the README screenshots in docs/shots/ (TekTribe Ember theme), offscreen. Developer tool.

    QT_QPA_PLATFORM=offscreen python tools/make_shots.py
Uses a throwaway settings folder, so your own settings are never read or changed.
"""
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
TMP = tempfile.mkdtemp(prefix="tekpad-shots-")
os.environ["TEKPAD_CONFIG"] = os.path.join(TMP, "config.json")
os.environ["TEKPAD_LEGACY_CONFIG"] = ""

from PySide6.QtCore import QCoreApplication, QEvent, QPoint  # noqa: E402
from PySide6.QtGui import QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

OUT = os.path.join(ROOT, "docs", "shots")


def pump(secs=0.3):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.005)


def window(width, height, font_size=10, ui_scale=100, paths=()):
    from tekpad.gui.theme import Appearance, ThemeManager, set_manager
    from tekpad.gui.window import TekPadWindow
    from tekpad.settings import Settings
    set_manager(ThemeManager(Appearance(theme="tektribe", font_size=font_size, ui_scale=ui_scale),
                             os.path.join(TMP, "appearance.json")))
    s = Settings()
    s.watch_files = False
    win = TekPadWindow(s, open_paths=list(paths), restore=False, startup_checks=False)
    win.resize(width, height)
    win.show()
    win.wait_idle()
    pump()
    return win


def done(win):
    win._quit_ok = True
    for d in win.docs:
        d.qdoc.setModified(False)
    win.close()
    win.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def save(win, name):
    pump(0.2)
    win.grab().save(os.path.join(OUT, name))
    print(os.path.join(OUT, name))


def main():
    QApplication.instance() or QApplication([])
    QApplication.setStyle("Fusion")
    os.makedirs(OUT, exist_ok=True)
    md = os.path.join(ROOT, "README.md")
    code = os.path.join(ROOT, "tekpad", "gui", "quickbar.py")
    log = os.path.join(ROOT, "CHANGELOG.md")

    win = window(1600, 1000, paths=[code, log, md])
    save(win, "wide.png")
    done(win)

    win = window(1000, 820, font_size=14, ui_scale=150, paths=[code, md])
    win.select(win.docs[0])
    save(win, "narrow.png")
    bar = win.page.quickbar
    bar.more.click()
    pump(0.3)
    shot = win.grab()
    menu = bar.more.menu
    p = QPainter(shot)                       # the menu is its own window, so paint it in where it opened
    at = win.mapFromGlobal(menu.pos())
    p.drawPixmap(QPoint(at.x(), at.y()) * 1, menu.grab())
    p.end()
    shot.save(os.path.join(OUT, "overflow-menu.png"))
    print(os.path.join(OUT, "overflow-menu.png"))
    menu.close()
    done(win)

    win = window(1600, 1000, paths=[md])
    win.open_settings("general")
    save(win, "settings.png")
    win.settings_panel.close_panel()
    win.navigate("about")
    save(win, "about.png")
    done(win)

    win = window(2560, 1400, font_size=28, ui_scale=200, paths=[md])
    win.open_find()
    win.page.findbar.find_edit.setText("TekPad")
    save(win, "large-text.png")
    done(win)


if __name__ == "__main__":
    main()
