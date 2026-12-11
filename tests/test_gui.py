"""TekPad's window, offscreen: it starts, every toolbar button does its job, and the old features still work."""
import os
import time

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QKeySequence, QTextCursor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from conftest import pump  # noqa: E402

TOOLBAR = ["new", "open", "save", "save_all", "close", "close_all", "print", "cut", "copy", "paste", "undo", "redo",
           "find", "replace", "zoom_in", "zoom_out"]
GROUPS = [["new", "open", "save", "save_all"], ["close", "close_all"], ["print"], ["cut", "copy", "paste"],
          ["undo", "redo"], ["find", "replace"], ["zoom_in", "zoom_out"]]


def write(path, text, encoding="utf-8", newline=""):
    with open(path, "w", encoding=encoding, newline=newline) as fh:
        fh.write(text)
    return str(path)


def read(path, encoding="utf-8"):
    with open(path, "rb") as fh:
        return fh.read().decode(encoding)


def key_of(win, action):
    return next(k for k, a in win.act.items() if a is action)


def click(win, key):
    """Press a toolbar button the way a mouse does (the real button, not just its action)."""
    b = win.page.quickbar.button_for(win.act[key])
    assert b.isEnabled(), f"{key} button is greyed out"
    b.click()
    pump(0.05)


def type_text(win, text):
    win.page.editor.setFocus()
    win.page.editor.insertPlainText(text)
    pump(0.02)


def select_word(win, word):
    ed = win.page.editor
    c = ed.document().find(word)
    assert not c.isNull(), word
    ed.setTextCursor(c)


# ---- start-up -------------------------------------------------------------------------------
def test_launches_offscreen_with_the_tekpad_name(make_window):
    from tekpad import APP_VERSION
    win = make_window()
    assert win.isVisible()
    assert "TekPad" in win.windowTitle()
    assert win.version == APP_VERSION == "0.3.0"
    assert win.page.stack.currentWidget() is win.page.empty


def test_title_is_tek_in_gold_and_pad_in_ember(make_window):
    from tekpad.gui.theme.manager import manager
    win = make_window()
    title = win.titlebar.title
    assert (title.first_role, title.second_role) == ("action", "danger")
    t = manager().theme
    assert (t.action.upper(), t.danger.upper()) == ("#D9A441", "#E5573B")      # Ember: gold and ember red


def test_toolbar_has_the_notepad_plus_plus_buttons_in_order(make_window):
    win = make_window()
    bar = win.page.quickbar
    assert [key_of(win, b.action) for b in bar.buttons] == TOOLBAR
    assert [[key_of(win, b.action) for b in bar.buttons if bar.group_of[b] == g] for g in range(len(GROUPS))] == GROUPS


def test_every_toolbar_button_has_a_tooltip_with_its_shortcut(make_window):
    win = make_window()
    for b in win.page.quickbar.buttons:
        tip = b.toolTip()
        assert tip, key_of(win, b.action)
        sc = b.action.shortcut().toString(QKeySequence.NativeText)
        if sc:
            assert sc in tip, (tip, sc)


def test_shortcuts_follow_notepad_plus_plus(make_window):
    win = make_window()
    want = {"new": "Ctrl+N", "open": "Ctrl+O", "save": "Ctrl+S", "save_all": "Ctrl+Shift+S", "save_as": "Ctrl+Alt+S",
            "close": "Ctrl+W", "print": "Ctrl+P", "undo": "Ctrl+Z", "redo": "Ctrl+Y", "find": "Ctrl+F",
            "replace": "Ctrl+H", "goto": "Ctrl+G", "toggle_view": "Ctrl+Shift+H", "toggle_rendered": "Ctrl+Shift+R",
            "zoom_out": "Ctrl+-", "zoom_reset": "Ctrl+0"}
    for k, seq in want.items():
        got = [s.toString() for s in win.act[k].shortcuts()]
        assert seq in got, (k, got)
    every = [s.toString() for a in win.act.values() for s in a.shortcuts()]
    assert len(every) == len(set(every)), "two actions share a shortcut"


