"""TekPad's main window: the glass shell with tabs, the toolbar, menus, find / replace and every file action.

All app state (open tabs, find text, settings) lives here or in each tab's Doc, never only in widgets, because a
look change rebuilds every widget (see the glass kit's GlassShell)."""
from __future__ import annotations

import os
import sys
import threading
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QGuiApplication, QKeySequence, QTextCursor, QTextDocument
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QPlainTextDocumentLayout, QTabBar, QTextEdit

from .. import APP_NAME, APP_VERSION, render, updates, writer
from .. import highlight as H
from ..reader import UTF8
from ..settings import MARKDOWN_VIEW_CHOICES, SYNTAX_LIMIT_CHOICES, ZOOM_MAX, ZOOM_MIN, Settings
from . import settings_pages
from .document import PLAIN, READY, RENDERED, SYNTAX, Doc, path_key
from .pages import TITLE_ROLES, AboutPage, EditorPage, TabClose
from .quickbar import Tool
from .theme.manager import css_color, manager
from .theme.settings_kit import PreviewText
from .theme.shell import SETTINGS, GlassShell, NavItem
from .tool_icons import tool_icon

FIND_CAP = 5000            # matches painted at once; the count says "5000+" beyond that


def asset_path(*parts: str) -> str:
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, "assets", *parts)


def human_size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} bytes"


@dataclass
class FindState:
    query: str = ""
    replacement: str = ""
    match_case: bool = False
    mode: str = "find"          # find | replace | goto
    visible: bool = False
    note: str = ""


