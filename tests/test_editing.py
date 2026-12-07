"""Editing (0.2.0): typing in Plain or Syntax (one shared document), New / Open / Save / Save As, undo and redo,
unsaved-changes prompts, colours and the Rendered preview catching up a moment after you stop typing.

Same rules as test_gui.py: needs a display (xvfb-run -a on Linux), invented files in a temp folder only, and
every question the app would ask is answered by the test, so nothing blocks.
"""
from __future__ import annotations

import os
import stat
import sys
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from test_gui import HAVE_DISPLAY, GuiCase, snapshot, tagged, texts  # noqa: E402
from text_viewer import reader  # noqa: E402
from text_viewer.settings import Settings  # noqa: E402

if HAVE_DISPLAY:
    from text_viewer import docview  # noqa: E402
    from text_viewer.dialogs import SaveChangesDialog  # noqa: E402
    from text_viewer.gui import DIRTY_MARK  # noqa: E402


class EditCase(GuiCase):
    def put(self, name: str, data: bytes) -> str:
        path = os.path.join(self.tmp, name)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def read(self, path) -> bytes:
        with open(path, "rb") as fh:
            return fh.read()

    def edit_app(self, files, **kw):
        kw.setdefault("default_view", "plain")
        app = self.make(files, **kw)
        return app, app.active

    def type_text(self, doc, chars: str):
        """Type like a person: one key event per character, into the focused text area."""
        doc.text.focus_force()
        self.root.update()
        for ch in chars:
            if ch == "\n":
                doc.text.event_generate("<Return>")
            else:
                doc.text.event_generate("<KeyPress>", keysym=ch if ch.isalnum() else "space" if ch == " " else ch)
        self.root.update()

    def body(self, doc) -> str:
        return doc.text.get("1.0", "end-1c")


class TypingTests(EditCase):
    def test_plain_and_syntax_are_editable_and_rendered_is_read_only(self):
        app, d = self.edit_app(["garden.py"])
        self.assertTrue(d.is_editing())
        self.assertEqual(str(d.text.cget("state")), "normal")
        app.set_view(True)
        self.assertTrue(d.is_editing())
        self.assertEqual(str(d.text.cget("state")), "normal")
        app.set_view(False)
        self.assertEqual(str(d.text.cget("state")), "normal")
        md = app.open_paths([self.path("readme.md")])
        app.set_view("rendered")
        self.assertTrue(app.wait_idle(10))
        self.assertEqual(md.view_name(), "rendered")
        self.assertEqual(str(md.rtext.cget("state")), "disabled")
        self.assertFalse(md.is_editing())

    def test_typing_in_plain_changes_the_text_but_not_the_file(self):
        path = self.put("typing.txt", b"hello\n")
        before = snapshot(path)
        app, d = self.edit_app([path])
        d.text.mark_set("insert", "1.5")
        self.type_text(d, "abc")
        self.assertEqual(self.body(d), "helloabc")
        self.assertEqual(snapshot(path), before)

    def test_typing_in_the_rendered_preview_does_nothing_and_says_how_to_edit(self):
        app, d = self.edit_app(["notes.md"], markdown_view="rendered")
        self.assertEqual(d.view_name(), "rendered")
        before = self.body(d)
        d.rtext.focus_force()
        self.root.update()
        d.rtext.event_generate("<KeyPress>", keysym="z")
        d.text.event_generate("<KeyPress>", keysym="z")
        self.root.update()
        self.assertEqual(self.body(d), before)
        self.assertFalse(d.dirty)
        self.assertIn("Plain or Syntax", app.status_msg)

    def test_ctrl_o_and_other_app_keys_never_type_into_the_file(self):
        app, d = self.edit_app(["plain.txt"])
        opened = []
        app.ask_open = lambda: opened.append(1) or ()
        d.text.focus_force()
        for seq in ("<Control-o>", "<Control-n>", "<Control-f>", "<Control-g>", "<Control-r>"):
            app.root.focus_force()
            d.text.focus_force()
            d.text.event_generate(seq)
            self.pump(30)
            for w in list(self.root.winfo_children()):        # Go to line window
                if w.winfo_class() == "Toplevel":
                    w.destroy()
        self.assertEqual(opened, [1])
        self.assertEqual(self.body(d), "Just some words.\nA second line.")
        self.assertFalse(d.dirty)


    def test_line_numbers_follow_lines_you_add_and_remove(self):
        app, d = self.edit_app(["plain.txt"])
        d.text.insert("end", "\nthree\nfour")
        self.pump(80)
        self.assertTrue(d.gutter_ready())
        self.assertEqual(d._gutter_numbers()[-1], "4")
        d.text.delete("2.end", "end")
        self.pump(80)
        self.assertTrue(d.gutter_ready())
        self.assertEqual(d._gutter_numbers()[-1], "2")