def test_ctrl_shift_s_really_saves_all(make_window, tmp_path):
    a, b = write(tmp_path / "a.txt", "one\n"), write(tmp_path / "b.txt", "two\n")
    win = make_window([a, b])
    for d in win.docs:
        win.select(d)
        type_text(win, "+")
    win.activateWindow()
    QTest.qWaitForWindowActive(win, 1000)
    QTest.keyClick(win.page.editor, Qt.Key_S, Qt.ControlModifier | Qt.ShiftModifier)
    pump(0.1)
    assert read(a) == "+one\n" and read(b) == "+two\n"


# ---- each toolbar button ----------------------------------------------------------------------
def test_new_button_opens_an_untitled_tab(make_window):
    win = make_window()
    click(win, "new")
    assert len(win.docs) == 1 and win.docs[0].title().startswith("Untitled")
    assert win.page.stack.currentWidget() is win.page.editor


def test_open_button_opens_the_chosen_files(make_window, tmp_path):
    a, b = write(tmp_path / "a.py", "x = 1\n"), write(tmp_path / "b.md", "# Hi\n")
    win = make_window()
    win._ask_open_paths = lambda: [a, b]
    click(win, "open")
    assert win.wait_idle()
    assert [os.path.basename(d.path) for d in win.docs] == ["a.py", "b.md"]
    assert win.current_doc().path == os.path.abspath(b)


def test_save_button_writes_the_file(make_window, tmp_path):
    p = write(tmp_path / "s.txt", "hello\r\nworld\r\n")
    win = make_window([p])
    type_text(win, "say ")
    assert win.current_doc().dirty
    click(win, "save")
    assert read(p) == "say hello\r\nworld\r\n"            # Windows line endings kept
    assert not win.current_doc().dirty


def test_save_button_on_untitled_asks_where(make_window, tmp_path):
    win = make_window()
    click(win, "new")
    type_text(win, "fresh")
    target = str(tmp_path / "new.txt")
    win._ask_save_path = lambda d: target
    click(win, "save")
    assert read(target) == "fresh"
    assert win.current_doc().path == target


def test_save_all_button_saves_every_changed_tab(make_window, tmp_path):
    a, b, c = (write(tmp_path / f"{n}.txt", f"{n}\n") for n in "abc")
    win = make_window([a, b, c])
    for d in win.docs[:2]:
        win.select(d)
        type_text(win, "!")
    before_c = os.stat(c).st_mtime_ns
    click(win, "save_all")
    assert (read(a), read(b), read(c)) == ("!a\n", "!b\n", "c\n")
    assert os.stat(c).st_mtime_ns == before_c                # untouched file stays untouched
    assert not any(d.dirty for d in win.docs)


def test_close_button_closes_the_tab(make_window, tmp_path):
    a, b = write(tmp_path / "a.txt", "a"), write(tmp_path / "b.txt", "b")
    win = make_window([a, b])
    click(win, "close")
    assert [os.path.basename(d.path) for d in win.docs] == ["a.txt"]


def test_close_all_asks_about_each_unsaved_tab(make_window, tmp_path):
    a, b, c = (write(tmp_path / f"{n}.txt", n) for n in "abc")
    win = make_window([a, b, c])
    for d in (win.docs[0], win.docs[2]):
        win.select(d)
        type_text(win, "edit ")
    asked = []
    win.ask_unsaved = lambda d, done: (asked.append(os.path.basename(d.path)), done("cancel"))
    click(win, "close_all")
    assert asked == ["a.txt"] and len(win.docs) == 3          # Cancel stops and keeps everything

    asked.clear()
    win.ask_unsaved = lambda d, done: (asked.append(os.path.basename(d.path)), done("discard"))
    click(win, "close_all")
    assert asked == ["a.txt", "c.txt"]                        # only the edited ones are asked about
    assert win.docs == []
    assert (read(a), read(c)) == ("a", "c")                   # Don't save really doesn't save


def test_close_all_save_answer_saves_first(make_window, tmp_path):
    a = write(tmp_path / "a.txt", "a")
    win = make_window([a])
    type_text(win, "kept ")
    win.ask_unsaved = lambda d, done: done("save")
    click(win, "close_all")
    assert read(a) == "kept a" and win.docs == []