class TekPadWindow(GlassShell):
    _update_done = Signal(object, bool)

    def __init__(self, settings: Settings | None = None, open_paths=(), restore: bool = True,
                 startup_checks: bool = True):
        icon = asset_path("icon.png")
        super().__init__(APP_NAME, APP_VERSION, glyph="grid", start_page="editor", defer_build=True,
                         logo_path=icon if os.path.isfile(icon) else None, split_prefix="Tek")
        self.settings = settings or Settings.load()
        self.docs: list[Doc] = []
        self._current: Doc | None = None
        self.find = FindState()
        self.closed_stack: list[str] = []
        self.update_status = ""
        self._untitled_n = 0
        self._quit_ok = False
        self._flash_text = ""
        self._syncing = False
        self.blank = QTextDocument(self)
        self.blank.setDocumentLayout(QPlainTextDocumentLayout(self.blank))
        self.blank_page = QTextDocument(self)
        self._make_actions()
        self.setAcceptDrops(True)
        self._flash_timer = QTimer(self, singleShot=True, interval=3500, timeout=self._clear_flash)
        self._session_timer = QTimer(self, singleShot=True, interval=600, timeout=self._write_session)
        self._watch = QTimer(self, interval=2000, timeout=self._check_disks)
        self._update_done.connect(self._on_update_result)
        self.build()
        self._place_window()
        self._startup(list(open_paths), restore)
        if self.settings.watch_files:
            self._watch.start()
        if startup_checks and self.settings.check_updates_on_startup:
            QTimer.singleShot(1500, lambda: self.check_updates(manual=False))

    # ---- glass shell hooks --------------------------------------------------------------
    def nav_items(self):
        return [NavItem("editor", "queue", "Editor", lambda: EditorPage(self)),
                NavItem(SETTINGS, "settings", "Settings", None, bottom=True),
                NavItem("about", "info", "About", lambda: AboutPage(self), bottom=True)]

    def settings_sections(self):
        return settings_pages.sections(self)

    def preview_text(self):
        return PreviewText(title="notes.md", subtitle="Syntax view, unsaved changes", chip="Syntax", button="Save")

    @property
    def page(self) -> EditorPage:
        return self.pages["editor"]

    def _teardown(self):
        self._remember_view()
        super()._teardown()

    def on_built(self):
        tb = getattr(self, "titlebar", None)
        if tb is not None and hasattr(tb.title, "first_role"):
            tb.title.first_role, tb.title.second_role = TITLE_ROLES
            tb.title._refresh()
        col = QColor(manager().theme.text)
        for key, (icon, _a) in self._tool_icons.items():
            self.act[key].setIcon(tool_icon(icon, col))
        p = self.page
        p.editor.restyle(self.settings.text_font, self.settings.text_zoom)
        p.editor.set_wrap(self.settings.word_wrap)
        p.editor.set_show_numbers(self.settings.line_numbers)
        p.browser.restyle()
        p.editor.cursorPositionChanged.connect(self._sync_status)
        p.editor.selectionChanged.connect(self._sync_actions)
        for d in self.docs:
            d.restyle()
        self._rebuild_tabs()
        self._show_current(restore=True)

    # ---- actions ----------------------------------------------------------------------
    def _make_actions(self):
        self.act: dict[str, QAction] = {}
        self._tool_icons: dict[str, tuple] = {}

        def a(key, text, slot, keys=(), tip="", icon=None):
            act = QAction(text, self)
            if keys:
                act.setShortcuts([QKeySequence(k) for k in keys])
            act.setToolTip(tip or text.replace("&", "").rstrip("…"))
            act.triggered.connect(lambda _=False: slot())
            self.addAction(act)
            self.act[key] = act
            if icon:
                self._tool_icons[key] = (icon, act)
            return act

        S = QKeySequence.StandardKey
        a("new", "New", self.new_file, ["Ctrl+N"], "New file", "new")
        a("open", "Open…", self.open_dialog, ["Ctrl+O"], "Open files", "open")
        a("save", "Save", self.save_active, ["Ctrl+S"], "Save", "save")
        a("save_as", "Save as…", self.save_as_active, ["Ctrl+Alt+S"], "Save as")
        a("save_all", "Save all", self.save_all, ["Ctrl+Shift+S"], "Save all changed tabs", "save_all")
        a("reload", "Reload from disk", self.reload_active, ["F5", "Ctrl+R"])
        a("close", "Close tab", self.close_active, ["Ctrl+W"], "Close tab", "close")
        a("close_all", "Close all tabs", self.close_all, ["Ctrl+Shift+W"], "Close all tabs", "close_all")
        a("close_others", "Close other tabs", lambda: self.close_others(self.current_doc()))
        a("reopen", "Reopen closed tab", self.reopen_closed, ["Ctrl+Shift+T"])
        a("print", "Print…", self.print_active, ["Ctrl+P"], "Print", "print")
        a("exit", "Exit", self.close)
        a("cut", "Cut", lambda: self._edit("cut"), [QKeySequence(S.Cut).toString()], "Cut", "cut")
        a("copy", "Copy", lambda: self._edit("copy"), [QKeySequence(S.Copy).toString()], "Copy", "copy")
        a("paste", "Paste", lambda: self._edit("paste"), [QKeySequence(S.Paste).toString()], "Paste", "paste")
        a("undo", "Undo", lambda: self._edit("undo"), ["Ctrl+Z"], "Undo", "undo")
        a("redo", "Redo", lambda: self._edit("redo"), ["Ctrl+Y", "Ctrl+Shift+Z"], "Redo", "redo")
        a("select_all", "Select all", lambda: self._edit("select_all"), ["Ctrl+A"])
        a("find", "Find…", self.open_find, ["Ctrl+F"], "Find", "find")
        a("replace", "Replace…", self.open_replace, ["Ctrl+H"], "Find and replace", "replace")
        a("find_next", "Find next", lambda: self.find_step(True), ["F3"])
        a("find_prev", "Find previous", lambda: self.find_step(False), ["Shift+F3"])
        a("goto", "Go to line…", self.open_goto, ["Ctrl+G"])
        a("zoom_in", "Zoom in", lambda: self.zoom(1), ["Ctrl+=", "Ctrl++"], "Zoom in", "zoom_in")
        a("zoom_out", "Zoom out", lambda: self.zoom(-1), ["Ctrl+-"], "Zoom out", "zoom_out")
        a("zoom_reset", "Reset zoom", self.zoom_reset, ["Ctrl+0"])
        a("next_tab", "Next tab", lambda: self.cycle(1), ["Ctrl+Tab", "Ctrl+PgDown"])
        a("prev_tab", "Previous tab", lambda: self.cycle(-1), ["Ctrl+Shift+Tab", "Ctrl+PgUp"])
        a("view_plain", "Plain", lambda: self.set_view(PLAIN))
        a("view_syntax", "Syntax", lambda: self.set_view(SYNTAX))
        a("view_rendered", "Rendered (Markdown)", lambda: self.set_view(RENDERED))
        a("toggle_view", "Switch Plain / Syntax", self.toggle_view, ["Ctrl+Shift+H"])
        a("toggle_rendered", "Switch Rendered", self.toggle_rendered, ["Ctrl+Shift+R"])
        a("wrap", "Wrap long lines", lambda: self.set_wrap(not self.settings.word_wrap), ["Alt+Z"])
        a("numbers", "Line numbers", lambda: self.set_line_numbers(not self.settings.line_numbers))
        a("tab_list", "All tabs", self.tab_list_menu, [], "List of all tabs")
        a("settings", "Settings", lambda: self.open_settings())
        a("about", "About TekPad", lambda: self.navigate("about"), ["F1"])

    def tool_groups(self) -> list[list[Tool]]:
        g = lambda *keys: [Tool(self.act[k], self._tool_icons[k][0]) for k in keys]  # noqa: E731
        return [g("new", "open", "save", "save_all"), g("close", "close_all"), g("print"),
                g("cut", "copy", "paste"), g("undo", "redo"), g("find", "replace"), g("zoom_in", "zoom_out")]

    # ---- menus ------------------------------------------------------------------------
    def build_menu(self, key: str) -> QMenu:
        m = QMenu(self)
        A = self.act

        def add(*keys):
            for k in keys:
                if k == "|":
                    m.addSeparator()
                else:
                    m.addAction(A[k])
        if key == "file":
            add("new", "open", "|", "save", "save_as", "save_all", "|", "reload", "print", "|", "close", "close_others",
                "close_all", "reopen", "|", "exit")
        elif key == "edit":
            add("undo", "redo", "|", "cut", "copy", "paste", "select_all", "|", "find", "replace", "find_next",
                "find_prev", "goto")
        elif key == "view":
            d = self.current_doc()
            for k, v in (("view_plain", PLAIN), ("view_syntax", SYNTAX), ("view_rendered", RENDERED)):
                A[k].setCheckable(True)
                A[k].setChecked(bool(d and d.view == v))
            A["view_rendered"].setEnabled(bool(d and d.can_render()))
            A["wrap"].setCheckable(True)
            A["wrap"].setChecked(self.settings.word_wrap)
            A["numbers"].setCheckable(True)
            A["numbers"].setChecked(self.settings.line_numbers)
            add("view_plain", "view_syntax", "view_rendered", "|", "wrap", "numbers", "|", "zoom_in", "zoom_out",
                "zoom_reset", "|", "settings", "about")
        elif key == "recent":
            files = [p for p in self.settings.recent_files if os.path.isfile(p)]
            if not files:
                none = m.addAction("No recent files")
                none.setEnabled(False)
            for p in files:
                m.addAction(p, lambda p=p: self.open_paths([p]))
            m.addSeparator()
            clear = m.addAction("Clear the list", self.clear_recent)
            clear.setEnabled(bool(self.settings.recent_files))
        return m

    def popup_menu(self, key: str, anchor):
        self._menu = self.build_menu(key)
        self._menu.popup(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def tab_list_menu(self):
        m = QMenu(self)
        for d in self.docs:
            act = m.addAction(self._tab_text(d), lambda d=d: self.select(d))
            act.setCheckable(True)
            act.setChecked(d is self._current)
        if not self.docs:
            m.addAction("No tabs open").setEnabled(False)
        self._menu = m
        b = self.page.tabs.list_btn
        m.popup(b.mapToGlobal(b.rect().bottomLeft()))
        return m

    def tab_context_menu(self, pos):
        i = self.page.tabs.bar.tabAt(pos)
        if i < 0 or i >= len(self.docs):
            return
        d = self.docs[i]
        m = QMenu(self)
        m.addAction("Save", lambda: self.save_doc(d))
        m.addAction("Save as…", lambda: self.save_doc(d, save_as=True))
        if d.path:
            m.addAction("Reload from disk", lambda: self.reload_doc(d))
            m.addAction("Copy full path", lambda: QGuiApplication.clipboard().setText(d.path))
        m.addSeparator()
        m.addAction("Close", lambda: self.close_docs([d]))
        m.addAction("Close other tabs", lambda: self.close_others(d))
        m.addAction("Close all tabs", self.close_all)
        self._menu = m
        m.popup(self.page.tabs.bar.mapToGlobal(pos))

    # ---- tabs -------------------------------------------------------------------------
    def current_doc(self) -> Doc | None:
        return self._current if self._current in self.docs else None

    def _tab_text(self, d: Doc) -> str:
        return d.title() + ("  ●" if d.dirty else "")

    def _rebuild_tabs(self):
        bar = self.page.tabs.bar
        self._syncing = True
        while bar.count():
            bar.removeTab(0)
        for d in self.docs:
            self._add_tab_widget(d)
        if self._current in self.docs:
            bar.setCurrentIndex(self.docs.index(self._current))
        self._syncing = False

    def _add_tab_widget(self, d: Doc):
        bar = self.page.tabs.bar
        i = bar.addTab(self._tab_text(d))
        bar.setTabToolTip(i, d.path or d.untitled)
        x = TabClose()
        x.clicked.connect(lambda _=False, d=d: self.close_docs([d]))
        bar.setTabButton(i, QTabBar.RightSide, x)

    def _add_doc(self, path: str | None) -> Doc:
        if path:
            view = self.settings.default_view
            if render.is_markdown_name(path) and self.settings.markdown_view != "same":
                view = self.settings.markdown_view
        else:
            self._untitled_n += 1
            view = self.settings.default_view
        d = Doc(self, path, untitled="" if path else f"Untitled {self._untitled_n}", view=view)
        d.changed.connect(lambda d=d: self._doc_changed(d))
        d.loaded.connect(lambda d=d: self._doc_loaded(d))
        d.rendered_ready.connect(lambda d=d: self._doc_rendered(d))
        self.docs.append(d)
        self._add_tab_widget(d)
        return d

    def select(self, d: Doc | None):
        if d is None or d not in self.docs:
            return
        if self.current_page != "editor":
            self.navigate("editor")
        i = self.docs.index(d)
        bar = self.page.tabs.bar
        if bar.currentIndex() != i:
            bar.setCurrentIndex(i)          # -> on_tab_changed
        elif self._current is not d:
            self.on_tab_changed(i)

    def on_tab_changed(self, i: int):
        if self._syncing or i < 0 or i >= len(self.docs):
            return
        self._remember_view()
        self._current = self.docs[i]
        self._show_current(restore=True)
        self._schedule_session()

    def cycle(self, delta: int):
        if len(self.docs) > 1:
            i = (self.docs.index(self._current) + delta) % len(self.docs) if self._current in self.docs else 0
            self.select(self.docs[i])

    # ---- showing the current tab ----------------------------------------------------------
    def _remember_view(self):
        d = self.current_doc()
        if d is None or "editor" not in self.pages:
            return
        try:
            ed = self.page.editor
            if ed.document() is d.qdoc:
                d.cursor_pos = ed.textCursor().position()
                d.scroll = (ed.verticalScrollBar().value(), ed.horizontalScrollBar().value())
            if self.page.browser.document() is d.rendered_doc:
                d.r_scroll = self.page.browser.verticalScrollBar().value()
        except RuntimeError:          # widgets already gone
            pass

    def _show_current(self, restore: bool = False):
        p = self.page
        d = self.current_doc()
        if d is None:
            p.editor.setDocument(self.blank)
            p.browser.setDocument(self.blank_page)
            p.stack.setCurrentWidget(p.empty)
        else:
            if p.editor.document() is not d.qdoc:
                p.editor.setDocument(d.qdoc)
                restore = True
            p.editor.setReadOnly(not d.editable())
            if d.view == RENDERED:
                if d.rendered_doc is not None:
                    p.browser.setDocument(d.rendered_doc)
                if d.rendered_stale:
                    d.start_render()
                p.stack.setCurrentWidget(p.browser)
            else:
                p.stack.setCurrentWidget(p.editor)
            if restore:
                c = p.editor.textCursor()
                c.setPosition(min(d.cursor_pos, max(0, d.qdoc.characterCount() - 1)))
                p.editor.setTextCursor(c)
                v, h = d.scroll
                QTimer.singleShot(0, lambda d=d, v=v, h=h: self._restore_scroll(d, v, h))
        self._sync_all()
        self._refresh_find()

    def _restore_scroll(self, d, v, h):
        if d is self.current_doc() and self.page.editor.document() is d.qdoc:
            self.page.editor.verticalScrollBar().setValue(v)
            self.page.editor.horizontalScrollBar().setValue(h)
            if d.view == RENDERED:
                self.page.browser.verticalScrollBar().setValue(d.r_scroll)

    def _doc_changed(self, d: Doc):
        if d not in self.docs or "editor" not in self.pages:
            return
        i = self.docs.index(d)
        bar = self.page.tabs.bar
        if i < bar.count():
            bar.setTabText(i, self._tab_text(d))
            bar.setTabToolTip(i, d.path or d.untitled)
        if d is self.current_doc():
            self.page.editor.setReadOnly(not d.editable())
            self._sync_all()

    def _doc_loaded(self, d: Doc):
        if d is self.current_doc():
            self._show_current(restore=True)
        self._schedule_session()

    def _doc_rendered(self, d: Doc):
        if d is self.current_doc() and d.view == RENDERED:
            b = self.page.browser
            if b.document() is not d.rendered_doc:
                b.setDocument(d.rendered_doc)
            b.verticalScrollBar().setValue(d.r_scroll)
            self._refresh_find()

    def _sync_all(self):
        self._sync_controls()
        self._sync_status()
        self._sync_actions()
        self.page.banner.show_for(self.current_doc())
        self.page.findbar.sync()
        d = self.current_doc()
        self.setWindowTitle(f"{'● ' if d and d.dirty else ''}{d.title()} — {APP_NAME}" if d else APP_NAME)

    def _sync_controls(self):
        p, d = self.page, self.current_doc()
        p.view_switch.set_current(d.view if d else self.settings.default_view)
        p.view_switch.setEnabled(d is not None and d.state == READY)
        lang = d.effective_language() if d else H.PLAIN
        i = p.lang.findText(lang if d and d.language else H.AUTO) if d else -1
        p.lang.blockSignals(True)
        p.lang.setCurrentIndex(max(0, i))
        p.lang.setToolTip(f"Detected: {d.detected}" if d else "")
        p.lang.blockSignals(False)
        p.lang.setEnabled(d is not None and d.state == READY)
        p.wrap.switch.blockSignals(True)
        p.wrap.setChecked(self.settings.word_wrap)
        p.wrap.switch.blockSignals(False)
        p.lines.switch.blockSignals(True)
        p.lines.setChecked(self.settings.line_numbers)
        p.lines.switch.blockSignals(False)

    def _sync_status(self):
        if "editor" not in self.pages:
            return
        p, d = self.page, self.current_doc()
        L = p.status.labels
        if d is None:
            p.status.path.setText(self._flash_text or "No file open")
            for lb in L.values():
                lb.setText("")
                lb.hide()
            return
        s = d.status()
        cur = p.editor.textCursor()
        vals = {
            "edited": "● Unsaved changes" if s["dirty"] else "",
            "pos": f"Ln {cur.blockNumber() + 1}, Col {cur.positionInBlock() + 1}" if s["state"] == READY else "",
            "lines": f"{s['lines']:,} lines" if s["state"] == READY else ("Loading…" if s["state"] == "loading" else ""),
            "size": human_size(s["size"]) if d.path else "",
            "encoding": s["encoding"], "newline": s["newline"] if s["newline"] not in ("none", "") else "",
            "language": s["language"], "view": {"plain": "Plain", "syntax": "Syntax", "rendered": "Rendered"}[s["view"]],
        }
        for k, lb in L.items():
            lb.setText(vals[k])
            lb.setVisible(bool(vals[k]))
        p.status.path.setText(self._flash_text or s["path"])

    def _sync_actions(self):
        d = self.current_doc()
        A = self.act
        has = d is not None
        ed_ok = has and d.editable() and d.view != RENDERED
        for k in ("close", "close_all", "print", "copy", "find", "replace", "goto", "select_all"):
            A[k].setEnabled(has)
        A["close_others"].setEnabled(len(self.docs) > 1)
        A["save"].setEnabled(has and d.editable() and (d.dirty or not d.path))
        A["save_as"].setEnabled(has and d.editable())
        A["save_all"].setEnabled(any(x.dirty for x in self.docs))
        A["reload"].setEnabled(has and bool(d.path))
        A["cut"].setEnabled(bool(ed_ok))
        A["paste"].setEnabled(bool(ed_ok))
        A["undo"].setEnabled(bool(ed_ok and d.qdoc.isUndoAvailable()))
        A["redo"].setEnabled(bool(ed_ok and d.qdoc.isRedoAvailable()))
        A["reopen"].setEnabled(bool(self.closed_stack))

    def flash(self, text: str, ms: int = 3500):
        self._flash_text = text
        self._flash_timer.start(ms)
        self._sync_status()

    def _clear_flash(self):
        self._flash_text = ""
        self._sync_status()

    # ---- opening ----------------------------------------------------------------------
    def _startup(self, paths, restore):
        if restore and self.settings.restore_session and not paths:
            tabs = [p for p in self.settings.session_tabs if os.path.isfile(p)]
            if tabs:
                self.open_paths(tabs, focus=False)
                active = next((d for d in self.docs if d.key == path_key(self.settings.session_active)), None)
                self.select(active or self.docs[0])
        if paths:
            self.open_paths(paths)

    def _ask_open_paths(self) -> list[str]:
        paths, _ = QFileDialog.getOpenFileNames(self, "Open", self.settings.last_folder or os.path.expanduser("~"))
        return paths

    def _ask_save_path(self, d: Doc) -> str:
        start = d.path or os.path.join(self.settings.last_folder or os.path.expanduser("~"), d.untitled + ".txt")
        path, _ = QFileDialog.getSaveFileName(self, "Save as", start)
        return path

    def open_dialog(self):
        paths = self._ask_open_paths()
        if paths:
            self.settings.last_folder = os.path.dirname(paths[0])
            self.open_paths(paths)

    def open_paths(self, paths, focus: bool = True):
        last = None
        for p in paths:
            if not p or os.path.isdir(p):
                continue
            p = os.path.abspath(p)
            existing = next((d for d in self.docs if d.key == path_key(p)), None)
            if existing:
                last = existing
                continue
            cur = self.current_doc()
            if cur is not None and cur.is_blank() and len(paths) >= 1:
                self._remove(cur, remember=False)
            d = self._add_doc(p)
            d.load()
            self.settings.remember_file(p)
            last = d
        if last is not None and (focus or self.current_doc() is None):
            self.select(last)
        self._save_settings()
        self._schedule_session()
        return last

    def new_file(self) -> Doc:
        d = self._add_doc(None)
        self.select(d)
        d.apply_view()
        self.page.editor.setFocus()
        return d

    def reload_active(self):
        d = self.current_doc()
        if d:
            self.reload_doc(d)

    def reload_doc(self, d: Doc):
        if not d.path:
            return
        if d.dirty:
            self.show_message("Reload and lose your changes?", f"{d.title()} has unsaved changes. Reading the file "
                              "again throws them away.", [("Cancel", "flat", None), ("Reload", "danger", d.reload)])
            return
        d.reload()

    def clear_recent(self):
        self.settings.recent_files = []
        self._save_settings()

    def open_link(self, url: str):
        QDesktopServices.openUrl(QUrl(url))

    # ---- saving -----------------------------------------------------------------------
    def save_active(self) -> bool:
        d = self.current_doc()
        return self.save_doc(d) if d else False

    def save_as_active(self) -> bool:
        d = self.current_doc()
        return self.save_doc(d, save_as=True) if d else False

    def save_doc(self, d: Doc, save_as: bool = False, encoding=None, force: bool = False, path: str = "") -> bool:
        if not d.editable():
            self.show_message("This tab can't be saved", d.edit_block_reason())
            return False
        if not (save_as or path or encoding) and d.path and not d.dirty:
            return True                                   # nothing changed: the file and its date stay as they are
        if d.info.lossy and not force:
            self.show_message("Some of this file could not be read",
                              "A few bytes were not valid text and show as \ufffd. Saving writes \ufffd in their place.",
                              [("Cancel", "flat", None),
                               ("Save anyway", "danger", lambda: self.save_doc(d, save_as, encoding, True, path))])
            return False
        target = path or (d.path if not save_as else "")
        if not target:
            if d is not self.current_doc():
                self.select(d)
            target = self._ask_save_path(d)
            if not target:
                return False
        try:
            d.save_to(target, encoding)
        except writer.CannotEncode as exc:
            self.show_message("Some characters don't fit this file's encoding",
                              f"{exc} Switch the file to UTF-8 (fits every character) and save?",
                              [("Cancel", "flat", None),
                               ("Save as UTF-8", "primary", lambda: self.save_doc(d, encoding=UTF8, force=True, path=target))])
            return False
        except writer.SaveError as exc:
            self.show_message("Couldn't save", str(exc), [("OK", "flat", None),
                                                           ("Save as…", "primary", lambda: self.save_doc(d, save_as=True))])
            return False
        self.settings.remember_file(d.path)
        self.settings.last_folder = os.path.dirname(d.path)
        self._save_settings()
        self._schedule_session()
        self._rebuild_tab_text(d)
        self.flash(f"Saved {d.path}")
        return True

    def _rebuild_tab_text(self, d):
        self._doc_changed(d)

    def save_all(self) -> bool:
        ok = True
        for d in list(self.docs):
            if d.dirty and d.editable():
                if not self.save_doc(d):
                    ok = False
                    break
        self._sync_actions()
        return ok

    # ---- closing ----------------------------------------------------------------------
    def ask_unsaved(self, d: Doc, done):
        """Save / Don't save / Cancel for one edited tab. Non-blocking: done(answer) runs when chosen."""
        self.select(d)
        self.show_message(f"Save changes to {d.title()}?",
                          "This tab has changes that are not saved yet.",
                          [("Cancel", "flat", lambda: done("cancel")), ("Don't save", "danger", lambda: done("discard")),
                           ("Save", "primary", lambda: done("save"))], on_dismiss=lambda: done("cancel"))

    def close_docs(self, docs, then=None, remove: bool = True):
        """Close tabs one by one, asking about each edited one. Cancel stops (later tabs stay open)."""
        queue = list(docs)

        def step():
            while queue:
                d = queue[0]
                if d not in self.docs:
                    queue.pop(0)
                    continue
                if d.dirty:
                    def answer(choice, d=d):
                        if choice == "cancel":
                            return
                        if choice == "save" and not self.save_doc(d):
                            return
                        queue.pop(0)
                        if remove:
                            self._remove(d)
                        step()
                    self.ask_unsaved(d, answer)
                    return
                queue.pop(0)
                if remove:
                    self._remove(d)
            if then:
                then()
        step()

    def close_active(self):
        d = self.current_doc()
        if d:
            self.close_docs([d])

    def close_all(self):
        self.close_docs(list(self.docs))

    def close_others(self, keep: Doc | None):
        self.close_docs([d for d in self.docs if d is not keep])

    def _remove(self, d: Doc, remember: bool = True):
        if d not in self.docs:
            return
        i = self.docs.index(d)
        if remember and d.path:
            self.closed_stack.append(d.path)
        p = self.page
        if p.editor.document() is d.qdoc:
            p.editor.setDocument(self.blank)
        if d.rendered_doc is not None and p.browser.document() is d.rendered_doc:
            p.browser.setDocument(self.blank_page)
        self.docs.remove(d)
        d.close()
        self._syncing = True
        p.tabs.bar.removeTab(i)
        self._syncing = False
        if self._current is d:
            self._current = None
            if self.docs:
                self._current = self.docs[min(i, len(self.docs) - 1)]
                p.tabs.bar.setCurrentIndex(self.docs.index(self._current))
        self._show_current(restore=True)
        d.deleteLater()
        self._schedule_session()

    def reopen_closed(self):
        while self.closed_stack:
            path = self.closed_stack.pop()
            if os.path.isfile(path):
                self.open_paths([path])
                return

    # ---- views ------------------------------------------------------------------------
    def set_view(self, view: str, d: Doc | None = None, force: bool = False):
        d = d or self.current_doc()
        if d is None or d.state != READY:
            return
        if view == RENDERED and not d.can_render():
            self.flash("Rendered view is for Markdown files. Set Language to Markdown to use it here.")
            self._sync_controls()
            return
        self._remember_view()
        d.view = view
        if view != PLAIN:
            d.clear_banner("big")
        d.apply_view()
        if d is self.current_doc():
            self._show_current()

    def toggle_view(self):
        d = self.current_doc()
        if d:
            self.set_view(PLAIN if d.view == SYNTAX else SYNTAX)

    def toggle_rendered(self):
        d = self.current_doc()
        if d:
            self.set_view(SYNTAX if d.view == RENDERED else RENDERED)

    def set_language(self, name: str):
        d = self.current_doc()
        if d:
            d.set_language(name)
            self._sync_all()

    def set_wrap(self, on: bool):
        self.settings.word_wrap = on
        self.page.editor.set_wrap(on)
        self._save_settings()
        self._sync_controls()

    def set_line_numbers(self, on: bool):
        self.settings.line_numbers = on
        self.page.editor.set_show_numbers(on)
        self._save_settings()
        self._sync_controls()

    def zoom(self, delta: int):
        z = max(ZOOM_MIN, min(ZOOM_MAX, self.settings.text_zoom + delta))
        if z == self.settings.text_zoom:
            return
        self.settings.text_zoom = z
        self.apply_text_font()
        self.flash(f"Text size {self.page.editor.font().pixelSize()} px")

    def zoom_reset(self):
        self.settings.text_zoom = 0
        self.apply_text_font()

    def apply_text_font(self):
        self.page.editor.restyle(self.settings.text_font, self.settings.text_zoom)
        for d in self.docs:
            if d.segs is not None:
                d.build_rendered()
        self._save_settings()

    # ---- edit commands ----------------------------------------------------------------
    def _edit(self, what: str):
        d = self.current_doc()
        if d is None:
            return
        p = self.page
        target = p.browser if d.view == RENDERED else p.editor
        if what == "copy":
            target.copy()
        elif what == "select_all":
            target.selectAll()
        elif d.view == RENDERED:
            self.flash("The Rendered view is a preview. Click Plain or Syntax to edit.")
            return
        elif what in ("cut", "paste", "undo", "redo"):
            if not d.editable():
                self.flash(d.edit_block_reason())
                return
            getattr(p.editor, what)()
        self._sync_actions()

    # ---- find, replace, go to ------------------------------------------------------------
    def _target(self):
        d = self.current_doc()
        if d is None:
            return None, None
        if d.view == RENDERED:
            return self.page.browser, d.rendered_doc or self.blank_page
        return self.page.editor, d.qdoc

    def _open_bar(self, mode: str):
        if self.current_doc() is None:
            return
        self.find.mode, self.find.visible = mode, True
        w, _ = self._target()
        sel = w.textCursor().selectedText() if w else ""
        if sel and "\u2029" not in sel and mode != "goto":
            self.find.query = sel
        fb = self.page.findbar
        fb.find_edit.blockSignals(True)
        fb.find_edit.setText(self.find.query)
        fb.find_edit.blockSignals(False)
        fb.sync()
        if mode == "goto":
            d = self.current_doc()
            fb.goto_info.setText(f"1 to {d.line_count():,}")
            fb.goto_edit.setFocus()
            fb.goto_edit.selectAll()
        else:
            fb.find_edit.setFocus()
            fb.find_edit.selectAll()
        self._refresh_find()

    def open_find(self):
        self._open_bar("find")

    def open_replace(self):
        self._open_bar("replace")

    def open_goto(self):
        self._open_bar("goto")

    def close_find(self):
        self.find.visible = False
        self.page.findbar.sync()
        self.page.editor.set_find_selections([])
        self.page.browser.setExtraSelections([])
        w, _ = self._target()
        if w:
            w.setFocus()

    def set_match_case(self, on: bool):
        self.find.match_case = on
        self._refresh_find()

    def find_typed(self, text: str):
        self.find.query = text
        self._refresh_find()
        w, _ = self._target()
        if w and text:
            c = w.textCursor()
            c.setPosition(c.selectionStart())
            w.setTextCursor(c)
            self.find_step(True, quiet=True)

    def _flags(self, forward: bool = True):
        f = QTextDocument.FindFlag(0)
        if self.find.match_case:
            f |= QTextDocument.FindCaseSensitively
        if not forward:
            f |= QTextDocument.FindBackward
        return f

    def count_matches(self) -> tuple[int, list]:
        w, doc = self._target()
        q = self.find.query
        if not q or doc is None:
            return 0, []
        found, cur = [], QTextCursor(doc)
        while len(found) <= FIND_CAP:
            cur = doc.find(q, cur, self._flags())
            if cur.isNull():
                break
            found.append(QTextCursor(cur))
        return len(found), found

    def _refresh_find(self):
        if "editor" not in self.pages:
            return
        p = self.page
        if not self.find.visible or self.find.mode == "goto":
            p.editor.set_find_selections([])
            p.browser.setExtraSelections([])
            return
        n, cursors = self.count_matches()
        t = manager().theme
        sels = []
        for c in cursors[:FIND_CAP]:
            s = QTextEdit.ExtraSelection()
            s.format.setBackground(css_color(t.warn, 0.35))
            s.cursor = c
            sels.append(s)
        d = self.current_doc()
        if d and d.view == RENDERED:
            p.browser.setExtraSelections(sels)
            p.editor.set_find_selections([])
        else:
            p.editor.set_find_selections(sels)
        if not self.find.query:
            text = ""
        elif n == 0:
            text = "No matches"
        else:
            text = f"{FIND_CAP}+ matches" if n > FIND_CAP else f"{n} match{'es' if n != 1 else ''}"
        if self.find.note and n:
            text += f" · {self.find.note}"
        p.findbar.count.setText(text)

    def find_step(self, forward: bool = True, quiet: bool = False) -> bool:
        w, doc = self._target()
        q = self.find.query
        if not w or not q:
            if not quiet and self.current_doc() is not None and not self.find.visible:
                self.open_find()
            return False
        self.find.note = ""
        found = doc.find(q, w.textCursor(), self._flags(forward))
        if found.isNull():
            start = QTextCursor(doc)
            if not forward:
                start.movePosition(QTextCursor.End)
            found = doc.find(q, start, self._flags(forward))
            if not found.isNull():
                self.find.note = "wrapped to the top" if forward else "wrapped to the end"
        if found.isNull():
            self._refresh_find()
            return False
        w.setTextCursor(found)
        w.ensureCursorVisible()
        self._refresh_find()
        return True

    def _selection_is_match(self) -> bool:
        c = self.page.editor.textCursor()
        if not c.hasSelection():
            return False
        a, b = c.selectedText(), self.find.query
        return a == b if self.find.match_case else a.casefold() == b.casefold()

    def replace_one(self) -> bool:
        d = self.current_doc()
        if not d or not d.editable() or d.view == RENDERED or not self.find.query:
            return False
        did = False
        if self._selection_is_match():
            self.page.editor.textCursor().insertText(self.find.replacement)
            did = True
        self.find_step(True, quiet=True)
        return did

    def replace_all(self) -> int:
        d = self.current_doc()
        if not d or not d.editable() or d.view == RENDERED or not self.find.query:
            return 0
        doc, q, r = d.qdoc, self.find.query, self.find.replacement
        n = 0
        edit = QTextCursor(doc)
        edit.beginEditBlock()                       # one Undo step for the whole lot
        cur = QTextCursor(doc)
        while True:
            cur = doc.find(q, cur, self._flags())
            if cur.isNull():
                break
            cur.insertText(r)
            n += 1
        edit.endEditBlock()
        self._refresh_find()
        self.flash(f"Replaced {n} match{'es' if n != 1 else ''}." if n else "Nothing to replace.")
        return n

    def goto_typed(self):
        txt = self.page.findbar.goto_edit.text().strip().replace(",", "")
        d = self.current_doc()
        if not d or not txt.isdigit():
            self.page.findbar.goto_info.setText("Type a line number")
            return
        self.goto_line(int(txt))

    def goto_line(self, n: int) -> int:
        d = self.current_doc()
        if d is None:
            return 0
        if d.view == RENDERED:
            self.set_view(SYNTAX)
        n = max(1, min(n, max(1, d.line_count())))
        b = d.qdoc.findBlockByNumber(n - 1)
        c = self.page.editor.textCursor()
        c.setPosition(b.position())
        self.page.editor.setTextCursor(c)
        self.page.editor.centerCursor()
        self.page.editor.setFocus()
        return n

    # ---- print ------------------------------------------------------------------------
    def _ask_printer(self):
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        printer = QPrinter(QPrinter.HighResolution)
        dlg = QPrintDialog(printer, self)
        dlg.setWindowTitle("Print")
        return printer if dlg.exec() == QPrintDialog.Accepted else None

    def print_active(self) -> bool:
        d = self.current_doc()
        if d is None:
            return False
        printer = self._ask_printer()
        if printer is None:
            return False
        self.print_doc(d, printer)
        return True

    def print_doc(self, d: Doc, printer):
        from .editor import text_font
        from .rendered import Styles, build_document
        if d.view == RENDERED and d.segs is not None:
            src = build_document(d.segs, Styles(self.settings.text_font, 0, paper=True))
        else:
            src = QTextDocument()
            src.setPlainText(d.text())
            f = text_font(self.settings.text_font, 0)
            f.setPointSizeF(10)
            src.setDefaultFont(f)
        src.print_(printer)
        self.flash(f"Sent {d.title()} to the printer.")

    # ---- settings and session ------------------------------------------------------------
    def update_setting(self, **changes):
        for k, v in changes.items():
            setattr(self.settings, k, v)
        self._save_settings()
        if "watch_files" in changes:
            self._watch.start() if self.settings.watch_files else self._watch.stop()
        if "text_font" in changes:
            self.apply_text_font()
        if "word_wrap" in changes:
            self.set_wrap(self.settings.word_wrap)
        if "line_numbers" in changes:
            self.set_line_numbers(self.settings.line_numbers)

    def _save_settings(self):
        try:
            self.settings.save()
        except OSError:
            pass

    def _schedule_session(self):
        self._session_timer.start()

    def _write_session(self):
        self.settings.session_tabs = [d.path for d in self.docs if d.path]
        cur = self.current_doc()
        self.settings.session_active = cur.path if cur and cur.path else ""
        self._save_settings()

    def _check_disks(self):
        for d in list(self.docs):
            d.check_disk()

    def _place_window(self):
        import re
        m = re.match(r"^(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)$", self.settings.window_geometry or "")
        if self.settings.remember_window and m:
            w, h, x, y = (int(v) for v in m.groups())
            screen = QGuiApplication.screenAt(self.geometry().center()) or QGuiApplication.primaryScreen()
            avail = screen.availableGeometry() if screen else None
            if avail is not None:
                w, h = min(w, avail.width()), min(h, avail.height())
                x = max(avail.left(), min(x, avail.right() - 200))
                y = max(avail.top(), min(y, avail.bottom() - 200))
            self.resize(max(w, self.minimumWidth()), max(h, self.minimumHeight()))
            self.move(x, y)

    def _remember_geometry(self):
        if self.settings.remember_window and not self.isMaximized():
            g = self.geometry()
            self.settings.window_geometry = f"{g.width()}x{g.height()}+{g.x()}+{g.y()}"
        self.settings.window_zoomed = self.isMaximized()

    # ---- updates ----------------------------------------------------------------------
    def check_updates(self, manual: bool = True):
        self._set_update_status("Checking GitHub for a newer TekPad…")

        def work():
            res = updates.check_latest()
            self._update_done.emit(res, manual)
        threading.Thread(target=work, daemon=True).start()

    def _on_update_result(self, res, manual: bool):
        self._set_update_status(res.message)
        if res.update_available:
            self.show_toast("A newer TekPad is out", res.message,
                            [("Later", "flat", None), ("Open the release page", "primary", lambda: self.open_link(res.url))])

    def _set_update_status(self, text: str):
        self.update_status = text
        about = self.pages.get("about")
        if about is not None:
            about.update_status.setText(text)
        lb = getattr(self, "w_update_status", None)
        try:
            if lb is not None:
                lb.setText(text)
        except RuntimeError:
            pass

    # ---- drag and drop, events --------------------------------------------------------------
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and any(u.isLocalFile() for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.open_paths(paths)
            e.acceptProposedAction()

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.MouseButtonRelease and isinstance(obj, QTabBar) and ev.button() == Qt.MiddleButton:
            i = obj.tabAt(ev.position().toPoint())
            if 0 <= i < len(self.docs):
                self.close_docs([self.docs[i]])
                return True
        return super().eventFilter(obj, ev)

    def closeEvent(self, event):
        dirty = [d for d in self.docs if d.dirty]
        if dirty and not self._quit_ok:
            event.ignore()
            self.close_docs(dirty, then=self._quit, remove=False)
            return
        self._remember_view()
        self._remember_geometry()
        self._session_timer.stop()
        self._write_session()
        self._watch.stop()
        for d in self.docs:
            d.close()
        super().closeEvent(event)

    def _quit(self):
        self._quit_ok = True
        QTimer.singleShot(0, self.close)

    # ---- for tests ----------------------------------------------------------------------
    def wait_idle(self, timeout: float = 20.0) -> bool:
        import time
        end = time.monotonic() + timeout
        app = QApplication.instance()
        while time.monotonic() < end:
            app.processEvents()
            if not any(d.busy() for d in self.docs):
                app.processEvents()
                return True
            time.sleep(0.005)
        return False