class SyntaxEditingTests(EditCase):
    """Plain and Syntax are two looks of one document: same text, one undo history, one dirty flag."""

    def syn_app(self, data=b"x = 1\n", name="s.py"):
        path = self.put(name, data)
        app, d = self.edit_app([path], default_view="syntax")
        self.assertEqual(d.view_name(), "syntax")
        return app, d, path

    def test_typing_in_syntax_updates_the_document(self):
        app, d, path = self.syn_app()
        d.text.mark_set("insert", "1.0")
        self.type_text(d, "abc")
        self.assertEqual(self.body(d), "abcx = 1")
        self.assertTrue(d.dirty)
        self.assertEqual(self.read(path), b"x = 1\n")

    def test_an_edit_in_syntax_shows_in_plain_and_the_other_way_round(self):
        app, d, _ = self.syn_app()
        d.text.insert("end", "\ny = 2")
        app.set_view(False)                                             # straight away, no pause
        self.assertEqual(self.body(d), "x = 1\ny = 2")
        d.text.insert("end", "\nz = 3")
        app.set_view(True)
        self.assertEqual(self.body(d), "x = 1\ny = 2\nz = 3")
        self.assertTrue(app.wait_idle(10))
        self.assertIn("3", tagged(d.text, "syn_num"))                   # and the new line is coloured

    def test_undo_and_redo_span_both_views(self):
        app, d, _ = self.syn_app()
        d.text.insert("end", "\nfrom_syntax = 1")
        d.text.edit_separator()
        app.set_view(False)
        d.text.insert("end", "\nfrom_plain = 2")
        d.text.edit_separator()
        app.set_view(True)
        d.undo()                                                        # the Plain edit, undone from Syntax
        self.assertEqual(self.body(d), "x = 1\nfrom_syntax = 1")
        app.set_view(False)
        d.undo()                                                        # the Syntax edit, undone from Plain
        self.assertEqual(self.body(d), "x = 1")
        self.assertFalse(d.dirty)
        app.set_view(True)
        d.redo()
        d.redo()
        self.assertEqual(self.body(d), "x = 1\nfrom_syntax = 1\nfrom_plain = 2")
        self.assertTrue(d.dirty)

    def test_dirty_flag_and_save_behave_the_same_from_syntax(self):
        app, d, path = self.syn_app(b"a = 1\r\n", "crlf.py")
        d.text.insert("end", "\nb = 2")
        self.pump(20)
        self.assertTrue(app.root.title().startswith(DIRTY_MARK))
        self.key(app, "<Control-s>")
        self.assertFalse(d.dirty)
        self.assertEqual(self.read(path), b"a = 1\r\nb = 2\r\n")
        self.assertEqual(d.view_name(), "syntax")
        d.text.insert("end", "\n")
        new = os.path.join(self.tmp, "renamed.py")
        app.ask_save_as = lambda doc: new
        self.key(app, "<Control-Shift-S>")
        self.assertEqual(d.path, new)
        self.assertEqual(self.read(new), b"a = 1\r\nb = 2\r\n\r\n")

    def test_colours_catch_up_after_a_pause_without_going_blank(self):
        app, d, _ = self.syn_app(b"x = 1\n")
        self.assertIn("1", tagged(d.text, "syn_num"))
        d.text.insert("end", "\ndef grow(): pass")
        self.assertTrue(d.preview_pending())
        self.assertNotIn("def", tagged(d.text, "syn_kw"))               # not recoloured on the keystroke
        self.assertIn("1", tagged(d.text, "syn_num"))                   # old colours stay meanwhile
        self.pump(docview.PREVIEW_MS + 150)
        self.assertTrue(app.wait_idle(10))
        self.assertIn("def", tagged(d.text, "syn_kw"))
        self.assertIn("1", tagged(d.text, "syn_num"))

    def test_a_heading_typed_on_the_last_line_in_syntax_gets_coloured(self):
        path = self.put("last.md", b"# Seed\n\nsome text\n")
        app, d = self.edit_app([path], default_view="syntax", markdown_view="syntax")
        self.assertEqual(d.view_name(), "syntax")
        d.text.mark_set("insert", "end-1c")
        self.type_text(d, "\n")
        d.text.insert("insert", "## Typed")                             # the key helper has no "#" key
        self.pump(docview.PREVIEW_MS + 150)
        self.assertTrue(app.wait_idle(10))
        self.assertIn("## Typed", tagged(d.text, "syn_head"))

    def test_edited_code_loses_its_old_colours(self):
        app, d, _ = self.syn_app(b"import os\nx = 1\n")
        self.assertIn("import", tagged(d.text, "syn_kw"))
        d.text.insert("1.2", "X")                                       # "imXport" is no keyword, but Tk lends
        self.assertIn("imXport", tagged(d.text, "syn_kw"))              # it the old colour until the recolour
        self.pump(docview.PREVIEW_MS + 150)
        self.assertTrue(app.wait_idle(10))
        self.assertEqual(tagged(d.text, "syn_kw"), [])

    def test_save_as_a_name_without_colours_clears_them(self):
        app, d, _ = self.syn_app(b"import os\n")
        d.text.insert("end", "\n")
        app.ask_save_as = lambda doc: os.path.join(self.tmp, "now-plain.txt")
        self.assertTrue(app.save_as_active())
        self.assertTrue(app.wait_idle(10))
        self.assertEqual(tagged(d.text, "syn_kw"), [])

    def test_typing_in_syntax_in_a_big_coloured_file_stays_quick(self):
        rows = b"".join(b'def f%d(x):\n    return x + %d  # note\n' % (i, i) for i in range(60_000))   # ~2.4 MB
        path = self.put("big-syntax.py", rows)
        app, d = self.edit_app([path], default_view="syntax")
        self.assertTrue(app.wait_idle(60))
        self.assertEqual(d.view_name(), "syntax")
        worst = 0.0
        d.text.focus_force()
        for i in range(20):
            d.text.mark_set("insert", f"{500 + i}.0")
            t0 = time.perf_counter()
            d.text.insert("insert", "x")
            self.root.update()
            worst = max(worst, time.perf_counter() - t0)
        self.pump(docview.PREVIEW_MS + 50)
        longest = 0.0                                                    # the recolour runs in small steps
        end = time.time() + 30
        while not d.highlight_idle() and time.time() < end:
            n, took = self.one_event()
            longest = max(longest, took)
            if not n:
                time.sleep(0.002)
        self.assertTrue(d.highlight_idle())
        self.assertLess(worst, 0.1, f"a key took {worst * 1000:.0f} ms")
        self.assertLess(longest, 0.25, f"a recolouring step took {longest * 1000:.0f} ms")
        self.assertIn("return", tagged(d.text, "syn_kw"))
        print(f"\n  ~2.4 MB Syntax edit: worst key {worst * 1000:.1f} ms, longest recolour step {longest * 1000:.1f} ms")