def test_print_button_prints(make_window, tmp_path):
    from PySide6.QtPrintSupport import QPrinter
    p = write(tmp_path / "p.md", "# Title\n\nSome *text*.\n")
    win = make_window([p])
    out = str(tmp_path / "out.pdf")

    def printer():
        pr = QPrinter(QPrinter.HighResolution)
        pr.setOutputFormat(QPrinter.PdfFormat)
        pr.setOutputFileName(out)
        return pr
    win._ask_printer = printer
    click(win, "print")
    with open(out, "rb") as fh:
        assert fh.read(5) == b"%PDF-"
    assert os.path.getsize(out) > 1000


def test_cut_copy_paste_buttons(make_window, tmp_path):
    p = write(tmp_path / "c.txt", "alpha beta gamma")
    win = make_window([p])
    win.set_view("plain")
    clip = QApplication.clipboard()
    select_word(win, "beta")
    click(win, "copy")
    assert clip.text() == "beta"
    select_word(win, "alpha")
    click(win, "cut")
    assert clip.text() == "alpha"
    assert win.current_doc().text() == " beta gamma"
    c = win.page.editor.textCursor()
    c.movePosition(QTextCursor.End)
    win.page.editor.setTextCursor(c)
    click(win, "paste")
    assert win.current_doc().text() == " beta gammaalpha"


def test_undo_redo_buttons(make_window, tmp_path):
    p = write(tmp_path / "u.txt", "base")
    win = make_window([p])
    type_text(win, "new ")
    click(win, "undo")
    assert win.current_doc().text() == "base" and not win.current_doc().dirty
    click(win, "redo")
    assert win.current_doc().text() == "new base"


def test_find_button_opens_find_and_finds(make_window, tmp_path):
    p = write(tmp_path / "f.txt", "one two one three one")
    win = make_window([p])
    click(win, "find")
    fb = win.page.findbar
    assert fb.isVisible() and fb.row1.isVisible() and not fb.row2.isVisible()
    QTest.keyClicks(fb.find_edit, "one")
    pump(0.05)
    assert fb.count.text() == "3 matches"
    assert win.page.editor.textCursor().selectedText() == "one"
    first = win.page.editor.textCursor().selectionStart()
    win.find_step(True)
    assert win.page.editor.textCursor().selectionStart() > first


def test_replace_button_replaces_one_and_all_in_one_undo(make_window, tmp_path):
    p = write(tmp_path / "r.txt", "cat cat cat")
    win = make_window([p])
    click(win, "replace")
    fb = win.page.findbar
    assert fb.row2.isVisible()
    fb.find_edit.setText("cat")
    fb.rep_edit.setText("dog")
    fb.rep_one.click()
    assert win.current_doc().text() == "dog cat cat"
    fb.rep_all.click()
    assert win.current_doc().text() == "dog dog dog"
    win._edit("undo")
    assert win.current_doc().text() == "dog cat cat"


def test_zoom_buttons_change_the_text_size(make_window, tmp_path):
    p = write(tmp_path / "z.txt", "zoom")
    win = make_window([p])
    start = win.page.editor.font().pixelSize()
    click(win, "zoom_in")
    click(win, "zoom_in")
    assert win.page.editor.font().pixelSize() == start + 2
    click(win, "zoom_out")
    assert win.page.editor.font().pixelSize() == start + 1
    assert win.settings.text_zoom == 1


def test_buttons_grey_out_when_there_is_nothing_to_act_on(make_window):
    win = make_window()
    for k in ("save", "close", "cut", "undo", "print", "find"):
        assert not win.act[k].isEnabled(), k
    for k in ("new", "open"):
        assert win.act[k].isEnabled(), k


# ---- the features carried over from 0.2.0 --------------------------------------------------------
def test_tabs_cycle_and_reopen(make_window, tmp_path):
    paths = [write(tmp_path / f"{n}.txt", n) for n in "abc"]
    win = make_window(paths)
    win.select(win.docs[0])
    win.cycle(1)
    assert win.current_doc() is win.docs[1]
    win.cycle(-2)
    assert win.current_doc() is win.docs[2]
    win.close_active()
    win.reopen_closed()
    assert win.wait_idle()
    assert os.path.basename(win.current_doc().path) == "c.txt"


def test_opening_the_same_file_twice_focuses_its_tab(make_window, tmp_path):
    p = write(tmp_path / "a.txt", "a")
    win = make_window([p])
    win.new_file()
    win.open_paths([p])
    assert len(win.docs) == 2 and win.current_doc().path == os.path.abspath(p)


