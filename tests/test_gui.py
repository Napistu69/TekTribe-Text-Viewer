"""GUI behaviour tests: tabs, views, colours, find, go to line, errors, big files, Settings, About, scaling.

They need a display (Windows, or `xvfb-run -a` on Linux) and skip themselves without one. Config goes to a temp
file, never the user's own. Message boxes and file pickers are replaced so nothing blocks.
"""
from __future__ import annotations

import gc
import os
import shutil
import stat
import sys
import tempfile
import threading
import time
import tkinter as tk
import _tkinter
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

from text_viewer import scaling as _scaling_for_dpi  # noqa: E402
_scaling_for_dpi.make_dpi_aware()          # before the first Tk(), the same order as gui.main


def _display_ok() -> bool:
    try:
        r = tk.Tk()
        r.destroy()
        return True
    except tk.TclError:
        return False


HAVE_DISPLAY = _display_ok()

import fixtures  # noqa: E402
from text_viewer import APP_VERSION, highlight, reader, scaling, updates  # noqa: E402
from text_viewer import theme as T  # noqa: E402
from text_viewer.settings import Settings  # noqa: E402

if HAVE_DISPLAY:
    from text_viewer.dialogs import GoToDialog  # noqa: E402
    from text_viewer.docview import BINARY, ERROR, READY  # noqa: E402
    from text_viewer.gui import App, make_root, parse_args  # noqa: E402


def walk(widget):
    yield widget
    for c in widget.winfo_children():
        yield from walk(c)


def texts(widget):
    out = []
    for w in walk(widget):
        try:
            out.append(str(w.cget("text")))
        except tk.TclError:
            pass
    return out


def tagged(text_widget, tag):
    ranges = text_widget.tag_ranges(tag)
    return [text_widget.get(ranges[i], ranges[i + 1]) for i in range(0, len(ranges), 2)]


def snapshot(path):
    st = os.stat(path)
    with open(path, "rb") as fh:
        return fh.read(), st.st_mtime_ns, st.st_size