class DirtyTests(EditCase):
    def test_dirty_flag_is_set_by_an_edit_and_cleared_by_save(self):
        path = self.put("dirty.txt", b"one\n")
        app, d = self.edit_app([path])
        self.assertFalse(d.dirty)
        self.assertNotIn(DIRTY_MARK, app.root.title())
        d.text.insert("end", " two")
        self.pump(20)
        self.assertTrue(d.dirty)
        self.assertTrue(app.root.title().startswith(DIRTY_MARK))
        self.assertTrue(app.tab_widgets[d][3].cget("text").startswith(DIRTY_MARK))
        self.assertEqual(app.st_labels["edited"].cget("text"), "Unsaved changes")
        self.assertTrue(app.save_active())
        self.assertFalse(d.dirty)
        self.assertNotIn(DIRTY_MARK, app.root.title())
        self.assertFalse(app.tab_widgets[d][3].cget("text").startswith(DIRTY_MARK))
        self.assertEqual(app.st_labels["edited"].cget("text"), "")
        self.assertEqual(self.read(path), b"one two\n")

    def test_undo_back_to_the_saved_text_clears_the_dirty_mark(self):
        app, d = self.edit_app(["plain.txt"])
        d.text.insert("1.0", "X")
        self.pump(20)
        self.assertTrue(d.dirty)
        d.undo()
        self.pump(20)
        self.assertFalse(d.dirty)
        self.assertEqual(self.body(d), "Just some words.\nA second line.")

    def test_reading_a_file_in_does_not_count_as_an_edit(self):
        big = self.put("bigish.log", b"".join(b"line %d\n" % i for i in range(200_000)))
        app, d = self.edit_app([big])
        self.assertFalse(d.dirty)
        self.assertFalse(d.preview_pending())
        with self.assertRaises(Exception):
            d.text.edit_undo()                      # nothing to undo: loading left no history
        d.reload()
        self.assertTrue(app.wait_idle(30))
        self.assertFalse(d.dirty)

    def test_save_without_changes_leaves_the_file_and_its_time_alone(self):
        path = self.put("same.txt", b"same\r\n")
        before = snapshot(path)
        app, d = self.edit_app([path])
        time.sleep(0.02)
        self.assertTrue(app.save_active())
        self.key(app, "<Control-s>")
        self.assertEqual(snapshot(path), before)


