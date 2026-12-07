"""Render screenshots of the real GUI with invented sample files only (safe to publish).

Needs a display. On Linux:
    xvfb-run -a -s '-screen 0 1400x900x24'  python tools/capture_preview.py OUTDIR
    xvfb-run -a -s '-screen 0 3840x2160x24' python tools/capture_preview.py OUTDIR --4k
Add --editor to take only the 0.2.0 editor shots.
"""
import os
import sys
import tempfile
import tkinter as tk

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "tests"))

os.environ["TEKTRIBE_TEXT_VIEWER_CONFIG"] = os.path.join(tempfile.mkdtemp(prefix="tv-shots-"), "config.json")

from PIL import ImageGrab  # noqa: E402

import fixtures  # noqa: E402
from text_viewer import scaling  # noqa: E402
from text_viewer.gui import App  # noqa: E402
from text_viewer.settings import Settings  # noqa: E402

TABS = ["garden.py", "notes.md", "garden.json", "run.log", "plan.yaml"]


def grab(win, path):
    win.update()
    x, y, w, h = win.winfo_rootx(), win.winfo_rooty(), win.winfo_width(), win.winfo_height()
    ImageGrab.grab(bbox=(x, y, x + w, y + h), xdisplay=os.environ.get("DISPLAY")).save(path, optimize=True)
    print("saved", path, f"{w}x{h}")


def make_app(samples, theme, scale, geometry, tabs=None, **kw):
    root = tk.Tk()
    root.geometry("+30+30")
    s = Settings()
    s.theme, s.ui_scale, s.remember_window = theme, scale, False
    s.markdown_view = "same"            # the Syntax / Plain shots of notes.md stay source views
    for k, v in kw.items():
        setattr(s, k, v)
    app = App(root, s, open_paths=[samples[n] for n in (tabs or TABS)], restore=False)
    root.geometry(geometry)
    app.wait_idle(60)
    return root, app


def select(app, title):
    app.select(next(d for d in app.docs if d.title() == title))
    app.wait_idle(60)
    app.root.update()


def shoot(outdir, big=False):
    os.makedirs(outdir, exist_ok=True)
    samples = fixtures.build(os.path.join(tempfile.gettempdir(), "sample-files", "garden-notes"))
    scale = 0 if big else 100
    geometry = "2400x1400+30+30" if big else "1180x760+30+30"
    tag = "4k" if big else None
    for theme_name in ("emerald", "light"):
        name = "dark" if theme_name == "emerald" else "light"
        root, app = make_app(samples, theme_name, scale, geometry)
        select(app, "garden.py")
        grab(root, os.path.join(outdir, f"{tag or 'ui'}-{name}-syntax.png"))
        app.set_view(False)
        root.update()
        grab(root, os.path.join(outdir, f"{tag or 'ui'}-{name}-plain.png"))
        app.set_view(True)
        if not big and theme_name == "emerald":
            select(app, "run.log")
            grab(root, os.path.join(outdir, "ui-dark-log.png"))
            select(app, "notes.md")
            grab(root, os.path.join(outdir, "ui-dark-markdown.png"))
            select(app, "run.log")
            app.open_find()
            app.find_var.set("planner")
            root.update()
            root.after(200)
            for _ in range(15):
                root.update()
            grab(root, os.path.join(outdir, "ui-dark-find.png"))
            app.close_find()
            dlg = app.open_settings()
            dlg.win.update()
            grab(dlg.win, os.path.join(outdir, "ui-dark-settings.png"))
            dlg.cancel()
            about = app.open_about()
            about.win.update()
            grab(about.win, os.path.join(outdir, "ui-dark-about.png"))
            about.win.destroy()
        if not big and theme_name == "light":
            select(app, "run.log")
            grab(root, os.path.join(outdir, "ui-light-log.png"))
        app.on_close()

    # Rendered view: a sample README with headings, lists, a table, a quote and code
    rtabs = ["readme.md", "notes.md", "garden.py"]
    rgeo = "2400x1500+30+30" if big else "1180x900+30+30"
    for theme_name in (("emerald", "light") if not big else ("emerald",)):
        name = "dark" if theme_name == "emerald" else "light"
        root, app = make_app(samples, theme_name, scale, rgeo, tabs=rtabs, markdown_view="rendered")
        select(app, "readme.md")
        for _ in range(10):
            root.update()
        grab(root, os.path.join(outdir, f"{tag or 'ui'}-{name}-rendered.png"))
        if not big and theme_name == "emerald":
            app.open_find()
            app.find_var.set("beds")
            root.update()
            root.after(200)
            for _ in range(15):
                root.update()
            grab(root, os.path.join(outdir, "ui-dark-rendered-find.png"))
            app.close_find()
        app.on_close()

    if not big:
        root, app = make_app(samples, "emerald", scale, geometry)
        app.open_paths([samples["image.png"]])
        app.wait_idle(10)
        grab(root, os.path.join(outdir, "ui-dark-binary.png"))
        app.on_close()
        big_path = os.path.join(os.path.dirname(samples["garden.py"]), "server-big.log")
        fixtures.make_big_log(big_path, 2)
        root, app = make_app(samples, "emerald", scale, geometry, syntax_limit_mb=1)
        app.open_paths([big_path])
        app.wait_idle(60)
        for _ in range(10):
            root.update()
        grab(root, os.path.join(outdir, "ui-dark-bigfile.png"))
        app.on_close()