def test_plain_syntax_and_rendered_views(make_window, tmp_path):
    md = write(tmp_path / "n.md", "# Heading\n\n- item **bold**\n\n```python\nx = 1\n```\n")
    win = make_window([md])
    d = win.current_doc()
    assert d.view == "rendered" and win.page.stack.currentWidget() is win.page.browser
    assert "Heading" in win.page.browser.toPlainText() and "bold" in win.page.browser.toPlainText()
    assert "#" not in win.page.browser.toPlainText().split("\n")[0]
    win.set_view("syntax")
    assert win.wait_idle()
    assert win.page.stack.currentWidget() is win.page.editor
    assert any(d.highlighter.lines)                                  # colours arrived
    win.toggle_view()
    assert d.view == "plain"


def test_rendered_is_refused_for_non_markdown(make_window, tmp_path):
    p = write(tmp_path / "a.py", "x = 1\n")
    win = make_window([p])
    win.set_view("rendered")
    assert win.current_doc().view == "syntax"
    win.set_language("Markdown")
    win.set_view("rendered")
    assert win.current_doc().view == "rendered"


def test_line_numbers_and_wrap_toggles(make_window, tmp_path):
    p = write(tmp_path / "l.txt", "x" * 2000)
    win = make_window([p], width=900)
    ed = win.page.editor
    assert ed.viewportMargins().left() > 0
    win.page.lines.switch.click()
    assert ed.viewportMargins().left() == 0 and not win.settings.line_numbers
    win.page.wrap.switch.click()
    assert win.settings.word_wrap and ed.horizontalScrollBar().maximum() == 0


def test_go_to_line(make_window, tmp_path):
    p = write(tmp_path / "g.txt", "".join(f"line {i}\n" for i in range(1, 201)))
    win = make_window([p])
    win.open_goto()
    fb = win.page.findbar
    assert fb.row3.isVisible() and "200" in fb.goto_info.text()
    fb.goto_edit.setText("150")
    fb.goto_btn.click()
    assert win.page.editor.textCursor().blockNumber() == 149


def test_recent_files_menu(make_window, tmp_path):
    p = write(tmp_path / "recent.txt", "r")
    win = make_window([p])
    m = win.build_menu("recent")
    assert os.path.abspath(p) in [a.text() for a in m.actions()]


def test_session_is_restored(app, isolated_config, tmp_path, make_window):
    from tekpad.gui.window import TekPadWindow
    from tekpad.settings import Settings
    a, b = write(tmp_path / "a.txt", "a"), write(tmp_path / "b.txt", "b")
    win = make_window([a, b])
    win.select(win.docs[0])
    win._write_session()
    win._quit_ok = True
    win.close()
    win2 = TekPadWindow(Settings.load(), restore=True, startup_checks=False)
    make_window.keep(win2)
    try:
        assert win2.wait_idle()
        assert [os.path.basename(d.path) for d in win2.docs] == ["a.txt", "b.txt"]
        assert os.path.basename(win2.current_doc().path) == "a.txt"
    finally:
        win2._quit_ok = True


def test_file_watching_offers_reload(make_window, tmp_path):
    p = write(tmp_path / "w.log", "first\n")
    win = make_window([p])
    time.sleep(0.02)
    write(p, "first\nsecond line\n")
    os.utime(p, None)
    win._check_disks()
    d = win.current_doc()
    assert "disk" in d.banners and win.page.banner.isVisible()
    d.banners["disk"][1][0][1]()                       # the Reload button
    assert win.wait_idle()
    assert d.text() == "first\nsecond line\n" and "disk" not in d.banners


def test_big_file_opens_plain_with_a_colour_anyway_button(make_window, tmp_path):
    p = write(tmp_path / "big.py", "x = 1  # " + "y" * 60 + "\n" * 1 + ("print('hi')\n" * 120000))
    win = make_window([p], syntax_limit_mb=1)
    d = win.current_doc()
    assert d.view == "plain" and "big" in d.banners
    text, buttons, _ = d.banners["big"]
    assert buttons[0][0] == "Colour it anyway"
    buttons[0][1]()
    assert win.wait_idle(60)
    assert d.view == "syntax" and "big" not in d.banners