class SaveBytesTests(EditCase):
    def edit_and_save(self, data: bytes, edit, name="f.txt") -> bytes:
        path = self.put(name, data)
        app = getattr(self, "_app", None)
        if app is None:
            app, d = self.edit_app([path])
            self._app = app                                             # one window per test: open the next file in it
        else:
            d = app.open_paths([path])
            self.assertTrue(app.wait_idle(10))
        edit(d)
        self.pump(20)
        self.assertTrue(d.dirty)
        self.assertTrue(app.save_active())
        return self.read(path)

    def test_crlf_stays_crlf_and_the_last_line_break_is_kept(self):
        out = self.edit_and_save(b"one\r\ntwo\r\n", lambda d: d.text.insert("end", "\nthree"))
        self.assertEqual(out, b"one\r\ntwo\r\nthree\r\n")

    def test_lf_and_no_final_line_break_stay_that_way(self):
        out = self.edit_and_save(b"a\nb", lambda d: d.text.insert("end", "c"))
        self.assertEqual(out, b"a\nbc")

    def test_utf8_with_bom_keeps_the_bom_and_plain_utf8_gets_none(self):
        out = self.edit_and_save(b"\xef\xbb\xbfcaf\xc3\xa9\n", lambda d: d.text.insert("end", "!"), "bom2.txt")
        self.assertEqual(out, b"\xef\xbb\xbfcaf\xc3\xa9!\n")
        out = self.edit_and_save(b"caf\xc3\xa9\n", lambda d: d.text.insert("end", "!"), "nobom.txt")
        self.assertEqual(out, b"caf\xc3\xa9!\n")

    def test_utf16_and_windows_1252_keep_their_encoding(self):
        out = self.edit_and_save("Caf\u00e9\r\n".encode("utf-16"), lambda d: d.text.insert("end", "\nok"), "u16.txt")
        self.assertEqual(out, "Caf\u00e9\r\nok\r\n".encode("utf-16"))
        out = self.edit_and_save("\u20ac5 caf\u00e9\r\n".encode("cp1252"), lambda d: d.text.insert("1.0", "\u201c"),
                                 "1252.txt")
        self.assertEqual(out, "\u201c\u20ac5 caf\u00e9\r\n".encode("cp1252"))

    def test_emoji_in_a_windows_1252_file_offers_utf8(self):
        path = self.put("old2.txt", "caf\u00e9\r\n".encode("cp1252"))
        before = snapshot(path)
        app, d = self.edit_app([path])
        d.text.insert("end", " \U0001F331")
        asked = []
        app.confirm = lambda title, msg: asked.append(msg) or False          # No: nothing is written
        self.assertFalse(app.save_active())
        self.assertIn("Windows-1252", asked[0])
        self.assertEqual(snapshot(path), before)
        self.assertTrue(d.dirty)
        app.confirm = lambda title, msg: True                                 # Yes: saved as UTF-8
        self.assertTrue(app.save_active())
        self.assertEqual(self.read(path), "caf\u00e9 \U0001F331\r\n".encode("utf-8"))
        self.assertEqual(d.status()["encoding"], "UTF-8")

    def test_a_read_only_file_is_not_saved_over_and_says_why(self):
        path = self.put("ro2.txt", b"read me\n")
        os.chmod(path, stat.S_IREAD)
        try:
            app, d = self.edit_app([path])
            d.text.insert("end", "!")
            self.assertFalse(app.save_active())
            self.assertIn("read-only", str(self.msgs[-1][0]))
            self.assertEqual(self.read(path), b"read me\n")
            self.assertTrue(d.dirty)
        finally:
            os.chmod(path, stat.S_IREAD | stat.S_IWRITE)

    def test_saving_clears_a_changed_on_disk_notice_and_does_not_raise_a_new_one(self):
        path = self.put("watch.txt", b"v1\n")
        app, d = self.edit_app([path])
        d.text.insert("end", "+")
        self.assertTrue(app.save_active())
        d.check_disk()
        self.assertIsNone(getattr(d, "_banner", None))

    def test_a_cut_off_big_file_cannot_be_edited_or_saved(self):
        path = self.put("huge.txt", b"x" * 5000 + b"\n")
        with mock.patch.object(reader, "MAX_LOAD_BYTES", 1000):
            app, d = self.edit_app([path])
        self.assertTrue(d.info.truncated)
        self.assertFalse(d.is_editing())
        self.assertEqual(str(d.text.cget("state")), "disabled")
        self.assertFalse(app.save_active())
        self.assertIn("very big file", app.status_msg)
        self.assertEqual(self.read(path), b"x" * 5000 + b"\n")

    def test_binary_shown_as_text_cannot_be_edited(self):
        app, d = self.edit_app(["noise.bin"])
        d.show_binary_as_text()
        self.assertTrue(app.wait_idle(10))
        self.assertFalse(d.is_editing())
        self.assertFalse(app.save_active())


