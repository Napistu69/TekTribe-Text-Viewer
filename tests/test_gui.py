"""GUI behaviour tests: tabs, views, colours, find, go to line, errors, big files, Settings, About, scaling.

They need a display (Windows, or `xvfb-run -a` on Linux) and skip themselves without one. Config goes to a temp
file, never the user's own. Message boxes and file pickers are replaced so nothing blocks.
"""
from __future__ import annotations

import os
import shutil
import stat
import sys
import tempfile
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
from text_viewer import highlight, reader, scaling, updates  # noqa: E402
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
        app = self.make(["garden.py"])
        self.key(app, "<Control-Shift-S>")
        self.assertFalse(app.active.syntax_on)
        self.key(app, "<Control-Shift-S>")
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

    def test_typing_into_the_text_does_nothing(self):
        app = self.make(["plain.txt"])
        d = app.active
        d.text.focus_force()
        for seq in ("<KeyPress-a>", "<Return>", "<BackSpace>", "<Delete>", "<Control-v>", "<Control-x>", "<<Paste>>", "<<Cut>>"):
            d.text.event_generate(seq)
        self.pump(50)
        self.assertEqual(d.text.get("1.0", "end-1c"), "Just some words.\nA second line.")
        self.assertEqual(str(d.text.cget("state")), "disabled")
        self.assertEqual(snapshot(self.path("plain.txt"))[0], b"Just some words.\nA second line.\n")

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
        self.assertIn("0.1.0", shown)
        self.assertIn("MIT", shown)
        self.assertIn("Napistu69/TekTribe-Text-Viewer", shown)
        self.assertIn("overseer.ae", shown)
        self.assertIn("never changed", shown)
        about.copy()
        self.assertIn("TekTribe Text Viewer 0.1.0", self.root.clipboard_get())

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