@unittest.skipUnless(HAVE_DISPLAY, "no display (use xvfb-run -a)")
class GuiCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="tv-gui-")
        cls.files = fixtures.build(os.path.join(cls.tmp, "samples"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.cfg = os.path.join(tempfile.mkdtemp(prefix="tv-cfg-", dir=self.tmp), "config.json")
        self.env = mock.patch.dict(os.environ, {"TEKTRIBE_TEXT_VIEWER_CONFIG": self.cfg})
        self.env.start()
        self.msgs = []
        for name in ("showwarning", "showinfo", "showerror"):
            p = mock.patch(f"tkinter.messagebox.{name}", side_effect=lambda *a, **k: self.msgs.append((a, k)))
            p.start()
            self.addCleanup(p.stop)
        # Save As, "Save changes?" and yes/no questions must never block a test: by default they answer
        # Cancel / No. Tests that need an answer set app.ask_save_as / ask_unsaved / confirm themselves.
        for name, value in (("_ask_save_as_native", ""), ("_ask_unsaved_native", "cancel"), ("_confirm_native", False)):
            p = mock.patch.object(App, name, lambda *a, _v=value, **k: _v) if HAVE_DISPLAY else None
            if p is not None:
                p.start()
                self.addCleanup(p.stop)
        self.root = tk.Tk()
        self.addCleanup(self._close)

    def _close(self):
        try:
            for job in self.root.tk.splitlist(self.root.tk.call("after", "info")):
                self.root.after_cancel(job)
            for w in list(self.root.winfo_children()):
                if isinstance(w, tk.Toplevel):
                    w.destroy()
            self.root.destroy()
        except tk.TclError:
            pass
        self.env.stop()
        scaling.set_factor(1.0)
        # Free this test's Tk objects here, on the main thread. Left for later, a collection could run on a file
        # reader thread of the next test and abort the run ("Tcl_AsyncDelete: async handler deleted by the wrong
        # thread").
        gc.collect()

    def pump(self, ms=250):
        end = time.time() + ms / 1000
        while time.time() < end:
            self.root.update()
            time.sleep(0.01)

    def path(self, name):
        return self.files[name]

    def one_event(self):
        """Handle a single pending event, the way the real main loop does, and say how long it took."""
        t0 = time.perf_counter()
        n = self.root.tk.dooneevent(_tkinter.DONT_WAIT)
        return n, time.perf_counter() - t0

    def make(self, files=(), restore=False, root=None, **kw) -> "App":
        s = kw.pop("settings", None) or Settings()
        s.ui_scale = kw.pop("ui_scale", 100)
        s.remember_window = False
        s.markdown_view = "same"             # older tests look at the source of notes.md; Rendered tests ask for it
        for k, v in kw.items():
            setattr(s, k, v)
        app = App(root or self.root, s, open_paths=[self.path(f) if f in self.files else f for f in files], restore=restore)
        self.assertTrue(app.wait_idle(60))
        return app

    def key(self, app, seq):
        app.root.focus_force()
        app.root.event_generate(seq)
        self.pump(60)


class TabTests(GuiCase):
    def test_each_file_gets_its_own_tab_and_the_last_one_is_shown(self):
        app = self.make(["garden.py", "notes.md", "run.log"])
        self.assertEqual([d.title() for d in app.docs], ["garden.py", "notes.md", "run.log"])
        self.assertIs(app.active, app.docs[2])
        self.assertEqual(len(app.tab_widgets), 3)
        self.assertTrue(app.docs[2].winfo_ismapped())
        self.assertFalse(app.docs[0].winfo_ismapped())

    def test_opening_the_same_file_again_just_focuses_its_tab(self):
        app = self.make(["garden.py", "notes.md"])
        app.open_paths([self.path("garden.py")])
        self.assertEqual(len(app.docs), 2)
        self.assertIs(app.active, app.docs[0])
        sneaky = os.path.join(os.path.dirname(self.path("garden.py")), ".", "garden.py")
        app.open_paths([sneaky])
        self.assertEqual(len(app.docs), 2)
        link = os.path.join(self.tmp, "link-to-notes.md")
        try:
            if not os.path.lexists(link):
                os.symlink(self.path("notes.md"), link)
        except (OSError, NotImplementedError):
            return                                  # Windows without symlink rights: nothing more to check
        app.open_paths([link])
        self.assertEqual(len(app.docs), 2)
        self.assertIs(app.active, app.docs[1])

    def test_open_dialog_with_several_files_at_once(self):
        app = self.make()
        app.ask_open = lambda: (self.path("garden.py"), self.path("plan.yaml"), self.path("beds.csv"))
        app.open_dialog()
        self.assertTrue(app.wait_idle(30))
        self.assertEqual(len(app.docs), 3)
        self.assertEqual(app.settings.last_folder, os.path.dirname(self.path("garden.py")))

    def test_close_by_x_button_middle_click_and_ctrl_w(self):
        app = self.make(["garden.py", "notes.md", "run.log", "plan.yaml"])
        d0, d1, d2, d3 = app.docs
        app.close(d3)
        self.assertEqual(len(app.docs), 3)
        self.assertIs(app.active, d2)                      # the neighbour takes over
        f, accent, row, lab, x = app.tab_widgets[d1]
        x.event_generate("<Button-1>")
        self.pump(50)
        self.assertEqual([d.title() for d in app.docs], ["garden.py", "run.log"])
        lab2 = app.tab_widgets[d0][3]
        lab2.event_generate("<Button-2>")                    # middle click
        self.pump(50)
        self.assertEqual([d.title() for d in app.docs], ["run.log"])
        self.key(app, "<Control-w>")
        self.assertEqual(app.docs, [])
        self.assertIsNone(app.active)
        self.assertTrue(app.empty.winfo_ismapped())          # the welcome page comes back
        self.key(app, "<Control-w>")                         # closing nothing is harmless

    def test_closing_the_active_tab_picks_a_neighbour(self):
        app = self.make(["garden.py", "notes.md", "run.log"])
        app.select(app.docs[1])
        app.close(app.docs[1])
        self.assertEqual(app.active.title(), "run.log")
        app.close(app.docs[1])
        self.assertEqual(app.active.title(), "garden.py")

    def test_ctrl_tab_cycles_forward_and_backward_with_wrap(self):
        app = self.make(["garden.py", "notes.md", "run.log"])
        self.assertEqual(app.active.title(), "run.log")
        self.key(app, "<Control-Tab>")
        self.assertEqual(app.active.title(), "garden.py")
        self.key(app, "<Control-Tab>")
        self.assertEqual(app.active.title(), "notes.md")
        self.key(app, "<Control-Shift-Tab>")
        self.assertEqual(app.active.title(), "garden.py")
        self.key(app, "<Control-Shift-Tab>")
        self.assertEqual(app.active.title(), "run.log")
        self.key(app, "<Control-Prior>")
        self.assertEqual(app.active.title(), "notes.md")

    def test_cycling_with_one_tab_does_nothing(self):
        app = self.make(["garden.py"])
        app.cycle(1)
        self.assertEqual(app.active.title(), "garden.py")

    def test_reopen_closed_tab(self):
        app = self.make(["garden.py", "notes.md"])
        app.close(app.docs[1])
        self.key(app, "<Control-Shift-T>")
        self.assertTrue(app.wait_idle(10))
        self.assertEqual([d.title() for d in app.docs], ["garden.py", "notes.md"])
        self.assertFalse(app.reopen_closed())

    def test_tab_list_menu_and_recent_menu_build(self):
        app = self.make(["garden.py", "notes.md"])
        with mock.patch("tkinter.Menu.tk_popup"):
            app.tab_list_menu()
            app.recent_menu()
            app.tab_context_menu(mock.Mock(x_root=5, y_root=5), app.docs[0])

    def test_many_tabs_stay_reachable(self):
        app = self.make()
        names = []
        for i in range(30):
            p = os.path.join(self.tmp, f"many-{i:02d}-with-a-longish-file-name.txt")
            with open(p, "w") as fh:
                fh.write(f"file {i}\n")
            names.append(p)
        app.open_paths(names)
        self.assertTrue(app.wait_idle(30))
        self.assertEqual(len(app.docs), 30)
        self.pump(100)
        app.select(app.docs[0])
        self.pump(100)
        first = app.tab_widgets[app.docs[0]][0]
        self.assertGreaterEqual(first.winfo_rootx(), app.tab_canvas.winfo_rootx() - 1)
        app.select(app.docs[-1])
        self.pump(100)
        last = app.tab_widgets[app.docs[-1]][0]
        self.assertLessEqual(last.winfo_rootx() + last.winfo_width(),
                             app.tab_canvas.winfo_rootx() + app.tab_canvas.winfo_width() + 2)

    def test_command_line_paths(self):
        self.assertEqual(parse_args(["a.txt", "--diagnose", "b.txt", ""]), ["a.txt", "b.txt"])
        app = self.make(["garden.py", "notes.md"])
        self.assertEqual(app.active.title(), "notes.md")


class SessionTests(GuiCase):
    def test_tabs_come_back_next_time_with_the_same_active_tab(self):
        app = self.make(["garden.py", "notes.md", "run.log"])
        app.select(app.docs[1])
        app.on_close()
        self.root = tk.Tk()
        again = App(self.root, Settings.load(), open_paths=[], restore=True)
        self.assertTrue(again.wait_idle(30))
        self.assertEqual([d.title() for d in again.docs], ["garden.py", "notes.md", "run.log"])
        self.assertEqual(again.active.title(), "notes.md")
        self.assertEqual(again.active.state, READY)

    def test_only_the_active_restored_tab_is_read_until_you_open_the_others(self):
        app = self.make(["garden.py", "notes.md", "run.log"])
        app.select(app.docs[0])
        app.on_close()
        self.root = tk.Tk()
        again = App(self.root, Settings.load(), restore=True)
        self.assertTrue(again.wait_idle(30))
        self.assertEqual(again.docs[0].state, READY)
        self.assertTrue(all(d.deferred for d in again.docs[1:]))
        again.select(again.docs[2])
        self.assertTrue(again.wait_idle(30))
        self.assertEqual(again.docs[2].state, READY)

    def test_files_that_vanished_are_skipped_with_a_note(self):
        gone = os.path.join(self.tmp, "will-vanish.txt")
        with open(gone, "w") as fh:
            fh.write("x")
        app = self.make([gone, "garden.py"])
        app.on_close()
        os.remove(gone)
        self.root = tk.Tk()
        again = App(self.root, Settings.load(), restore=True)
        self.assertTrue(again.wait_idle(30))
        self.assertEqual([d.title() for d in again.docs], ["garden.py"])
        self.assertIn("1 file from last time was not found", again.status_msg)

    def test_switching_the_setting_off_starts_empty(self):
        app = self.make(["garden.py"])
        app.settings.restore_session = False
        app.on_close()
        self.root = tk.Tk()
        again = App(self.root, Settings.load(), restore=True)
        self.assertEqual(again.docs, [])

    def test_command_line_files_are_added_to_the_restored_ones(self):
        app = self.make(["garden.py"])
        app.on_close()
        self.root = tk.Tk()
        again = App(self.root, Settings.load(), open_paths=[self.path("notes.md")], restore=True)
        self.assertTrue(again.wait_idle(30))
        self.assertEqual([d.title() for d in again.docs], ["garden.py", "notes.md"])
        self.assertEqual(again.active.title(), "notes.md")

    def test_recent_files_are_remembered_and_deduplicated(self):
        app = self.make(["garden.py", "notes.md", "garden.py"])
        self.pump(50)           # the session file is written in a later turn
        self.assertEqual(Settings.load().recent_files[:2], [self.path("notes.md"), self.path("garden.py")])
        app.clear_recent()
        self.assertEqual(Settings.load().recent_files, [])

    def test_a_missing_recent_file_is_dropped_politely(self):
        app = self.make()
        app.settings.recent_files = [os.path.join(self.tmp, "ghost.txt")]
        app._open_recent(app.settings.recent_files[0])
        self.assertEqual(app.settings.recent_files, [])
        self.assertEqual(app.docs, [])
        self.assertIn("isn't there any more", app.status_msg)


class ViewTests(GuiCase):
    def colour_of(self, doc, tag):
        return str(doc.text.tag_cget("syn_" + tag, "foreground"))

    def test_syntax_view_colours_code_by_default(self):
        app = self.make(["garden.py"])
        d = app.active
        self.assertTrue(d.syntax_on)
        self.assertIn("import", tagged(d.text, "syn_kw"))
        self.assertIn("Garden", tagged(d.text, "syn_type") + tagged(d.text, "syn_func"))
        self.assertEqual(self.colour_of(d, "kw"), highlight.syntax_colours()["kw"])
        self.assertEqual(d.status()["language"], "Python")

    def test_one_click_between_plain_and_syntax_on_the_same_tab(self):
        app = self.make(["garden.py"])
        d = app.active
        app.btn_plain._click(None)
        self.assertFalse(d.syntax_on)
        self.assertEqual(self.colour_of(d, "kw"), "")
        self.assertEqual(d.text.get("1.0", "1.20"), '"""A tiny example mo')             # same text either way
        app.btn_syntax._click(None)
        self.assertTrue(d.syntax_on)
        self.assertEqual(self.colour_of(d, "kw"), highlight.syntax_colours()["kw"])
        self.assertEqual(app.btn_syntax.kind, "primary")
        self.assertEqual(app.btn_plain.kind, "ghost")

    def test_keyboard_shortcut_toggles_the_view(self):
        # 0.2.0: Ctrl+Shift+S is Save As (as in Notepad), so the Plain / Syntax switch moved to Ctrl+Shift+H.
        app = self.make(["garden.py"])
        self.key(app, "<Control-Shift-H>")
        self.assertFalse(app.active.syntax_on)
        self.key(app, "<Control-Shift-H>")
        self.assertTrue(app.active.syntax_on)

    def test_the_view_is_per_tab(self):
        app = self.make(["garden.py", "garden.json"])
        a, b = app.docs
        app.set_view(False)                      # b is active
        self.assertFalse(b.syntax_on)
        self.assertTrue(a.syntax_on)
        app.select(a)
        self.assertEqual(app.btn_syntax.kind, "primary")
        app.select(b)
        self.assertEqual(app.btn_plain.kind, "primary")
        self.assertEqual(self.colour_of(a, "kw"), highlight.syntax_colours()["kw"])
        self.assertEqual(self.colour_of(b, "tag"), "")

    def test_global_default_can_be_plain_and_a_tab_can_still_switch_on(self):
        app = self.make(["garden.py"], default_view="plain")
        d = app.active
        self.assertFalse(d.syntax_on)
        self.assertEqual(tagged(d.text, "syn_kw"), [])
        app.set_view(True)
        self.assertTrue(app.wait_idle(30))
        self.assertIn("import", tagged(d.text, "syn_kw"))

    def test_language_is_detected_and_can_be_chosen_by_hand(self):
        app = self.make(["plain.txt"])
        d = app.active
        self.assertEqual(app.lang_var.get(), "Auto: Plain text")
        self.assertEqual(tagged(d.text, "syn_kw"), [])
        app.lang_var.set("Python")
        app.cb_lang.event_generate("<<ComboboxSelected>>")
        self.assertTrue(app.wait_idle(10))
        self.assertEqual(d.language, "Python")
        self.assertEqual(d.status()["language"], "Python")
        app.lang_var.set(highlight.AUTO)
        app.cb_lang.event_generate("<<ComboboxSelected>>")
        self.assertEqual(app.lang_var.get(), "Auto: Plain text")

    def test_picking_a_language_recolours_the_text(self):
        app = self.make(["garden.json"])
        d = app.active
        self.assertIn('"garden"', tagged(d.text, "syn_tag"))
        app.set_view(True)
        d.set_language("Plain text")
        self.assertTrue(app.wait_idle(10))
        self.assertEqual(tagged(d.text, "syn_tag"), [])
        d.set_language("YAML")
        self.assertTrue(app.wait_idle(10))
        self.assertTrue(tagged(d.text, "syn_str") or tagged(d.text, "syn_tag"))

    def test_each_sample_kind_gets_colour(self):
        app = self.make(["notes.md", "plan.yaml", "run.log", "garden.json"])
        for d in app.docs:
            got = [t for t in highlight.TAG_NAMES if d.text.tag_ranges("syn_" + t)]
            self.assertTrue(got, d.title())
        log = next(d for d in app.docs if d.title() == "run.log")
        self.assertIn("ERROR", tagged(log.text, "syn_err"))
        self.assertIn("WARN", tagged(log.text, "syn_warn"))
        md = next(d for d in app.docs if d.title() == "notes.md")
        self.assertTrue(tagged(md.text, "syn_head"))

    def test_colours_follow_the_theme_without_reopening_anything(self):
        app = self.make(["garden.py"])
        d = app.active
        before_text_widget = d.text
        dark_kw = self.colour_of(d, "kw")
        dark_bg = str(d.text.cget("bg"))
        new = app.settings.copy()
        new.theme = "light"
        app.apply_settings(new)
        self.pump(100)
        self.assertIs(app.active.text, before_text_widget)
        self.assertIn("import", tagged(d.text, "syn_kw"))
        self.assertNotEqual(self.colour_of(d, "kw"), dark_kw)
        self.assertNotEqual(str(d.text.cget("bg")), dark_bg)
        self.assertFalse(T.is_dark(str(d.text.cget("bg"))))
        self.assertGreaterEqual(T.contrast(self.colour_of(d, "kw"), str(d.text.cget("bg"))), 4.5)

    def test_every_theme_applies_and_stays_readable_on_screen(self):
        app = self.make(["garden.py", "run.log"])
        for key in T.PRESETS:
            new = app.settings.copy()
            new.theme = key
            app.apply_settings(new)
            for d in app.docs:
                bg = str(d.text.cget("bg"))
                self.assertGreaterEqual(T.contrast(str(d.text.cget("fg")), bg), 4.5, key)
                for tag in highlight.TAG_NAMES:
                    self.assertGreaterEqual(T.contrast(self.colour_of(d, tag), bg), 4.5, f"{key}:{tag}")

    def test_word_wrap_and_line_numbers(self):
        app = self.make(["garden.py"])
        d = app.active
        self.assertEqual(str(d.text.cget("wrap")), "none")
        app.wrap_var.set(True)
        app.toggle_wrap()
        self.assertEqual(str(d.text.cget("wrap")), "word")
        self.key(app, "<Alt-z>")
        self.assertEqual(str(d.text.cget("wrap")), "none")
        self.pump(100)
        nums = [d.gutter.itemcget(i, "text") for i in d.gutter.find_all()]
        self.assertEqual(nums[:3], ["1", "2", "3"])
        app.lines_var.set(False)
        app.toggle_lines()
        self.assertFalse(d.gutter.winfo_ismapped())
        self.assertFalse(Settings.load().line_numbers)

    def test_wrapped_lines_get_one_number(self):
        p = os.path.join(self.tmp, "longline.txt")
        with open(p, "w") as fh:
            fh.write("word " * 400 + "\nsecond\n")
        app = self.make([p], word_wrap=True)
        self.pump(200)
        nums = [app.active.gutter.itemcget(i, "text") for i in app.active.gutter.find_all()]
        self.assertEqual(nums, ["1", "2"])

    def test_zoom_changes_the_text_size_and_is_remembered(self):
        app = self.make(["garden.py"])
        size = int(app.f_text.cget("size"))
        self.key(app, "<Control-plus>")
        self.assertEqual(int(app.f_text.cget("size")), size + 1)
        self.key(app, "<Control-minus>")
        self.key(app, "<Control-minus>")
        self.assertEqual(int(app.f_text.cget("size")), size - 1)
        self.assertEqual(Settings.load().text_zoom, -1)
        self.key(app, "<Control-0>")
        self.assertEqual(int(app.f_text.cget("size")), size)
        app.active.text.event_generate("<Control-Button-4>")
        self.assertEqual(app.settings.text_zoom, 1)

    def test_copy_selection_or_the_whole_small_file(self):
        app = self.make(["plain.txt"])
        d = app.active
        d.text.tag_add("sel", "1.0", "1.4")
        app.copy_action()
        self.assertEqual(self.root.clipboard_get(), "Just")
        d.text.tag_remove("sel", "1.0", "end")
        app.copy_action()
        self.assertEqual(self.root.clipboard_get(), "Just some words.\nA second line.")
        d.text.focus_force()
        d.text.event_generate("<Control-a>")
        self.assertEqual(d.selection(), "Just some words.\nA second line.")
        self.root.clipboard_clear()
        d.text.event_generate("<<Copy>>")                      # Ctrl+C straight from the text area also works
        self.assertEqual(self.root.clipboard_get(), "Just some words.\nA second line.")

    def test_status_bar_shows_the_facts(self):
        app = self.make(["old.txt"])
        shown = {k: v.cget("text") for k, v in app.st_labels.items()}
        self.assertEqual(shown["encoding"], "Windows-1252")
        self.assertEqual(shown["newline"], "CRLF")
        self.assertEqual(shown["lines"], "2 lines")
        self.assertEqual(shown["language"], "Plain text")
        self.assertTrue(shown["size"].endswith(" B"))
        self.assertIn("old.txt", app.st_left.cget("text"))
        self.assertIn("old.txt", self.root.title())
        d = app.active
        d.text.mark_set("insert", "2.3")
        d._notify()
        self.assertEqual(app.st_labels["pos"].cget("text"), "Ln 2, Col 4")

    def test_utf16_and_bom_files_are_named_in_the_status_bar(self):
        app = self.make(["utf16.txt", "bom.txt"])
        self.assertEqual(app.st_labels["encoding"].cget("text"), "UTF-8 with BOM")
        app.select(app.docs[0])
        self.assertEqual(app.st_labels["encoding"].cget("text"), "UTF-16 LE with BOM")
        self.assertIn("Café menu", app.docs[0].text.get("1.0", "end"))

    def test_empty_file_and_emoji_open_fine(self):
        app = self.make(["empty.txt", "emoji.txt"])
        self.assertEqual(app.docs[0].text.get("1.0", "end-1c"), "")
        self.assertEqual(app.docs[0].state, READY)
        self.assertIn("\U0001F331", app.docs[1].text.get("1.0", "end"))
        self.assertEqual(app.docs[1].total_lines(), 2)

    def test_emoji_do_not_shift_the_colours_that_follow(self):
        p = os.path.join(self.tmp, "emoji.py")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write('x = "\U0001F331\U0001F331"  # \U0001F33F done\ndef f(): pass\n')
        app = self.make([p])
        d = app.active
        self.assertEqual(tagged(d.text, "syn_com")[0].split()[-1], "done")
        self.assertIn("def", tagged(d.text, "syn_kw"))


class ReadOnlyGuiTests(GuiCase):
    def test_nothing_the_app_does_changes_any_file(self):
        before = {n: snapshot(p) for n, p in self.files.items()}
        app = self.make(list(self.files))
        for d in app.docs:
            app.select(d)
            app.set_view(False)
            app.set_view(True)
            app.open_find()
            app.find_var.set("a")
            self.pump(150)
            app.find_step(True)
            app.zoom(1)
            app.copy_action()
            d.reload()
            self.assertTrue(app.wait_idle(20))
        app.goto_line(2)
        app.on_close()
        after = {n: snapshot(p) for n, p in self.files.items()}
        self.assertEqual(before, after)

    def test_typing_changes_the_text_on_screen_but_never_the_file_until_save(self):
        # 0.2.0: Plain and Syntax are editable (this tab opens in Syntax). Keys change the text area only;
        # the file on disk stays byte-for-byte the same until you press Save.
        app = self.make(["plain.txt"])
        d = app.active
        self.assertEqual(d.view_name(), "syntax")
        d.text.focus_force()
        for seq in ("<KeyPress-a>", "<Return>", "<BackSpace>", "<Delete>", "<Control-v>", "<Control-x>", "<<Paste>>", "<<Cut>>"):
            d.text.event_generate(seq)
        self.pump(50)
        self.assertEqual(str(d.text.cget("state")), "normal")
        self.assertNotEqual(d.text.get("1.0", "end-1c"), "Just some words.\nA second line.")
        self.assertEqual(snapshot(self.path("plain.txt"))[0], b"Just some words.\nA second line.\n")
        app.ask_unsaved = lambda doc: "discard"
        app.on_close()
        self.assertEqual(snapshot(self.path("plain.txt"))[0], b"Just some words.\nA second line.\n")
        self.root = tk.Tk()

    def test_a_read_only_file_opens_and_the_app_leaves_it_alone(self):
        p = os.path.join(self.tmp, "ro.txt")
        with open(p, "w") as fh:
            fh.write("read me\n")
        os.chmod(p, stat.S_IREAD)
        try:
            before = snapshot(p)
            app = self.make([p])
            self.assertEqual(app.active.text.get("1.0", "end-1c"), "read me")
            app.on_close()
            self.assertEqual(snapshot(p), before)
            self.assertFalse(os.access(p, os.W_OK))          # still read-only afterwards
        finally:
            os.chmod(p, stat.S_IREAD | stat.S_IWRITE)


class FindTests(GuiCase):
    def setup_doc(self, name="run.log"):
        app = self.make([name])
        return app, app.active

    def test_find_next_previous_wrap_and_count(self):
        app, d = self.setup_doc()
        app.open_find()
        app.find_var.set("planner")
        self.pump(250)
        self.assertTrue(app.find_visible)
        self.assertEqual(tagged(d.text, "find_cur"), ["planner"])
        self.assertEqual(len(tagged(d.text, "find_all")), 3)
        self.assertEqual(app.find_lbl.cget("text"), "1 of 3")
        app.find_step(True)
        self.assertEqual(app.find_lbl.cget("text"), "2 of 3")
        self.assertEqual(d.cursor_pos()[0], 2)
        app.find_step(True)
        app.find_step(True)
        self.assertIn("1 of 3", app.find_lbl.cget("text"))
        self.assertIn("wrapped", app.find_lbl.cget("text"))
        app.find_step(False)
        self.assertIn("3 of 3", app.find_lbl.cget("text"))
        self.key(app, "<F3>")
        self.assertIn("1 of 3", app.find_lbl.cget("text"))
        self.key(app, "<Shift-F3>")
        self.assertIn("3 of 3", app.find_lbl.cget("text"))

    def test_match_case(self):
        app, d = self.setup_doc()
        app.open_find()
        app.find_var.set("error")
        self.pump(250)
        self.assertEqual(len(tagged(d.text, "find_all")), 1)
        app.case_var.set(True)
        app._find_typed()
        self.pump(250)
        self.assertEqual(app.find_lbl.cget("text"), "Not found")
        self.assertEqual(tagged(d.text, "find_all"), [])

    def test_not_found_and_empty_query(self):
        app, d = self.setup_doc()
        app.open_find()
        app.find_var.set("zzzz-not-here")
        self.pump(250)
        self.assertEqual(app.find_lbl.cget("text"), "Not found")
        app.find_var.set("")
        self.pump(250)
        self.assertEqual(app.find_lbl.cget("text"), "")
        self.assertEqual(tagged(d.text, "find_cur"), [])

    def test_typing_extends_the_same_match(self):
        app, d = self.setup_doc()
        app.open_find()
        for q in ("W", "WA", "WARN"):
            app.find_var.set(q)
            self.pump(220)
        self.assertEqual(tagged(d.text, "find_cur"), ["WARN"])
        self.assertEqual(d.cursor_pos()[0], 3)

    def test_ctrl_f_prefills_from_a_selection_and_escape_closes(self):
        app, d = self.setup_doc()
        d.text.tag_add("sel", "3.20", "3.25")
        self.key(app, "<Control-f>")
        self.assertTrue(app.find_visible)
        self.assertEqual(app.find_var.get(), d.selection())
        app.find_entry.focus_force()
        app.find_entry.event_generate("<Escape>")
        self.pump(50)
        self.assertFalse(app.find_visible)
        self.assertFalse(app.findbar.winfo_ismapped())
        self.assertEqual(tagged(d.text, "find_all"), [])

    def test_find_works_in_every_tab_and_follows_the_active_one(self):
        app = self.make(["run.log", "garden.py"])
        app.open_find()
        app.find_var.set("def")
        self.pump(250)
        self.assertEqual(app.find_lbl.cget("text").split()[-1], "2")
        app.select(app.docs[0])
        self.pump(250)
        self.assertEqual(app.find_lbl.cget("text"), "Not found")

    def test_find_in_a_big_file_stays_quick(self):
        p = os.path.join(self.tmp, "findbig.txt")
        with open(p, "w") as fh:
            fh.write("lorem ipsum dolor sit amet\n" * 200_000)
        app = self.make([p], default_view="plain")
        app.open_find()
        t0 = time.time()
        app.find_var.set("ipsum")
        self.pump(600)
        self.assertLess(time.time() - t0 - 0.6, 3.0)
        self.assertIn("matches", app.find_lbl.cget("text"))     # capped, so it says so

    def test_find_does_not_crash_when_nothing_is_open(self):
        app = self.make()
        app.open_find()
        app.find_step(True)
        self.assertFalse(app.find_visible)


class GoToLineTests(GuiCase):
    def test_goto_scrolls_marks_and_reports(self):
        p = os.path.join(self.tmp, "hundred.txt")
        with open(p, "w") as fh:
            fh.write("".join(f"line {i}\n" for i in range(1, 501)))
        app = self.make([p])
        d = app.active
        self.assertEqual(app.goto_line(250) or d.cursor_pos(), (250, 1))
        self.pump(80)
        self.assertEqual(tagged(d.text, "goto")[0].strip(), "line 250")
        self.assertIsNotNone(d.text.dlineinfo("250.0"))       # scrolled into view
        self.assertEqual(d.goto_line(10_000), 500)             # clamped to the last line
        self.assertEqual(d.goto_line(-5), 1)

    def test_dialog_validates_and_goes(self):
        app = self.make(["garden.py"])
        d = app.active
        dlg = app.goto_dialog()
        self.assertIsInstance(dlg, GoToDialog)
        dlg.var.set("abc")
        dlg.ok()
        self.assertIn("whole number", dlg.note.cget("text"))
        dlg.var.set("5")
        dlg.ok()
        self.assertEqual(d.cursor_pos()[0], 5)
        self.pump(50)
        dlg = app.goto_dialog()
        dlg.var.set("99,999")
        dlg.ok()
        self.assertEqual(d.cursor_pos()[0], d.total_lines())

    def test_ctrl_g_opens_the_dialog(self):
        app = self.make(["garden.py"])
        self.key(app, "<Control-g>")
        self.assertTrue(any(isinstance(w, tk.Toplevel) for w in self.root.winfo_children()))


class BinaryAndErrorTests(GuiCase):
    def test_binary_file_shows_a_friendly_panel_not_garbage(self):
        app = self.make(["image.png"])
        d = app.active
        self.assertEqual(d.state, BINARY)
        self.assertEqual(d.text.get("1.0", "end-1c"), "")
        shown = " ".join(texts(d.panel))
        self.assertIn("doesn't look like a text file", shown)
        self.assertIn("PNG image", shown)
        self.assertIn("Nothing was changed", shown)
        self.assertFalse(d.text.winfo_ismapped())
        self.assertIn("⚠", app.tab_widgets[d][3].cget("text"))

    def test_show_anyway_opens_it_as_text_with_a_warning(self):
        app = self.make(["image.png"])
        d = app.active
        d.show_binary_as_text()
        self.assertTrue(app.wait_idle(10))
        self.assertEqual(d.state, READY)
        self.assertTrue(d.text.get("1.0", "end-1c"))
        self.assertNotIn("\x00", d.text.get("1.0", "end"))
        self.assertTrue(d.banner_frame.winfo_ismapped())

    def test_missing_file_gets_a_clear_message_and_try_again_works(self):
        p = os.path.join(self.tmp, "late.txt")
        if os.path.exists(p):
            os.remove(p)
        app = self.make([p])
        d = app.active
        self.assertEqual(d.state, ERROR)
        self.assertIn("can't find", " ".join(texts(d.panel)))
        self.assertIn("late.txt", " ".join(texts(d.panel)))
        self.assertEqual(Settings.load().recent_files, [])           # a failed open is not "recent"
        with open(p, "w") as fh:
            fh.write("now it exists\n")
        d.reload()
        self.assertTrue(app.wait_idle(10))
        self.assertEqual(d.state, READY)
        self.assertEqual(d.text.get("1.0", "end-1c"), "now it exists")

    def test_locked_file(self):
        err = PermissionError(13, "in use")
        err.winerror = 32
        with mock.patch("text_viewer.reader.open", create=True, side_effect=err):
            app = self.make(["plain.txt"])
        self.assertEqual(app.active.state, ERROR)
        self.assertIn("Another program is using", " ".join(texts(app.active.panel)))

    def test_permission_denied_file(self):
        with mock.patch("text_viewer.reader.open", create=True, side_effect=PermissionError(13, "denied")):
            app = self.make(["plain.txt"])
        self.assertIn("permission", " ".join(texts(app.active.panel)))

    def test_folder(self):
        app = self.make([self.tmp])
        self.assertEqual(app.active.state, ERROR)
        self.assertIn("folder", " ".join(texts(app.active.panel)))

    def test_one_bad_tab_does_not_stop_the_others(self):
        app = self.make(["garden.py", os.path.join(self.tmp, "nope.txt"), "notes.md"])
        self.assertEqual([d.state for d in app.docs], [READY, ERROR, READY])
        app.select(app.docs[1])
        app.open_find()                    # find on an error tab is simply ignored
        app.goto_dialog()
        app.copy_action()


class DiskChangeTests(GuiCase):
    def fresh(self, content="first\nsecond\n"):
        p = os.path.join(tempfile.mkdtemp(dir=self.tmp), "watched.txt")
        with open(p, "w") as fh:
            fh.write(content)
        return p

    def test_changed_file_offers_a_reload_without_a_popup(self):
        p = self.fresh()
        app = self.make([p])
        d = app.active
        d.check_disk()
        self.assertFalse(d.banner_frame.winfo_ismapped())
        time.sleep(0.02)
        with open(p, "a") as fh:                         # another program edits the file
            fh.write("third\n")
        os.utime(p, ns=(time.time_ns(), time.time_ns() + 5_000_000))
        d.check_disk()
        self.pump(50)
        self.assertTrue(d.banner_frame.winfo_ismapped())
        self.assertIn("changed on disk", " ".join(texts(d.banner_frame)))
        self.assertEqual(self.msgs, [])
        self.assertNotIn("third", d.text.get("1.0", "end"))      # nothing moves until you say so
        d.reload()
        self.assertTrue(app.wait_idle(10))
        self.assertEqual(d.text.get("1.0", "end-1c"), "first\nsecond\nthird")
        self.assertFalse(d.banner_frame.winfo_ismapped())

    def test_the_notice_is_shown_once_per_change(self):
        p = self.fresh()
        app = self.make([p])
        d = app.active
        with open(p, "a") as fh:
            fh.write("more\n")
        d.check_disk()
        d.clear_banner()
        d.check_disk()
        self.assertFalse(d.banner_frame.winfo_ismapped())

    def test_deleted_file_is_noticed_and_the_last_copy_stays(self):
        p = self.fresh()
        app = self.make([p])
        d = app.active
        os.remove(p)
        d.check_disk()
        self.pump(50)
        self.assertIn("moved or deleted", " ".join(texts(d.banner_frame)))
        self.assertIn("first", d.text.get("1.0", "end"))

    def test_the_watch_timer_runs_and_can_be_switched_off(self):
        p = self.fresh()
        app = self.make([p], watch_files=False)
        with open(p, "a") as fh:
            fh.write("more\n")
        app._watch()
        self.assertFalse(app.active.banner_frame.winfo_ismapped())
        app.settings.watch_files = True
        app._watch()
        self.pump(50)
        self.assertTrue(app.active.banner_frame.winfo_ismapped())

    def test_reload_keeps_the_place_you_were_reading(self):
        p = self.fresh("".join(f"row {i}\n" for i in range(3000)))
        app = self.make([p], default_view="plain")
        d = app.active
        d.text.yview_moveto(0.5)
        self.pump(50)
        top = d.text.index("@0,0")
        d.reload()
        self.assertTrue(app.wait_idle(10))
        self.pump(200)
        self.assertEqual(d.text.index("@0,0").split(".")[0], top.split(".")[0])

    def test_reload_follows_the_end_of_a_growing_log(self):
        p = self.fresh("".join(f"row {i}\n" for i in range(3000)))
        app = self.make([p], default_view="plain")
        d = app.active
        d.text.yview_moveto(1.0)
        self.pump(50)
        with open(p, "a") as fh:
            fh.write("".join(f"new {i}\n" for i in range(50)))
        d.reload()
        self.assertTrue(app.wait_idle(10))
        self.pump(200)
        self.assertGreaterEqual(d.text.yview()[1], 0.99)


class BigFileTests(GuiCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.big = os.path.join(cls.tmp, "big.log")
        cls.big_lines = fixtures.make_big_log(cls.big, 50)

    def test_a_50_mb_log_opens_without_freezing_the_window(self):
        size = os.path.getsize(self.big)
        self.assertGreater(size, 50 * 1024 * 1024)
        before = snapshot(self.big)[1:]
        app = App(self.root, self._settings(), open_paths=[self.big], restore=False)
        worst, start = 0.0, time.time()
        fired = []

        def heartbeat():
            fired.append(time.time())
            self.root.after(50, heartbeat)
        self.root.after(50, heartbeat)
        while time.time() - start < 240:
            n, dt = self.one_event()
            worst = max(worst, dt)
            if app.active.state == READY and n == 0:
                break
            if n == 0:
                time.sleep(0.001)
        load_seconds = time.time() - start
        d = app.active
        self.assertEqual(d.state, READY, "did not finish loading")
        self.assertLess(worst, 0.35, f"one step of the main loop took {worst:.2f}s")
        # A fast load may not last long enough for 10 heartbeats; that is still a pass so long as
        # no single step froze the window. A slower load must keep answering throughout.
        if load_seconds >= 0.6:
            self.assertGreater(len(fired), 10, "the window stopped answering while loading")
        gaps = [b - a for a, b in zip(fired, fired[1:])]
        if gaps:
            self.assertLess(max(gaps), 0.5, f"longest freeze {max(gaps):.2f}s")
        self.assertEqual(d.total_lines(), self.big_lines)
        self.assertTrue(d.text.get("1.0", "1.30").startswith("2026-03-01"))
        self.assertLess(load_seconds, 200)
        print(f"\n  50 MB log: loaded in {load_seconds:.1f}s, longest single main-loop step {worst * 1000:.0f} ms, "
              f"longest gap {(max(gaps) if gaps else 0) * 1000:.0f} ms, {self.big_lines:,} lines", file=sys.stderr)
        self.assertEqual(snapshot(self.big)[1:], before)
        # it opened plain, with a clear notice about colouring
        self.assertFalse(d.syntax_on)
        self.assertIn("Big file", " ".join(texts(d.banner_frame)))
        # moving around a big file is quick
        t0 = time.perf_counter()
        d.goto_line(self.big_lines // 2)
        d.text.yview_moveto(0.9)
        self.root.update()
        self.assertLess(time.perf_counter() - t0, 1.0)

    def _settings(self):
        s = Settings()
        s.ui_scale, s.remember_window = 100, False
        return s

    def test_colouring_a_big_file_on_request_stays_responsive_and_can_be_stopped(self):
        app = App(self.root, self._settings(), open_paths=[self.big], restore=False)
        end = time.time() + 240
        while app.active.state != READY and time.time() < end:
            self.root.update()
            time.sleep(0.002)
        d = app.active
        app.set_view(True)                       # "colour it anyway"
        t_end = time.time() + 4
        worst = 0.0
        while time.time() < t_end:
            n, dt = self.one_event()
            worst = max(worst, dt)
            if n == 0:
                time.sleep(0.001)
        self.assertLess(worst, 0.35, f"colouring blocked the window for {worst:.2f}s")
        self.assertTrue(d.text.tag_ranges("syn_date"))             # colour is arriving
        self.assertIn("Colouring", d.progress)
        app.set_view(False)
        self.root.update()
        self.assertEqual(str(d.text.tag_cget("syn_date", "foreground")), "")
        self.assertFalse(d._afters.get("hl"))                       # the work stopped

    def test_a_file_over_the_size_cap_shows_the_start_with_a_notice(self):
        with mock.patch.object(reader, "MAX_LOAD_BYTES", 2 * 1024 * 1024):
            app = App(self.root, self._settings(), open_paths=[self.big], restore=False)
            self.assertTrue(app.wait_idle(60))
        d = app.active
        self.assertEqual(d.state, READY)
        self.assertIn("Only the first 2 MB", " ".join(texts(d.banner_frame)))
        self.assertLess(d.total_lines(), self.big_lines)

    def test_a_medium_file_is_fully_coloured_in_the_background(self):
        p = os.path.join(self.tmp, "medium.log")
        fixtures.make_big_log(p, 3)
        app = self.make([p], syntax_limit_mb=5)
        d = app.active
        self.assertTrue(d.syntax_on)
        self.assertTrue(app.wait_idle(120))
        self.assertTrue(d.text.tag_ranges("syn_err"))
        last_line = d.total_lines()
        self.assertTrue(d.text.tag_nextrange("syn_date", f"{last_line}.0", "end"))   # colour reached the end
        self.assertEqual(d.progress, "")

    def test_the_colour_limit_is_a_setting(self):
        p = os.path.join(self.tmp, "limit.log")
        fixtures.make_big_log(p, 2)
        app = self.make([p], syntax_limit_mb=1)
        self.assertFalse(app.active.syntax_on)
        self.assertIn("Big file", " ".join(texts(app.active.banner_frame)))
        self._close()
        self.setUp()
        app = self.make([p], syntax_limit_mb=5)
        self.assertTrue(app.active.syntax_on)

    def test_a_very_long_single_line_still_opens(self):
        p = os.path.join(self.tmp, "oneline.json")
        with open(p, "w") as fh:
            fh.write("[" + ",".join(["1"] * 300_000) + "]")
        app = self.make([p], default_view="plain")
        self.assertEqual(app.active.state, READY)
        self.assertEqual(app.active.total_lines(), 1)


class DropAndSettingsTests(GuiCase):
    def test_a_new_window_after_the_last_one_closed_still_shows_the_logo(self):
        """Tk images belong to one window. Closing it must not break the next one (the pyimage error)."""
        app = self.make(["garden.py"])
        self.assertIsNotNone(app._logo)
        app.on_close()
        self.root = tk.Tk()
        again = self.make(["notes.md"], root=self.root)
        self.assertIsNotNone(again._logo)
        self.assertEqual(again.active.title(), "notes.md")
        about = again.open_about()
        self.assertIsNotNone(about._logo)
        about.win.destroy()


    def test_dropped_files_open_in_tabs_including_names_with_spaces(self):
        spaced = os.path.join(self.tmp, "with space.txt")
        with open(spaced, "w") as fh:
            fh.write("hi\n")
        app = self.make()
        payload = "{" + spaced + "} " + self.path("garden.py") + " " + self.tmp
        app.on_drop(payload)
        self.assertTrue(app.wait_idle(10))
        self.assertEqual([d.title() for d in app.docs], ["with space.txt", "garden.py"])

    def test_drop_payloads_keep_windows_backslashes(self):
        """Tcl's list splitter eats backslashes; a Windows path must come through untouched."""
        from text_viewer.gui import split_drop
        self.assertEqual(
            split_drop(r"{C:\Users\Nefs\new folder\notes.txt} C:\Users\Nefs\a.py D:\x\nine.log"),
            [r"C:\Users\Nefs\new folder\notes.txt", r"C:\Users\Nefs\a.py", r"D:\x\nine.log"])
        self.assertEqual(split_drop("/tmp/a b/c.txt /tmp/d.txt"), ["/tmp/a", "b/c.txt", "/tmp/d.txt"])
        self.assertEqual(split_drop(""), [])

    def test_dropping_only_a_folder_says_so(self):
        app = self.make()
        app.on_drop(self.tmp)
        self.assertEqual(app.docs, [])
        self.assertIn("folder", app.status_msg)

    def test_drag_and_drop_is_wired_when_the_package_is_present(self):
        try:
            import tkinterdnd2  # noqa: F401
        except ImportError:
            self.skipTest("tkinterdnd2 not installed")
        self._close()
        self.root = make_root()
        self.addCleanup(self._close)
        app = self.make(root=self.root)
        self.assertTrue(app.dnd_ok)
        app.open_paths([self.path("garden.py")])
        self.assertTrue(app.wait_idle(10))
        self.assertIn("drag", app.display_summary())

    def test_works_without_the_drag_and_drop_package(self):
        app = self.make()                       # plain tk.Tk() root: no drop support, nothing breaks
        self.assertFalse(app.dnd_ok)
        self.assertIn("unavailable", app.display_summary())

    def test_settings_window_changes_apply_and_persist(self):
        app = self.make(["garden.py"])
        dlg = app.open_settings()
        dlg.v_theme.set(T.PRESETS["light"]["label"])
        dlg.v_size.set("13")
        dlg.v_view.set("Plain text")
        dlg.v_wrap.set(True)
        dlg.v_lines.set(False)
        dlg.v_limit.set("10 MB")
        dlg.v_session.set(False)
        dlg.v_updates.set(False)
        dlg.ok()
        self.pump(100)
        got = Settings.load()
        self.assertEqual((got.theme, got.font_size, got.default_view, got.word_wrap, got.line_numbers, got.syntax_limit_mb,
                          got.restore_session), ("light", 13, "plain", True, False, 10, False))
        self.assertFalse(T.is_dark(T.VOID))
        self.assertEqual(app.f_body.cget("size"), 13)
        self.assertEqual(len(app.docs), 1)                    # tabs survived the re-skin
        self.assertEqual(app.docs[0].title(), "garden.py")
        self.assertIn("garden.py", Settings.load().session_tabs[0])

    def test_settings_window_does_not_wipe_recent_files_or_tabs(self):
        app = self.make(["garden.py"])
        dlg = app.open_settings()
        app.open_paths([self.path("notes.md")])
        self.assertTrue(app.wait_idle(10))
        dlg.ok()
        got = Settings.load()
        self.assertEqual(len(got.session_tabs), 2)
        self.assertIn(self.path("notes.md"), got.recent_files)

    def test_settings_has_the_font_and_size_and_theme_controls(self):
        app = self.make()
        dlg = app.open_settings()
        shown = " ".join(texts(dlg.win))
        for word in ("Font", "Font size", "Colour theme", "Text font", "UI scale", "Files open in", "Colour files up to"):
            self.assertIn(word, shown)
        dlg.cancel()

    def test_reset_to_defaults_keeps_recent_files_and_tabs(self):
        app = self.make(["garden.py"], theme="light")
        dlg = app.open_settings()
        dlg.reset()
        self.assertEqual(dlg.work.theme, "emerald")
        self.assertEqual(dlg.work.session_tabs, app.settings.session_tabs)
        dlg.cancel()

    def test_about_has_version_licence_and_both_links(self):
        app = self.make()
        about = app.open_about()
        shown = " ".join(texts(about.win))
        self.assertIn(APP_VERSION, shown)
        self.assertIn("MIT", shown)
        self.assertIn("Napistu69/TekTribe-Text-Viewer", shown)
        self.assertIn("overseer.ae", shown)
        self.assertIn("only changes when you press Save", shown)
        about.copy()
        self.assertIn(f"TekTribe Text Viewer {APP_VERSION}", self.root.clipboard_get())

    def test_update_check_is_off_by_default_and_never_runs_unasked(self):
        with mock.patch.object(updates, "check_latest") as fake:
            app = self.make(["garden.py"])
            self.pump(1800)
            fake.assert_not_called()
            self.assertFalse(app.settings.check_updates_on_startup)

    def test_manual_update_check_reports_in_plain_words(self):
        res = updates.UpdateResult(updates.LATEST, "You're on the latest version (0.1.0).")
        with mock.patch.object(updates, "check_latest", return_value=res):
            app = self.make()
            app.check_updates_manual()
            self.pump(500)
        self.assertEqual(len(self.msgs), 1)
        self.assertIn("latest version", self.msgs[0][0][1])

    def test_background_update_check_updates_the_header_when_newer(self):
        res = updates.UpdateResult(updates.NEWER, "Version 9.9.9 is available (you have 0.1.0).", latest="v9.9.9")
        with mock.patch.object(updates, "check_latest", return_value=res):
            app = self.make(check_updates_on_startup=True)
            self.pump(2200)
        self.assertIn("9.9.9", app.update_lbl.cget("text"))



class RenderedViewTests(GuiCase):
    """The Rendered view: Markdown shown as a formatted page, in a read-only text area, using tags."""

    def md(self, **kw):
        kw.setdefault("markdown_view", "rendered")
        app = self.make(["readme.md"], **kw)
        return app, app.active

    def font(self, d, tag):
        return d.rtext.tag_cget(tag, "font")

    def size_of(self, d, tag):
        from tkinter import font as tkfont
        return int(tkfont.Font(root=self.root, name=self.font(d, tag), exists=True).cget("size"))

    def tags_at(self, d, needle):
        """Tag names on the first place `needle` appears in the formatted page."""
        idx = d.rtext.search(needle, "1.0")
        self.assertTrue(idx, f"{needle!r} is not in the formatted page")
        return d.rtext.tag_names(idx)

    # ---- which view a file opens in
    def test_markdown_opens_rendered_by_default_and_other_files_do_not(self):
        app = self.make(["readme.md", "garden.py"], markdown_view="rendered")
        md, py = app.docs
        self.assertTrue(md.rendered and md.is_rendered())
        self.assertEqual(md.view_name(), "rendered")
        self.assertFalse(py.rendered)
        self.assertEqual(py.rtext.get("1.0", "end-1c"), "")
        app.select(md)
        self.assertEqual(app.st_labels["view"].cget("text"), "Rendered view")

    def test_the_page_is_read_only_and_the_source_is_not_shown_beside_it(self):
        app, d = self.md()
        self.assertEqual(str(d.rtext.cget("state")), "disabled")
        self.assertTrue(d.rtext.winfo_ismapped())
        self.assertFalse(d.text.winfo_ismapped())
        before = d.rtext.get("1.0", "end-1c")
        d.rtext.focus_force()
        for seq in ("<Key-a>", "<BackSpace>", "<Return>", "<Control-v>", "<Delete>"):
            d.rtext.event_generate(seq)
        self.pump(50)
        self.assertEqual(d.rtext.get("1.0", "end-1c"), before)
        self.assertIn("Garden Planner", before)
        self.assertNotIn("# Garden Planner", before)          # the page shows the heading, not the Markdown symbol
        self.assertNotIn("**", before)

    def test_the_line_number_gutter_is_hidden_in_rendered_and_comes_back(self):
        app, d = self.md(line_numbers=True)
        self.assertEqual(d.gutter.winfo_manager(), "")
        self.assertFalse(d.gutter.winfo_ismapped())
        self.assertEqual(d.gutter.find_all(), ())
        self.assertTrue(d.gutter_ready())                      # nothing to draw is a finished state
        app.btn_plain._click(None)
        app.wait_idle(10)
        self.root.update()
        self.assertTrue(d.gutter.winfo_ismapped())
        nums = [d.gutter.itemcget(i, "text") for i in d.gutter.find_all()]
        self.assertEqual(nums[:3], ["1", "2", "3"])
        app.btn_rendered._click(None)
        app.wait_idle(10)
        self.assertEqual(d.gutter.winfo_manager(), "")

    def test_wrap_and_line_number_boxes_grey_out_while_rendered(self):
        app, d = self.md()
        self.assertIn("disabled", app.chk_wrap.state())
        self.assertIn("disabled", app.chk_lines.state())
        app.btn_syntax._click(None)
        self.assertNotIn("disabled", app.chk_wrap.state())
        self.assertNotIn("disabled", app.chk_lines.state())

    def test_status_bar_shows_no_line_and_column_in_rendered(self):
        app, d = self.md()
        self.assertEqual(app.st_labels["pos"].cget("text"), "")
        app.btn_syntax._click(None)
        self.assertIn("Ln 1", app.st_labels["pos"].cget("text"))

    def test_go_to_line_explains_itself_instead_of_opening(self):
        app, d = self.md()
        self.assertIsNone(app.goto_dialog())
        self.assertIn("Plain and Syntax", app.status_msg)

    # ---- tags on the formatted page
    def test_headings_are_tagged_and_get_distinct_decreasing_sizes(self):
        app = self.make(["readme.md"], markdown_view="rendered")
        d = app.active
        d.rtext.configure(state="normal")
        d.rtext.insert("end", "x")
        d.rtext.configure(state="disabled")
        self.assertIn("rb_h1_0_0", self.tags_at(d, "Garden Planner"))
        self.assertIn("rb_h2_0_0", self.tags_at(d, "Quick start"))
        self.assertIn("rb_h2_0_0", self.tags_at(d, "The beds"))
        body = self.size_of(d, "rb_p_0_0")
        h1, h2 = self.size_of(d, "rb_h1_0_0"), self.size_of(d, "rb_h2_0_0")
        self.assertGreater(h1, h2)
        self.assertGreater(h2, body)
        sizes = [self.size_of(d, f"rb_h{n}_0_0") for n in (1, 2)]
        self.assertEqual(len(set(sizes)), 2)
        for n in range(1, 7):                                                # all six exist and never shrink below small
            self.assertTrue(app.r_fonts[f"h{n}"].cget("weight") == "bold")
        self.assertEqual([app.r_fonts[f"h{n}"].cget("size") for n in range(1, 6)],
                         sorted((app.r_fonts[f"h{n}"].cget("size") for n in range(1, 6)), reverse=True))

    def test_bold_italic_and_inline_code_are_tagged(self):
        app, d = self.md()
        self.assertEqual(tagged(d.rtext, "r_i"), ["kitchen garden"])
        self.assertEqual(tagged(d.rtext, "r_b"), ["what"])
        self.assertIn("when", tagged(d.rtext, "r_c"))
        self.assertEqual(str(d.rtext.tag_cget("r_b", "font")), str(app.r_fonts["b"]))
        self.assertEqual(app.r_fonts["b"].cget("weight"), "bold")
        self.assertEqual(app.r_fonts["i"].cget("slant"), "italic")
        self.assertEqual(str(d.rtext.tag_cget("r_c", "background")), T.VOID_RAISED)

    def test_lists_are_tagged_with_depth_markers_and_hanging_indent(self):
        app, d = self.md()
        page = d.rtext.get("1.0", "end-1c")
        self.assertIn("1.\tAdd your beds", page)
        self.assertIn("2.\tPick the plants", page)
        self.assertIn("◦\therbs near the door", page)
        self.assertIn("3.\tRun the planner", page)
        self.assertIn("rb_li_0_0", self.tags_at(d, "Add your beds"))
        self.assertIn("rb_li_0_1", self.tags_at(d, "herbs near"))
        top, nested = (int(str(d.rtext.tag_cget(t, "lmargin2"))) for t in ("rb_li_0_0", "rb_li_0_1"))
        self.assertGreater(nested, top)                                       # nested items sit further in
        first, hang = (int(str(d.rtext.tag_cget("rb_li_0_0", k))) for k in ("lmargin1", "lmargin2"))
        self.assertGreater(hang, first)                                       # wrapped lines hang under the text
        self.assertIn("☑\tSort the seeds", page)
        self.assertIn("☐\tLabel the pots", page)

    def test_fenced_code_is_monospace_on_a_shaded_box_and_coloured(self):
        app, d = self.md()
        tags = self.tags_at(d, 'beds = load')
        self.assertIn("rb_code_0_0", tags)
        self.assertEqual(str(d.rtext.tag_cget("rb_code_0_0", "background")), T.VOID_RAISED)
        self.assertEqual(str(d.rtext.tag_cget("rb_code_0_0", "wrap")), "none")
        self.assertEqual(str(d.rtext.tag_cget("rb_code_0_0", "font")), str(app.r_fonts["code"]))
        self.assertEqual(app.r_fonts["code"].cget("family"), app.f_text.cget("family"))       # the text font from Settings
        self.assertIn('"beds.json"', tagged(d.rtext, "syn_str"))
        self.assertTrue(tagged(d.rtext, "syn_str"))
        col = str(d.rtext.tag_cget("syn_str", "foreground"))
        self.assertGreaterEqual(T.contrast(col, T.VOID_RAISED), 4.5)

    def test_block_quote_rule_table_and_html_are_tagged(self):
        app, d = self.md()
        self.assertIn("rb_p_1_0", self.tags_at(d, "Water in the morning"))
        self.assertTrue(str(d.rtext.tag_cget("rb_p_1_0", "lmargincolor")))
        self.assertTrue(d.rtext.tag_ranges("rb_hr_0_0"))
        table = self.tags_at(d, "Tomatoes")
        self.assertIn("rb_table_0_0", table)
        page = d.rtext.get("1.0", "end-1c")
        for piece in ("┌", "│ Bed ", "├", "└", "partial", "│ Tomatoes │"):
            self.assertIn(piece, page)
        self.assertIn("r_thead", self.tags_at(d, "Bed "))
        self.assertIn('<div align="center">Raw HTML is shown as plain text, never run.</div>', page)
        self.assertIn("r_html", self.tags_at(d, "<div"))

    def test_links_are_tagged_underlined_and_the_cursor_says_so(self):
        app, d = self.md()
        self.assertEqual(tagged(d.rtext, "r_link"), ["project page"])
        self.assertTrue(int(str(d.rtext.tag_cget("r_link", "underline"))))
        self.assertGreaterEqual(T.contrast(str(d.rtext.tag_cget("r_link", "foreground")), T.VOID_PANEL), 4.5)
        self.assertEqual(sum(len(v) for v in d._r_links.values()), 1)

    def test_images_show_their_alt_text_as_a_placeholder_and_nothing_else(self):
        app, d = self.md()
        self.assertIn("[image: sketch of the garden]", d.rtext.get("1.0", "end-1c"))
        self.assertFalse(d.rtext.image_names())
        self.assertFalse(d.rtext.window_names())
        self.assertIn("r_img", self.tags_at(d, "[image:"))

    # ---- links
    def link_event(self, d, text):
        idx = d.rtext.search(text, "1.0")
        self.assertTrue(idx)
        d.rtext.see(idx)
        self.root.update()
        x, y, w, h = d.rtext.bbox(idx)
        return mock.Mock(x=x + 3, y=y + h // 2)

    def test_a_click_on_an_http_link_opens_the_browser_once(self):
        app, d = self.md()
        with mock.patch("webbrowser.open") as opener:
            d._link_click(self.link_event(d, "project page"))
        opener.assert_called_once_with("https://example.invalid/garden")

    def test_nothing_opens_without_a_click(self):
        with mock.patch("webbrowser.open") as opener, mock.patch("webbrowser.open_new_tab") as tab, \
                mock.patch("webbrowser.open_new") as new:
            app, d = self.md()
            ev = self.link_event(d, "project page")
            d._link_enter(ev)                                   # hovering shows the address, nothing more
            app.btn_syntax._click(None)
            app.btn_rendered._click(None)
            app.wait_idle(10)
            self.pump(300)
        opener.assert_not_called()
        tab.assert_not_called()
        new.assert_not_called()
        self.assertEqual(app.status_msg, "https://example.invalid/garden")

    def test_clicking_plain_words_or_a_selection_does_not_open(self):
        app, d = self.md()
        with mock.patch("webbrowser.open") as opener:
            d._link_click(self.link_event(d, "Quick start"))
            d.rtext.tag_add("sel", "1.0", "3.0")
            d._link_click(self.link_event(d, "project page"))
        opener.assert_not_called()

    def test_links_that_are_not_http_or_https_never_open(self):
        path = os.path.join(self.tmp, "links.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("[js](javascript:alert(1)) [file](file:///C:/Windows/notepad.exe) [mail](mailto:a@b.c) "
                     "[rel](docs/other.md) [ok](https://good.example/x)\n")
        app = self.make([path], markdown_view="rendered")
        d = app.active
        self.assertEqual(tagged(d.rtext, "r_link"), ["ok"])
        self.assertEqual(sorted(tagged(d.rtext, "r_deadlink")), ["file", "js", "mail", "rel"])
        with mock.patch("webbrowser.open") as opener:
            for word in ("js", "file", "mail", "rel"):
                d._link_click(self.link_event(d, word))
            app.open_link("javascript:alert(1)")
            app.open_link("file:///C:/Windows/notepad.exe")
            app.open_link("ftp://x.example")
            self.assertEqual(opener.call_count, 0)
            d._link_click(self.link_event(d, "ok"))
            opener.assert_called_once_with("https://good.example/x")

    # ---- the network
    def test_rendering_never_uses_the_network(self):
        def boom(*a, **k):
            raise AssertionError("network used by the Rendered view")
        with mock.patch("socket.socket.connect", boom), mock.patch("socket.create_connection", boom), \
                mock.patch("socket.getaddrinfo", boom), mock.patch("webbrowser.open", boom), \
                mock.patch("urllib.request.urlopen", boom):
            app, d = self.md()
            app.btn_syntax._click(None)
            app.btn_rendered._click(None)
            app.wait_idle(10)
            self.pump(200)
            d.reload()
            app.wait_idle(10)
        self.assertTrue(d.render_idle())
        self.assertIn("Garden Planner", d.rtext.get("1.0", "end-1c"))

    # ---- the three views on one tab
    def test_three_buttons_switch_the_same_tab_and_keep_the_text(self):
        app, d = self.md()
        source = d.text.get("1.0", "end-1c")
        self.assertEqual(source, fixtures.RICH_MD.rstrip("\n"))
        for button, view in ((app.btn_plain, "plain"), (app.btn_syntax, "syntax"), (app.btn_rendered, "rendered"),
                             (app.btn_plain, "plain")):
            button._click(None)
            app.wait_idle(10)
            self.assertEqual(d.view_name(), view)
            self.assertEqual(app.btn_plain.kind, "primary" if view == "plain" else "ghost")
            self.assertEqual(app.btn_syntax.kind, "primary" if view == "syntax" else "ghost")
            self.assertEqual(app.btn_rendered.kind, "primary" if view == "rendered" else "ghost")
            self.assertEqual(d.text.get("1.0", "end-1c"), source)
        self.assertEqual(app.st_labels["view"].cget("text"), "Plain view")

    def test_the_view_is_per_tab(self):
        app = self.make(["readme.md", "notes.md", "garden.py"], markdown_view="rendered")
        a, b, c = app.docs
        self.assertEqual([x.view_name() for x in (a, b, c)], ["rendered", "rendered", "syntax"])
        app.select(a)
        app.btn_plain._click(None)
        app.select(b)
        self.assertEqual(b.view_name(), "rendered")
        app.select(a)
        self.assertEqual(a.view_name(), "plain")

    def test_ctrl_shift_r_toggles_rendered_and_returns_to_where_the_tab_was(self):
        app = self.make(["notes.md"], markdown_view="plain")
        d = app.active
        self.key(app, "<Control-Shift-R>")
        app.wait_idle(10)
        self.assertEqual(d.view_name(), "rendered")
        self.key(app, "<Control-Shift-R>")
        self.assertEqual(d.view_name(), "plain")
        app.btn_syntax._click(None)
        self.key(app, "<Control-Shift-R>")
        app.wait_idle(10)
        self.key(app, "<Control-Shift-R>")
        self.assertEqual(d.view_name(), "syntax")

    def test_ctrl_shift_h_from_rendered_goes_to_syntax(self):
        app, d = self.md()
        self.key(app, "<Control-Shift-H>")
        self.assertEqual(d.view_name(), "syntax")

    def test_scroll_position_roughly_follows_between_views(self):
        path = os.path.join(self.tmp, "long.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(f"## Part {i}\n\nSome words for part {i}.\n\n" for i in range(1, 301)))
        app = self.make([path], markdown_view="rendered")
        d = app.active
        d.rtext.yview_moveto(0.5)
        self.root.update()
        app.btn_plain._click(None)
        app.wait_idle(10)
        self.assertAlmostEqual(d.text.yview()[0], 0.5, delta=0.1)
        app.btn_rendered._click(None)
        app.wait_idle(10)
        self.assertAlmostEqual(d.rtext.yview()[0], 0.5, delta=0.1)

    # ---- which files can be rendered
    def test_rendered_is_greyed_out_for_files_that_are_not_markdown_and_says_why(self):
        app = self.make(["garden.py", "readme.md"], markdown_view="rendered")
        py = app.docs[0]
        app.select(py)
        self.assertFalse(py.can_render())
        self.assertEqual(str(app.btn_rendered.cget("fg")), T.DISABLED_FG)
        app.btn_rendered._click(None)
        self.assertEqual(py.view_name(), "syntax")                           # nothing changed
        self.assertIn("Markdown files", app.status_msg)
        app.select(app.docs[1])
        self.assertNotEqual(str(app.btn_rendered.cget("fg")), T.DISABLED_FG)

    def test_all_three_markdown_extensions_can_be_rendered_and_other_names_cannot(self):
        names = {}
        for ext in (".md", ".markdown", ".mdown", ".txt", ".mdx", ""):
            path = os.path.join(self.tmp, f"doc{ext}")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("# Title\n\nbody\n")
            names[ext] = path
        app = self.make(list(names.values()), markdown_view="rendered")
        got = {os.path.splitext(d.path)[1]: (d.can_render(), d.view_name()) for d in app.docs}
        self.assertEqual(got[".md"], (True, "rendered"))
        self.assertEqual(got[".markdown"], (True, "rendered"))
        self.assertEqual(got[".mdown"], (True, "rendered"))
        for ext in (".txt", ".mdx", ""):
            self.assertFalse(got[ext][0], ext)
            self.assertNotEqual(got[ext][1], "rendered")

    def test_any_file_can_be_rendered_once_you_set_its_language_to_markdown(self):
        path = os.path.join(self.tmp, "ideas.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("# Ideas\n\n- one\n- two\n")
        app = self.make([path])
        d = app.active
        app.btn_rendered._click(None)
        self.assertFalse(d.rendered)
        app.lang_var.set("Markdown")
        app._on_lang_picked()
        app.btn_rendered._click(None)
        app.wait_idle(10)
        self.assertTrue(d.is_rendered())
        self.assertIn("•\tone", d.rtext.get("1.0", "end-1c"))
        app.lang_var.set("Python")                                            # no longer Markdown: back to colours
        app._on_lang_picked()
        self.assertEqual(d.view_name(), "syntax")

    def test_binary_and_error_tabs_do_not_get_a_rendered_page(self):
        app = self.make(["image.png"])
        d = app.active
        app.set_view("rendered")
        self.assertFalse(d.rendered)

    # ---- settings
    def test_default_view_for_markdown_can_be_plain_syntax_or_same(self):
        cases = {"plain": "plain", "syntax": "syntax", "rendered": "rendered"}
        for choice, expect in cases.items():
            app = self.make(["notes.md"], markdown_view=choice, root=self.root)
            self.assertEqual(app.active.view_name(), expect, choice)
            app.on_close()
            self.root = tk.Tk()
        app = self.make(["notes.md", "garden.py"], markdown_view="same", default_view="plain")
        self.assertEqual([d.view_name() for d in app.docs], ["plain", "plain"])

    def test_settings_window_has_the_markdown_choice_and_saves_it(self):
        app = self.make(["notes.md"])
        dlg = app.open_settings()
        self.assertIn("Markdown files open in", " ".join(texts(dlg.win)))
        self.assertEqual(dlg.v_mdview.get(), "Same as other files")           # the test harness uses "same"
        dlg.v_mdview.set("Plain text")
        dlg.ok()
        self.assertEqual(Settings.load().markdown_view, "plain")
        dlg = app.open_settings()
        dlg.v_mdview.set("Rendered")
        dlg.ok()
        self.assertEqual(Settings.load().markdown_view, "rendered")

    def test_the_real_default_is_rendered(self):
        self.assertEqual(Settings().markdown_view, "rendered")

    # ---- themes, zoom, scaling, fonts
    def test_every_theme_applies_to_the_formatted_page_and_stays_readable(self):
        app, d = self.md()
        words = d.rtext.get("1.0", "end-1c")
        for key in T.PRESETS:
            new = app.settings.copy()
            new.theme = key
            app.apply_settings(new)
            self.assertEqual(d.rtext.get("1.0", "end-1c"), words)             # restyled, not rebuilt
            bg, shade = str(d.rtext.cget("bg")), T.VOID_RAISED
            self.assertEqual(bg, T.VOID_PANEL, key)
            self.assertGreaterEqual(T.contrast(str(d.rtext.cget("fg")), bg), 4.5, key)
            for n in range(1, 7):
                tag = d._block_tag((f"h{n}", 0, 0))                           # headings 3-6 exist once a file uses them
                self.assertGreaterEqual(T.contrast(str(d.rtext.tag_cget(tag, "foreground")), bg), 4.5, f"{key} h{n}")
            self.assertGreaterEqual(T.contrast(str(d.rtext.tag_cget("r_link", "foreground")), bg), 4.5, key)
            self.assertGreaterEqual(T.contrast(str(d.rtext.tag_cget("r_c", "foreground")), shade), 4.5, key)
            self.assertGreaterEqual(T.contrast(str(d.rtext.tag_cget("r_thead", "foreground")), bg), 4.5, key)
            self.assertEqual(str(d.rtext.tag_cget("rb_code_0_0", "background")), shade, key)
            for tag in highlight.TAG_NAMES:
                self.assertGreaterEqual(T.contrast(str(d.rtext.tag_cget("syn_" + tag, "foreground")), shade), 4.5,
                                        f"{key}:{tag}")
            self.assertTrue(d.rtext.winfo_ismapped())

    def test_custom_colours_reach_the_formatted_page(self):
        app, d = self.md()
        new = app.settings.copy()
        new.custom_bg, new.custom_text = "#101820", "#EEEEEE"
        app.apply_settings(new)
        self.assertEqual(str(d.rtext.cget("bg")), T.VOID_PANEL)
        self.assertEqual(str(d.rtext.cget("fg")), T.TEXT)
        self.assertNotEqual(T.VOID_PANEL, T.PRESETS["emerald"]["VOID_PANEL"])           # the custom colour really applied

    def test_zoom_and_font_settings_apply_to_the_formatted_page(self):
        app, d = self.md()
        body0, h1_0, code0 = (app.r_fonts[k].cget("size") for k in ("body", "h1", "code"))
        margin0 = int(str(d.rtext.tag_cget("rb_li_0_0", "lmargin2")))
        app.zoom(4)
        body1, h1_1, code1 = (app.r_fonts[k].cget("size") for k in ("body", "h1", "code"))
        self.assertEqual((body1, code1), (body0 + 4, code0 + 4))
        self.assertGreater(h1_1, h1_0)
        self.assertGreater(app.r_fonts["h1"].cget("size"), app.r_fonts["h2"].cget("size"))
        self.assertGreater(int(str(d.rtext.tag_cget("rb_li_0_0", "lmargin2"))), margin0)    # indents grow with the text
        app.zoom_reset()
        self.assertEqual(app.r_fonts["body"].cget("size"), body0)
        new = app.settings.copy()
        new.font_size = 14
        new.text_font = "DejaVu Sans Mono"
        app.apply_settings(new)
        self.assertEqual(app.r_fonts["body"].cget("size"), 15)
        if "DejaVu Sans Mono" in set(__import__("tkinter.font", fromlist=["x"]).families(self.root)):
            self.assertEqual(app.r_fonts["code"].cget("family"), "DejaVu Sans Mono")

    def test_ctrl_wheel_zoom_works_on_the_formatted_page(self):
        app, d = self.md()
        before = app.settings.text_zoom
        d.rtext.event_generate("<Control-Button-4>")
        self.assertEqual(app.settings.text_zoom, before + 1)

    def test_no_sideways_scrollbar_when_the_page_fits_even_straight_after_a_tab_switch(self):
        app = self.make(["readme.md", "notes.md", "garden.py"], markdown_view="rendered")
        self.root.geometry("1180x900")
        app.select(app.docs[1])
        app.select(app.docs[0])
        self.assertTrue(app.wait_idle(10))
        self.root.update()                                      # the screenshot path: no extra waiting
        d = app.docs[0]
        self.assertEqual(d.hsb.winfo_manager(), "")
        self.assertGreaterEqual(d.rtext.xview()[1], 0.999)

    def test_the_page_scales_with_the_ui_scale_and_stays_inside_the_window(self):
        sizes = {}
        for pct in (100, 200):
            app = self.make(["readme.md"], markdown_view="rendered", ui_scale=pct)
            d = app.active
            for _ in range(5):
                self.root.update()
            sizes[pct] = app.r_fonts["body"].metrics("linespace")
            bbox = d.rtext.bbox(d.rtext.search("Garden Planner", "1.0"))
            self.assertTrue(bbox)
            self.assertLess(bbox[0] + bbox[2], d.rtext.winfo_width())
            app.on_close()
            self.root = tk.Tk()
        self.assertGreaterEqual(sizes[200], int(sizes[100] * 1.6))

    # ---- find
    def test_find_works_in_rendered_and_marks_words_on_the_formatted_page(self):
        app, d = self.md()
        app.open_find()
        app.find_var.set("beds")
        app._run_find()
        self.assertEqual(app.find_lbl.cget("text"), "1 of 6")
        marked = tagged(d.rtext, "find_all")
        self.assertEqual(len(marked), 6)
        self.assertTrue(all(m.lower() == "beds" for m in marked))
        self.assertEqual(tagged(d.rtext, "find_cur"), ["beds"])
        self.assertEqual(tagged(d.text, "find_all"), [])                      # the hidden source is not touched
        app.find_step(True)
        self.assertEqual(app.find_lbl.cget("text"), "2 of 6")
        app.find_step(False)
        app.find_step(False)
        self.assertEqual(app.find_lbl.cget("text"), "6 of 6  (wrapped around)")

    def test_find_scrolls_the_page_to_the_match_and_respects_case(self):
        path = os.path.join(self.tmp, "findme.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(f"Paragraph {i} text.\n\n" for i in range(200)) + "A needle here and a Needle there.\n")
        app = self.make([path], markdown_view="rendered")
        d = app.active
        app.open_find()
        app.find_var.set("needle")
        app._run_find()
        self.assertEqual(app.find_lbl.cget("text"), "1 of 2")
        self.root.update()
        self.assertIsNotNone(d.rtext.bbox(d.rtext.tag_ranges("find_cur")[0]))     # the match is on screen
        app.case_var.set(True)
        app._run_find()
        self.assertEqual(app.find_lbl.cget("text"), "1 of 1")

    def test_find_follows_you_between_rendered_and_the_source(self):
        app, d = self.md()
        app.open_find()
        app.find_var.set("garden")
        app._run_find()
        in_page = len(tagged(d.rtext, "find_all"))
        self.assertGreater(in_page, 2)
        app.btn_syntax._click(None)
        self.pump(300)
        self.assertEqual(tagged(d.rtext, "find_all"), [])
        in_source = len(tagged(d.text, "find_all"))
        self.assertGreater(in_source, 2)
        self.assertNotEqual(in_page, in_source)                               # different text, so a different count
        app.btn_rendered._click(None)
        app.wait_idle(10)
        self.pump(300)
        self.assertEqual(len(tagged(d.rtext, "find_all")), in_page)

    def test_find_not_found_message_in_rendered(self):
        app, d = self.md()
        app.open_find()
        app.find_var.set("zzzzqq")
        app._run_find()
        self.assertEqual(app.find_lbl.cget("text"), "Not found")

    # ---- copy, reload, files untouched, big files
    def test_copy_takes_the_selected_words_from_the_page(self):
        app, d = self.md()
        d.rtext.tag_add("sel", d.rtext.search("Garden", "1.0"), d.rtext.search("Garden", "1.0") + "+14c")
        app.copy_action()
        self.assertEqual(self.root.clipboard_get(), "Garden Planner")

    def test_copy_with_nothing_selected_takes_the_markdown_source(self):
        app, d = self.md()
        app.copy_action()
        self.assertEqual(self.root.clipboard_get(), fixtures.RICH_MD.rstrip("\n"))

    def test_select_all_on_the_page(self):
        app, d = self.md()
        d.rtext.focus_force()
        d._select_all()
        self.assertIn("Garden Planner", d.selection())
        self.assertNotIn("# ", d.selection())

    def test_reload_rebuilds_the_page_from_the_changed_file(self):
        path = os.path.join(self.tmp, "live.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("# First title\n\nhello\n")
        app = self.make([path], markdown_view="rendered")
        d = app.active
        self.assertIn("First title", d.rtext.get("1.0", "end-1c"))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("# Second title\n\n**changed**\n")
        d.reload()
        self.assertTrue(app.wait_idle(10))
        page = d.rtext.get("1.0", "end-1c")
        self.assertIn("Second title", page)
        self.assertNotIn("First title", page)
        self.assertEqual(tagged(d.rtext, "r_b"), ["changed"])
        self.assertTrue(d.is_rendered())

    def test_rendering_and_switching_never_changes_the_file(self):
        path = os.path.join(self.tmp, "keep.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(fixtures.RICH_MD)
        before = snapshot(path)
        app = self.make([path], markdown_view="rendered")
        d = app.active
        for button in (app.btn_plain, app.btn_syntax, app.btn_rendered):
            button._click(None)
            app.wait_idle(10)
        app.open_find()
        app.find_var.set("beds")
        app._run_find()
        d.rtext.focus_force()
        for seq in ("<Key-x>", "<BackSpace>", "<Control-s>", "<Control-Shift-S>", "<Control-z>"):
            d.rtext.event_generate(seq)
        app.copy_action()
        self.pump(200)
        app.on_close()
        self.assertEqual(snapshot(path), before)
        self.root = tk.Tk()

    def test_a_big_markdown_file_opens_plain_and_renders_when_asked(self):
        path = os.path.join(self.tmp, "big.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(f"## Section {i}\n\nA line with **bold** and `code` and a [link](https://e.example/{i}).\n\n"
                             for i in range(12000)))
        self.assertGreater(os.path.getsize(path), 1024 * 1024)
        app = self.make([path], markdown_view="rendered", syntax_limit_mb=1)
        d = app.active
        self.assertEqual(d.view_name(), "plain")
        self.assertTrue(d.big_plain)
        self.assertIn("Big file", d._banner[0])
        self.assertIn("Render it anyway", [b[0] for b in d._banner[1]])
        self.assertEqual(d.rtext.get("1.0", "end-1c"), "")
        app.btn_rendered._click(None)
        self.assertTrue(app.wait_idle(120))
        self.assertTrue(d.is_rendered())
        self.assertIn("Section 11999", d.rtext.get("1.0", "end-1c"))
        self.assertEqual(len(tagged(d.rtext, "r_b")), 12000)

    def test_a_big_file_does_not_freeze_the_window_while_the_page_is_built(self):
        path = os.path.join(self.tmp, "big2.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(f"### Part {i}\n\n- item **{i}** with `code`\n- another\n\n" for i in range(12000)))
        app = self.make([], markdown_view="rendered", syntax_limit_mb=50)
        app.open_paths([path])
        worst, end = 0.0, time.time() + 120
        while time.time() < end:
            n, took = self.one_event()
            worst = max(worst, took)
            d = app.active
            if d is not None and d.state == READY and d.render_idle() and d.rtext.get("1.0", "1.5"):
                break
            time.sleep(0.002)
        self.assertTrue(app.active.is_rendered())
        self.assertLess(worst, 0.5, f"one step of the main loop took {worst:.2f}s")
        self.assertIn("Part 11999", app.active.rtext.get("1.0", "end-1c"))

    def test_the_last_insert_the_ready_work_and_the_session_write_run_in_separate_steps(self):
        """On Windows the full suite failed because one main-loop step did the last text insert,
        the 'file is ready' work, and a 0.2s+ write of the session file. Those must not share a step."""
        from text_viewer.docview import DocView
        path = os.path.join(self.tmp, "big-isolate.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(f"### Part {i}\n\n- item **{i}** with `code`\n- another\n\n" for i in range(12000)))

        log = []
        def wrap(cls, name):
            orig = getattr(cls, name)
            def inner(self, *a, **k):
                log.append(("enter", name, time.perf_counter()))
                try:
                    return orig(self, *a, **k)
                finally:
                    log.append(("leave", name, time.perf_counter()))
            inner.__name__ = name
            setattr(cls, name, inner)
            return orig
        orig_insert = wrap(DocView, "_insert_slice")
        orig_finish = wrap(DocView, "_finish_load")
        orig_save = Settings.save
        save_events = []
        def wrapped_save(self):
            save_events.append((time.perf_counter(), list(log[-3:])))
            return orig_save(self)
        Settings.save = wrapped_save
        try:
            app = self.make([], markdown_view="rendered", syntax_limit_mb=50)
            save_events.clear()
            log[:] = []
            app.open_paths([path])
            # open_paths itself must not have written the file synchronously
            self.assertFalse(save_events, "opening a file wrote the session file in the same turn")
            worst, end = 0.0, time.time() + 120
            saw_write = False
            while time.time() < end:
                n, took = self.one_event()
                worst = max(worst, took)
                if save_events:
                    saw_write = True
                d = app.active
                if d is not None and d.state == READY and d.render_idle() and d.rtext.get("1.0", "1.5") and saw_write:
                    break
                time.sleep(0.002)
            self.assertTrue(app.active.is_rendered())
            self.assertLess(worst, 0.5, f"one step of the main loop took {worst:.2f}s")
            depth = 0
            nested = False
            insert_times, finish_times, enter_at = [], [], {}
            for kind, name, t in log:
                if kind == "enter":
                    if name == "_finish_load" and depth:
                        nested = True
                    enter_at[name] = t
                    if name == "_insert_slice":
                        depth += 1
                else:
                    started = enter_at.pop(name, t)
                    if name == "_insert_slice":
                        insert_times.append(t - started)
                        depth -= 1
                    elif name == "_finish_load":
                        finish_times.append(t - started)
            self.assertFalse(nested, "the last insert still called _finish_load in the same turn")
            self.assertTrue(finish_times, "the file never finished loading")
            self.assertLess(max(insert_times), 0.5, f"an insert slice took {max(insert_times):.2f}s")
            self.assertLess(max(finish_times), 0.5, f"_finish_load took {max(finish_times):.2f}s")
            self.assertTrue(save_events, "the session file was never written")
            # The write must not have happened while _insert_slice or _finish_load was on the stack.
            during = 0
            for t, tail in save_events:
                opens = 0
                for kind, name, lt in log:
                    if lt > t:
                        break
                    if name in ("_insert_slice", "_finish_load"):
                        opens += 1 if kind == "enter" else -1
                if opens > 0:
                    during += 1
            self.assertEqual(during, 0, "the session file was written during insert or finish_load")
        finally:
            DocView._insert_slice = orig_insert
            DocView._finish_load = orig_finish
            Settings.save = orig_save

    def test_leaving_rendered_while_it_is_still_building_is_safe(self):
        path = os.path.join(self.tmp, "big3.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(f"- item {i}\n" for i in range(60000)))
        app = self.make([path], markdown_view="plain", syntax_limit_mb=50)
        d = app.active
        app.btn_rendered._click(None)
        self.pump(60)
        app.btn_plain._click(None)
        self.assertTrue(app.wait_idle(30))
        self.assertEqual(d.view_name(), "plain")
        self.assertTrue(d.render_idle())
        app.btn_rendered._click(None)
        self.assertTrue(app.wait_idle(60))
        self.assertTrue(d.is_rendered())
        self.assertIn("item 59999", d.rtext.get("1.0", "end-1c"))

    def test_closing_a_tab_while_it_is_rendering_leaves_no_stray_timers(self):
        path = os.path.join(self.tmp, "big4.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(f"- item {i}\n" for i in range(60000)))
        app = self.make([path], markdown_view="plain", syntax_limit_mb=50)
        d = app.active
        app.btn_rendered._click(None)
        self.pump(40)
        app.close(d)
        self.pump(300)
        self.assertEqual(app.docs, [])

    def test_a_file_over_the_page_size_cap_stays_in_the_source_views_with_a_notice(self):
        from text_viewer import render
        path = os.path.join(self.tmp, "capped.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("# Title\n\n" + "word " * 400)
        with mock.patch.object(render, "MAX_CHARS", 1000):
            app = self.make([path], markdown_view="rendered")
            d = app.active
            self.assertEqual(d.view_name(), "plain")
            self.assertIn("too big to show as a page", d._banner[0])
            app.btn_rendered._click(None)
            self.assertFalse(d.rendered)
            self.assertEqual(d.rtext.get("1.0", "end-1c"), "")

    def test_an_empty_markdown_file_renders_as_an_empty_page(self):
        path = os.path.join(self.tmp, "empty.md")
        open(path, "w").close()
        app = self.make([path], markdown_view="rendered")
        d = app.active
        self.assertTrue(d.is_rendered())
        self.assertEqual(d.rtext.get("1.0", "end-1c"), "")

    def test_emoji_and_odd_characters_render_without_breaking_find(self):
        path = os.path.join(self.tmp, "emoji.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("# Fun 😀\n\n**😀 bold** and `😀` and 名前 | tab\n\n| 名前 | 😀 |\n|---|---|\n| a | b |\n")
        app = self.make([path], markdown_view="rendered")
        d = app.active
        app.open_find()
        app.find_var.set("😀")
        app._run_find()
        self.assertEqual(len(tagged(d.rtext, "find_all")), 4)
        self.assertEqual(tagged(d.rtext, "r_b"), ["😀 bold"])


class GutterTests(GuiCase):
    """The line-number gutter must actually contain numbers, not just be ticked in Settings."""

    def numbers(self, doc):
        return [doc.gutter.itemcget(i, "text") for i in doc.gutter.find_all() if doc.gutter.type(i) == "text"]

    def visible_numbers(self, doc):
        """Line numbers that should appear, from the same walk the gutter itself uses."""
        nums, height, idx = [], doc.text.winfo_height(), doc.text.index("@0,0")
        for _ in range(400):
            info = doc.text.dlineinfo(idx)
            if info is None:
                break
            y, h = info[1], info[3]
            if y >= height:
                break
            if idx.endswith(".0"):
                nums.append(idx.split(".")[0])
            nxt = doc.text.index(f"{idx} +1display lines")
            if nxt == idx:
                break
            idx = doc.text.index(f"{nxt} display linestart")
        return nums

    def assert_gutter(self, doc):
        self.assertTrue(doc.gutter.winfo_ismapped())
        self.assertTrue(doc.gutter_ready())
        got, exp = self.numbers(doc), self.visible_numbers(doc)
        self.assertTrue(got, "line numbers are on, but the gutter is empty")
        self.assertEqual(got, exp)

    def test_gutter_has_numbers_after_open_tab_switch_scroll_zoom_and_wrap(self):
        # Many lines so scrolling actually moves the view. Timing matches the screenshot path:
        # wait_idle + one update, no extra 100 ms pump.
        path = os.path.join(self.tmp, "lines.txt")
        with open(path, "w") as fh:
            fh.write("".join(f"line {i}\n" for i in range(1, 201)))
        app = self.make([path, "garden.py", "notes.md"])
        self.root.update()
        self.assert_gutter(app.active)                 # last opened tab

        app.select(app.docs[0])                        # tab switch (this is how the empty-gutter shots were taken)
        app.wait_idle(10)
        self.root.update()
        self.assert_gutter(app.docs[0])
        self.assertEqual(self.numbers(app.docs[0])[0], "1")

        app.select(app.docs[2])
        app.wait_idle(10)
        self.root.update()
        self.assert_gutter(app.docs[2])

        d = app.docs[0]
        app.select(d)
        app.wait_idle(10)
        d.text.yview_moveto(1.0)
        app.wait_idle(10)
        self.root.update()
        self.assert_gutter(d)
        self.assertEqual(self.numbers(d)[-1], str(d.total_lines()))

        d.text.yview_moveto(0.4)
        app.wait_idle(10)
        self.root.update()
        self.assert_gutter(d)
        self.assertNotEqual(self.numbers(d)[0], "1")   # we have scrolled away from the top

        size = int(app.f_text.cget("size"))
        app.zoom(3)
        app.wait_idle(10)
        self.root.update()
        self.assertGreater(int(app.f_text.cget("size")), size)
        self.assert_gutter(d)
        app.zoom_reset()
        app.wait_idle(10)
        self.root.update()
        self.assert_gutter(d)

        app.wrap_var.set(True)
        app.toggle_wrap()
        app.wait_idle(10)
        self.root.update()
        self.assert_gutter(d)
        app.wrap_var.set(False)
        app.toggle_wrap()
        app.wait_idle(10)
        self.root.update()
        self.assert_gutter(d)

class ScalingTests(GuiCase):
    def test_window_fits_work_area_at_every_scale_with_tabs_open(self):
        for pct in (100, 150, 200):
            app = self.make(["garden.py", "notes.md", "run.log"], ui_scale=pct)
            self.pump(100)
            self.assertAlmostEqual(app.factor, pct / 100.0)
            wx, wy, ww, wh = scaling.work_area(self.root)
            fx, fy, fr, fb = scaling.frame_rect(self.root)
            self.assertGreaterEqual(fx, wx - 2)
            self.assertLessEqual(fr, wx + ww + 2)
            self.assertLessEqual(fb, wy + wh + 2)
            bottom = self.root.winfo_rooty() + self.root.winfo_height()
            self.assertLessEqual(app.st_left.winfo_rooty() + app.st_left.winfo_height(), bottom + 1)
            self.assertGreater(app.btn_syntax.winfo_width(), 1)
            self._close()
            self.setUp()

    def test_fonts_and_chrome_grow_with_scale(self):
        a = self.make(["garden.py"], ui_scale=100)
        h100 = a.btn_syntax.winfo_reqheight()
        line100 = a.f_body.metrics("linespace")
        self._close()
        self.setUp()
        b = self.make(["garden.py"], ui_scale=200)
        self.assertGreater(b.f_body.metrics("linespace"), line100 * 1.6)
        self.assertGreater(b.btn_syntax.winfo_reqheight(), h100 * 1.6)

    def test_auto_scale_on_a_4k_screen_steps_up(self):
        if self.root.winfo_screenwidth() < 3000:
            self.skipTest("needs a 3000+ px wide screen (run: xvfb-run -a -s '-screen 0 3840x2160x24' ...)")
        app = self.make(["garden.py", "run.log"], ui_scale=0)
        self.assertGreaterEqual(app.factor, 1.5)
        wx, wy, ww, wh = scaling.work_area(self.root)
        self.assertLessEqual(self.root.winfo_width(), ww)
        self.assertLessEqual(self.root.winfo_height(), wh)
        d = app.active
        self.pump(200)
        self.assertGreater(d.gutter.winfo_width(), 30)
        self.assertGreater(int(app.f_text.cget("size")), 0)

    def test_changing_scale_in_settings_keeps_tabs_and_scroll(self):
        app = self.make(["garden.py", "notes.md"])
        new = app.settings.copy()
        new.ui_scale = 150
        app.apply_settings(new)
        self.pump(100)
        self.assertAlmostEqual(app.factor, 1.5)
        self.assertEqual(len(app.docs), 2)
        self.assertIn("import", tagged(app.docs[0].text, "syn_kw"))


if __name__ == "__main__":
    unittest.main()