class NewAndSaveAsTests(EditCase):
    def test_new_starts_an_empty_untitled_tab_with_no_path_ready_to_type(self):
        app, first = self.edit_app(["plain.txt"])
        self.key(app, "<Control-n>")
        self.assertTrue(app.wait_idle(10))
        d = app.active
        self.assertIsNot(d, first)
        self.assertEqual(d.path, "")
        self.assertTrue(d.title().startswith("Untitled"))
        self.assertEqual(self.body(d), "")
        self.assertTrue(d.is_editing())
        self.assertFalse(d.dirty)
        self.assertIn("not saved yet", d.status()["path"])
        self.assertEqual(len(app.docs), 2)

    def test_new_file_even_when_the_default_view_is_syntax_opens_in_plain(self):
        app = self.make([], default_view="syntax")
        d = app.new_file()
        self.assertTrue(app.wait_idle(10))
        self.assertEqual(d.view_name(), "plain")
        self.assertTrue(d.is_editing())

    def test_first_save_of_a_new_file_asks_for_a_name_and_then_remembers_it(self):
        app = self.make([])
        d = app.new_file()
        app.wait_idle(10)
        d.text.insert("1.0", "def f():\n    return 1")
        target = os.path.join(self.tmp, "made.py")
        asked = []
        app.ask_save_as = lambda doc: asked.append(doc) or target
        self.assertTrue(app.save_active())
        self.assertEqual(asked, [d])
        self.assertEqual(d.path, target)
        self.assertEqual(d.title(), "made.py")
        self.assertEqual(d.detected, "Python")                         # the new name brings its language
        self.assertEqual(self.read(target), ("def f():" + os.linesep + "    return 1").encode())
        self.assertIn(target, app.settings.recent_files)
        self.assertFalse(d.dirty)
        d.text.insert("end", "\n")
        app.ask_save_as = lambda doc: self.fail("a saved file must not ask for a name again")
        self.assertTrue(app.save_active())

    def test_cancelling_the_save_as_window_writes_nothing(self):
        app = self.make([])
        d = app.new_file()
        app.wait_idle(10)
        d.text.insert("1.0", "draft")
        app.ask_save_as = lambda doc: ""
        self.assertFalse(app.save_active())
        self.assertTrue(d.dirty)
        self.assertEqual(d.path, "")

    def test_save_as_writes_the_new_file_keeps_the_old_one_and_switches_to_the_new_path(self):
        src = self.put("orig.txt", b"# Title\r\n")
        app, d = self.edit_app([src])
        d.text.insert("end", "\nmore")
        new = os.path.join(self.tmp, "copy.md")
        app.ask_save_as = lambda doc: new
        self.key(app, "<Control-Shift-S>")
        self.assertEqual(d.path, new)
        self.assertEqual(d.key, docview.path_key(new))
        self.assertEqual(self.read(new), b"# Title\r\nmore\r\n")          # same CRLF style as the file it came from
        self.assertEqual(self.read(src), b"# Title\r\n")                  # the original is untouched
        self.assertTrue(d.can_render())                                   # .md now: the Rendered view is there
        self.assertIn("copy.md", app.root.title())
        self.assertFalse(d.dirty)

    def test_save_as_onto_a_file_open_in_another_tab_is_refused(self):
        a = self.put("one.txt", b"1\n")
        b = self.put("two.txt", b"2\n")
        app = self.make([a, b], default_view="plain")
        d = app.active
        d.text.insert("end", "!")
        app.ask_save_as = lambda doc: a
        self.assertFalse(app.save_as_active())
        self.assertIn("open in another tab", app.status_msg)
        self.assertEqual(self.read(a), b"1\n")

    def test_opening_a_file_replaces_an_untouched_new_tab_but_keeps_one_with_typing(self):
        app = self.make([])
        app.new_file()
        app.wait_idle(10)
        app.open_paths([self.path("plain.txt")])
        app.wait_idle(10)
        self.assertEqual([d.title() for d in app.docs], ["plain.txt"])
        n = app.new_file()
        app.wait_idle(10)
        n.text.insert("1.0", "keep me")
        app.open_paths([self.path("garden.py")])
        app.wait_idle(10)
        self.assertIn(n, app.docs)

    def test_new_tabs_are_not_restored_next_time_and_never_reach_recent_files(self):
        app = self.make(["plain.txt"])
        app.new_file()
        app.wait_idle(10)
        app.save_session(immediate=True)
        s = Settings.load()
        self.assertEqual(len(s.session_tabs), 1)
        self.assertTrue(all(s.session_tabs))
        self.assertNotIn("", s.recent_files)