def grab_menu(root, menu, button, path):
    """Pop a header menu open under its button and photograph the window with the menu showing."""
    menu.post(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())
    for _ in range(10):
        root.update()
    root.after(150)
    root.update()
    mx, my = menu.winfo_rootx(), menu.winfo_rooty()
    x, y = root.winfo_rootx(), root.winfo_rooty()
    w = max(root.winfo_width(), mx + menu.winfo_width() - x)
    h = max(root.winfo_height(), my + menu.winfo_height() - y)
    ImageGrab.grab(bbox=(x, y, x + w, y + h), xdisplay=os.environ.get("DISPLAY")).save(path, optimize=True)
    print("saved", path, f"{w}x{h}")
    menu.unpost()
    root.update()


def shoot_editor(outdir, big=False):
    """0.2.0 editor shots: File and Edit menus, the unsaved mark, typing in Syntax (colours caught up) and the Rendered preview."""
    os.makedirs(outdir, exist_ok=True)
    samples = fixtures.build(os.path.join(tempfile.gettempdir(), "sample-files", "garden-notes-edit"))
    scale = 0 if big else 100
    geometry = "2400x1400+30+30" if big else "1180x760+30+30"
    root, app = make_app(samples, "emerald", scale, geometry, tabs=["notes.md", "garden.py"], markdown_view="syntax",
                         default_view="syntax")
    select(app, "notes.md")
    d = app.active
    d.text.mark_set("insert", "3.0")
    d.text.insert("insert", "Edited today: the beans go in after the last frost.\n\n")
    d.text.mark_set("insert", "5.0")
    d.text.see("insert")
    d.text.focus_force()
    app.wait_idle(30)                                          # line numbers and colours catch up
    for _ in range(5):
        root.update()
    if big:
        grab(root, os.path.join(outdir, "4k-dark-editing.png"))
        app.on_close = lambda: None
        root.destroy()
        return
    grab(root, os.path.join(outdir, "ui-dark-editing.png"))
    from text_viewer.dialogs import SaveChangesDialog
    dlg = SaveChangesDialog(app, d.title())                    # what closing an edited tab asks
    for _ in range(10):
        root.update()
    root.after(150)
    root.update()
    grab(root, os.path.join(outdir, "ui-dark-unsaved.png"))
    dlg.done("cancel")
    root.update()
    app.set_view("rendered")
    app.wait_idle(30)
    for _ in range(10):
        root.update()
    grab(root, os.path.join(outdir, "ui-dark-editing-rendered.png"))
    app.set_view(True)
    root.update()
    grab_menu(root, app.build_file_menu(), app.btn_file, os.path.join(outdir, "ui-dark-file-menu.png"))
    grab_menu(root, app.build_edit_menu(), app.btn_edit, os.path.join(outdir, "ui-dark-edit-menu.png"))
    root.destroy()


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "screenshots")
    scaling.make_dpi_aware()
    if "--editor" in sys.argv:
        shoot_editor(out, big="--4k" in sys.argv)
    else:
        shoot(out, big="--4k" in sys.argv)
        shoot_editor(out, big="--4k" in sys.argv)