def test_binary_file_gets_a_notice_and_can_be_shown_anyway(make_window, tmp_path):
    p = tmp_path / "pic.png"
    p.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 20)
    win = make_window([p])
    d = win.current_doc()
    assert d.state == "binary" and "binary" in d.banners
    assert not win.act["save"].isEnabled()
    d.banners["binary"][1][0][1]()
    assert win.wait_idle()
    assert d.state == "ready" and not d.editable()        # shown as text, but read-only so it can't be damaged


def test_save_keeps_non_breaking_spaces_emoji_and_bom(make_window, tmp_path):
    p = tmp_path / "u.txt"
    p.write_bytes("\ufeffa\u00a0b \U0001F600\r\n".encode("utf-8"))
    win = make_window([p])
    type_text(win, "+")
    win.save_active()
    assert p.read_bytes() == "\ufeff+a\u00a0b \U0001F600\r\n".encode("utf-8")


def test_paragraph_separator_is_saved_as_a_line_break(make_window, tmp_path):
    """Known limitation (in the README): Qt's text box uses U+2029 as its own line separator, so a U+2029 in a
    file can't be told apart from a line break once loaded. It is saved as the file's line ending."""
    p = tmp_path / "ps.txt"
    p.write_bytes("a\u2029b\n".encode("utf-8"))
    win = make_window([p])
    type_text(win, "+")
    win.save_active()
    assert p.read_bytes() == b"+a\nb\n"


def test_untouched_file_is_never_rewritten(make_window, tmp_path):
    p = write(tmp_path / "keep.txt", "same\n")
    before = os.stat(p).st_mtime_ns
    win = make_window([p])
    win.save_active()
    win.save_all()
    assert os.stat(p).st_mtime_ns == before


def test_look_change_keeps_text_and_undo(make_window, tmp_path):
    p = write(tmp_path / "k.txt", "start")
    win = make_window([p])
    type_text(win, "typed ")
    win.set_appearance(font_size=12)
    pump(0.2)
    assert win.current_doc().text() == "typed start" and win.current_doc().dirty
    win._edit("undo")
    assert win.current_doc().text() == "start"


def test_closing_the_window_asks_about_unsaved_tabs(make_window, tmp_path):
    p = write(tmp_path / "q.txt", "q")
    win = make_window([p])
    type_text(win, "x")
    asked = []
    win.ask_unsaved = lambda d, done: (asked.append(d), done("cancel"))
    win.close()
    assert asked and win.isVisible()


# ---- Settings and About ---------------------------------------------------------------------------
def test_settings_sections_open(make_window):
    win = make_window()
    for key in ("general", "files", "appearance", "updates"):
        win.open_settings(key)
        pump(0.05)
        assert win.settings_panel.isVisible()
        assert key in win.settings_panel.pages


def test_update_check_is_off_by_default_and_works_on_request(make_window, monkeypatch):
    from tekpad import updates
    win = make_window()
    assert win.settings.check_updates_on_startup is False
    monkeypatch.setattr(updates, "check_latest", lambda *a, **k: updates.UpdateResult(updates.LATEST, "You have the latest version."))
    win.check_updates(manual=True)
    deadline = time.monotonic() + 5
    while "latest" not in win.update_status.lower() and time.monotonic() < deadline:
        pump(0.05)
    assert "latest" in win.update_status.lower()


def test_about_has_github_and_overseer_links(make_window, monkeypatch):
    from tekpad import URL_GITHUB, URL_OVERSEER
    win = make_window()
    opened = []
    monkeypatch.setattr(win, "open_link", opened.append)
    win.navigate("about")
    pump(0.05)
    about = win.pages["about"]
    about.gh.click()
    about.ov.click()
    assert opened == [URL_GITHUB, URL_OVERSEER]
    assert "Text Viewer" in " ".join(lb.text() for lb in about.findChildren(type(about.update_status)))


def test_closed_windows_are_really_freed(app, make_window):
    """Guards the test set-up itself: a window closed by the fixture must not linger (it slowed every later test)."""
    from conftest import flush_deletes
    from tekpad.gui.window import TekPadWindow
    win = make_window()
    win._quit_ok = True
    win.close()
    win.deleteLater()
    flush_deletes()
    assert not [w for w in QApplication.topLevelWidgets() if isinstance(w, TekPadWindow)]