class UndoRedoTests(EditCase):
    def test_undo_and_redo_with_the_keyboard_use_the_tk_stack(self):
        app, d = self.edit_app(["plain.txt"])
        self.assertTrue(int(d.text.cget("undo")))
        self.assertEqual(int(d.text.cget("maxundo")), -1)
        self.assertTrue(int(d.text.cget("autoseparators")))
        d.text.mark_set("insert", "1.0")
        self.type_text(d, "Hi ")
        self.assertTrue(self.body(d).startswith("Hi Just"))
        d.text.event_generate("<Control-z>")
        self.root.update()
        self.assertTrue(self.body(d).startswith("Just"))
        d.text.event_generate("<Control-y>")
        self.root.update()
        self.assertTrue(self.body(d).startswith("Hi Just"))
        d.text.event_generate("<Control-z>")
        d.text.event_generate("<Control-Shift-Z>")                    # Ctrl+Shift+Z redoes too
        self.root.update()
        self.assertTrue(self.body(d).startswith("Hi Just"))

    def test_undo_after_save_goes_back_past_the_save_and_marks_it_edited_again(self):
        path = self.put("undo.txt", b"a\n")
        app, d = self.edit_app([path])
        d.text.insert("end", "b")
        app.save_active()
        d.undo()
        self.pump(20)
        self.assertEqual(self.body(d), "a")
        self.assertTrue(d.dirty)
        d.redo()
        self.pump(20)
        self.assertFalse(d.dirty)

    def test_undo_does_nothing_in_the_rendered_preview(self):
        path = self.put("u.md", b"# Hi\n")
        app, d = self.edit_app([path], markdown_view="plain")
        d.text.insert("1.0", "X")
        app.set_view("rendered")
        d.undo()
        self.assertTrue(self.body(d).startswith("X"))
        app.set_view(False)
        d.undo()
        self.assertFalse(self.body(d).startswith("X"))

    def test_cut_copy_paste_and_select_all(self):
        app, d = self.edit_app(["plain.txt"])
        d.select_all()
        d.copy()
        self.assertEqual(self.root.clipboard_get(), "Just some words.\nA second line.")
        d.text.tag_remove("sel", "1.0", "end")
        d.text.tag_add("sel", "1.0", "1.5")
        d.cut()
        self.root.update()
        self.assertEqual(self.root.clipboard_get(), "Just ")
        self.assertTrue(self.body(d).startswith("some words."))
        d.text.mark_set("insert", "end-1c")
        d.paste()
        self.root.update()
        self.assertTrue(self.body(d).endswith("line.Just "))
        self.assertTrue(d.dirty)

    def test_file_and_edit_menus_list_the_familiar_commands_with_their_keys(self):
        app, d = self.edit_app(["plain.txt"])

        def entries(menu):
            out = {}
            for i in range(menu.index("end") + 1):
                if menu.type(i) == "command":
                    out[menu.entrycget(i, "label")] = (menu.entrycget(i, "accelerator"), menu.entrycget(i, "state"))
            return out

        f = entries(app.build_file_menu())
        for label, acc in (("New", "Ctrl+N"), ("Open…", "Ctrl+O"), ("Save", "Ctrl+S"), ("Save as…", "Ctrl+Shift+S")):
            self.assertEqual(f[label][0], acc)
            self.assertEqual(f[label][1], "normal")
        e = entries(app.build_edit_menu())
        for label, acc in (("Undo", "Ctrl+Z"), ("Redo", "Ctrl+Y"), ("Cut", "Ctrl+X"), ("Copy", "Ctrl+C"),
                           ("Paste", "Ctrl+V"), ("Select all", "Ctrl+A")):
            self.assertEqual(e[label], (acc, "normal"))
        app.set_view(True)
        e = entries(app.build_edit_menu())
        self.assertEqual(e["Undo"][1], "normal")                       # Syntax is editable too
        md = app.open_paths([self.path("readme.md")])
        app.set_view("rendered")
        app.wait_idle(10)
        e = entries(app.build_edit_menu())
        self.assertEqual(e["Undo"][1], "disabled")                     # the Rendered preview is read-only
        self.assertEqual(e["Copy"][1], "normal")
        self.assertTrue(any("Plain or Syntax" in k for k in e))
        app.select(d)
        # the menu commands really run
        app.set_view(False)
        m = app.build_edit_menu()
        labels = [m.entrycget(i, "label") if m.type(i) == "command" else "" for i in range(m.index("end") + 1)]
        m.invoke(labels.index("Select all"))
        self.assertEqual(d.selection(), "Just some words.\nA second line.")
        self.assertIn("File ▾", texts(app.top))
        self.assertIn("Edit ▾", texts(app.top))


class PreviewTests(EditCase):
    def test_previews_catch_up_after_a_pause_not_on_every_key(self):
        path = self.put("live.py", b"x = 1\n")
        app, d = self.edit_app([path])
        app.set_view(True)
        app.wait_idle(10)
        self.assertNotIn("def", tagged(d.text, "syn_kw"))
        app.set_view(False)
        d.text.insert("end", "\ndef grow(): pass")
        self.assertTrue(d.preview_pending())
        self.pump(docview.PREVIEW_MS // 3)
        self.assertTrue(d.preview_pending())                            # still typing: nothing rebuilt yet
        d.text.insert("end", "\n")                                      # another key restarts the wait
        self.pump(docview.PREVIEW_MS // 2)
        self.assertTrue(d.preview_pending())
        self.pump(docview.PREVIEW_MS + 150)
        self.assertFalse(d.preview_pending())
        app.set_view(True)
        self.assertTrue(app.wait_idle(10))
        self.assertIn("def", tagged(d.text, "syn_kw"))                  # the edit reached the Syntax view

    def test_edits_reach_the_rendered_page(self):
        path = self.put("live.md", b"# Old title\n")
        app, d = self.edit_app([path], markdown_view="plain")
        app.set_view("rendered")
        app.wait_idle(10)
        self.assertIn("Old title", d.rtext.get("1.0", "end"))
        app.set_view(False)
        d.text.delete("1.0", "end")
        d.text.insert("1.0", "# New title\n\n**bold words**")
        self.pump(docview.PREVIEW_MS + 150)
        app.set_view("rendered")
        self.assertTrue(app.wait_idle(10))
        page = d.rtext.get("1.0", "end")
        self.assertIn("New title", page)
        self.assertNotIn("Old title", page)
        self.assertIn("bold words", tagged(d.rtext, "r_b"))

    def test_switching_views_straight_after_typing_never_shows_an_old_preview(self):
        path = self.put("quick.md", b"# Before\n")
        app, d = self.edit_app([path], markdown_view="plain")
        d.text.delete("1.0", "end")
        d.text.insert("1.0", "# After\n")
        self.assertTrue(d.preview_pending())
        app.set_view("rendered")                                        # no pause at all
        self.assertTrue(app.wait_idle(10))
        self.assertIn("After", d.rtext.get("1.0", "end"))
        self.assertNotIn("Before", d.rtext.get("1.0", "end"))

    def test_a_preview_on_screen_rebuilds_when_the_text_changes_under_it(self):
        path = self.put("under.md", b"# One\n")
        app, d = self.edit_app([path], markdown_view="rendered")
        self.assertEqual(d.view_name(), "rendered")
        d.text.configure(state="normal")                                # e.g. a future split view
        d.text.insert("end", "\n\n## Two")
        self.pump(docview.PREVIEW_MS + 150)
        self.assertTrue(app.wait_idle(10))
        self.assertIn("Two", d.rtext.get("1.0", "end"))

    def test_typing_in_a_big_file_stays_quick(self):
        path = self.put("big-edit.log", b"".join(b"2026-03-01 INFO line %d of the log\n" % i for i in range(300_000)))
        app, d = self.edit_app([path])
        self.assertTrue(d.is_editing())
        worst = 0.0
        d.text.focus_force()
        for i in range(20):
            d.text.mark_set("insert", f"{1000 + i}.0")
            t0 = time.perf_counter()
            d.text.insert("insert", "x")
            self.root.update()
            worst = max(worst, time.perf_counter() - t0)
        t0 = time.perf_counter()
        self.pump(docview.PREVIEW_MS + 200)                              # the catch-up step itself
        catch_up = time.perf_counter() - t0 - (docview.PREVIEW_MS + 200) / 1000
        self.assertLess(worst, 0.1, f"a key took {worst * 1000:.0f} ms")
        self.assertLess(catch_up, 0.25, f"the preview catch-up took {catch_up * 1000:.0f} ms")
        print(f"\n  ~11 MB edit: worst key {worst * 1000:.1f} ms, catch-up overhead {max(0, catch_up) * 1000:.1f} ms")


class UnsavedPromptTests(EditCase):
    def dirty_app(self, *names):
        paths = [self.put(n, f"{n}\n".encode()) for n in names]
        app = self.make(paths, default_view="plain")
        for d in app.docs:
            app.select(d)
            d.text.insert("end", "+")
        self.pump(20)
        return app, paths

    def test_closing_an_edited_tab_asks_and_cancel_keeps_it(self):
        app, (p,) = self.dirty_app("c1.txt")
        d = app.active
        asked = []
        app.ask_unsaved = lambda doc: asked.append(doc) or "cancel"
        self.assertFalse(app.close(d))
        self.assertEqual(asked, [d])
        self.assertIn(d, app.docs)
        self.assertEqual(self.body(d), "c1.txt+")
        self.assertEqual(self.read(p), b"c1.txt\n")

    def test_dont_save_closes_without_writing(self):
        app, (p,) = self.dirty_app("c2.txt")
        app.ask_unsaved = lambda doc: "discard"
        self.key(app, "<Control-w>")
        self.assertEqual(app.docs, [])
        self.assertEqual(self.read(p), b"c2.txt\n")

    def test_save_writes_then_closes(self):
        app, (p,) = self.dirty_app("c3.txt")
        app.ask_unsaved = lambda doc: "save"
        self.assertTrue(app.close(app.active))
        self.assertEqual(app.docs, [])
        self.assertEqual(self.read(p), b"c3.txt+\n")

    def test_save_on_a_new_file_that_then_cancels_the_name_keeps_the_tab(self):
        app = self.make([])
        d = app.new_file()
        app.wait_idle(10)
        d.text.insert("1.0", "draft")
        app.ask_unsaved = lambda doc: "save"
        app.ask_save_as = lambda doc: ""
        self.assertFalse(app.close(d))
        self.assertIn(d, app.docs)

    def test_a_clean_tab_closes_without_a_question(self):
        app = self.make(["plain.txt"])
        app.ask_unsaved = lambda doc: self.fail("nothing to save, so nothing to ask")
        self.assertTrue(app.close(app.active))

    def test_window_close_asks_for_each_edited_tab_and_cancel_keeps_the_window(self):
        app, paths = self.dirty_app("w1.txt", "w2.txt", "w3.txt")
        asked = []

        def answer(doc):
            asked.append(doc.title())
            return "discard" if len(asked) == 1 else "cancel"

        app.ask_unsaved = answer
        app.root.protocol("WM_DELETE_WINDOW")                            # the ✕ is wired to on_close
        self.assertIn("on_close", app.root.protocol("WM_DELETE_WINDOW"))
        self.assertFalse(app.on_close())
        self.assertEqual(asked, ["w1.txt", "w2.txt"])                   # stopped at the Cancel
        self.assertTrue(app.root.winfo_exists())
        self.assertEqual(len(app.docs), 3)                              # nothing closed when you cancel
        self.assertEqual([self.read(p) for p in paths], [b"w1.txt\n", b"w2.txt\n", b"w3.txt\n"])

    def test_window_close_saving_everything(self):
        app, paths = self.dirty_app("s1.txt", "s2.txt")
        app.ask_unsaved = lambda doc: "save"
        self.assertTrue(app.on_close())
        self.assertEqual([self.read(p) for p in paths], [b"s1.txt+\n", b"s2.txt+\n"])
        import tkinter as tk
        self.root = tk.Tk()

    def test_reload_of_an_edited_tab_asks_first(self):
        app, (p,) = self.dirty_app("r1.txt")
        d = app.active
        app.confirm = lambda title, msg: False
        app.reload_active()
        self.assertTrue(app.wait_idle(10))
        self.assertEqual(self.body(d), "r1.txt+")
        app.confirm = lambda title, msg: True
        app.reload_active()
        self.assertTrue(app.wait_idle(10))
        self.assertEqual(self.body(d), "r1.txt")
        self.assertFalse(d.dirty)

    def test_close_others_and_close_all_stop_at_cancel(self):
        app, _ = self.dirty_app("o1.txt", "o2.txt")
        app.ask_unsaved = lambda doc: "cancel"
        self.assertFalse(app.close_all())
        self.assertEqual(len(app.docs), 2)
        self.assertFalse(app.close_others(app.docs[0]))
        self.assertEqual(len(app.docs), 2)

    def test_a_late_unsaved_mark_repaint_for_a_closed_or_missing_tab_is_skipped(self):
        """Regression: a <<Modified>> repaint that arrived after the tab strip lost the tab raised
        'invalid command name' (seen once on the Save As path)."""
        errors = []
        self.root.report_callback_exception = lambda *exc: errors.append(exc)
        app, (p,) = self.dirty_app("late1.txt")
        d = app.active
        app.tab_widgets[d][0].destroy()                                 # the tab's widgets are gone, the doc is not
        d.text.edit_modified(False)                                     # queues a repaint of the ● mark
        app.on_doc_changed(d)
        self.pump(50)
        app._paint_tabs()
        app.ask_unsaved = lambda doc: "discard"
        d2 = app.new_file()
        app.wait_idle(10)
        d2.text.insert("1.0", "x")                                      # pending <<Modified>> ...
        app.tab_widgets.pop(d2)[0].destroy()
        app.docs.remove(d2)                                             # ... for a tab that is already closed
        self.pump(50)
        app.on_doc_changed(d2)
        d3 = app.new_file()                                             # the window going away: bars first, tabs last
        app.wait_idle(10)
        d3.text.insert("end", "y")
        app.top.destroy()
        d3.text.edit_modified(False)
        self.pump(50)
        app.on_doc_changed(d3)
        self.assertEqual(errors, [])

    def test_the_save_changes_window_answers_save_dont_save_and_cancel(self):
        app = self.make([])
        for button, want in (("btn_save", "save"), ("btn_discard", "discard"), ("btn_cancel", "cancel")):
            dlg = SaveChangesDialog(app, "notes.txt")
            shown = " ".join(texts(dlg.win))
            self.assertIn("notes.txt", shown)
            self.assertIn("Don't save", shown)
            self.root.after(50, lambda b=getattr(dlg, button): b._click(None))
            self.assertEqual(dlg.run(), want)
        dlg = SaveChangesDialog(app, "x.txt")
        self.root.after(50, lambda: dlg.win.event_generate("<Escape>"))
        dlg.win.focus_force()
        self.assertEqual(dlg.run(), "cancel")


if __name__ == "__main__":
    unittest.main()
