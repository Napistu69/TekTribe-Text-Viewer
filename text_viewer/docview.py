"""One open file (or a new, unsaved one): a text area with line numbers, a notice bar, colouring and find.

It reads on a helper thread, fills the text area in small slices so the window stays responsive for big files,
and colours the text in the background. Plain and Syntax are the same text area (Syntax only switches the colour
tags on), so you type in either and it is one document with one undo history. After a pause in typing the colours
are redone a slice at a time, replacing the old ones as they go (no flash of uncoloured text). Rendered is a read-only
preview that also catches up after the pause. The file on disk only changes when you Save (see writer.py).
"""
from __future__ import annotations

import bisect
import os
import re
import threading
import time
import tkinter as tk
from tkinter import ttk

from . import gcguard
from . import highlight as H
from . import reader
from . import render
from . import theme as T
from . import writer
from .reader import MB, LoadedText, ViewerError
from .scaling import hair, px

INSERT_CHUNK = 300_000          # characters per slice while filling the text area
HL_BUDGET = 0.022               # seconds of colouring work per slice
FIND_CAP = 10_000
FIND_SECONDS = 0.25
BLOCK_LINES = 4000
_ASTRAL = re.compile("[\U00010000-\U0010ffff]")
LOADING, READY, BINARY, ERROR = "loading", "ready", "binary", "error"
PREVIEW_MS = 300                # the previews catch up this long after the last edit
# Runs inside Tk after every command on the text area; only edits (insert / delete / replace) reach Python.
_EDIT_TRACE = ("proc ::tv_edit_trace {cb cmd args} "
               "{ switch -- [lindex $cmd 1] { insert - delete - replace { uplevel #0 $cb } } }")


def path_key(path: str) -> str:
    """Identity of a file for 'is it already open?' checks."""
    if not path:
        return ""
    try:
        return os.path.normcase(os.path.realpath(os.path.abspath(path)))
    except OSError:
        return os.path.normcase(os.path.abspath(path))


class DocView(tk.Frame):
    _untitled_count = 0

    def __init__(self, parent, app, path: str | None):
        super().__init__(parent, bg=T.VOID_PANEL)
        self.app = app
        self.path = os.path.abspath(path) if path else ""      # "" = a new file that has not been saved yet
        self.untitled = ""
        if not self.path:
            DocView._untitled_count += 1
            n = DocView._untitled_count
            self.untitled = "Untitled" if n == 1 else f"Untitled {n}"
        self.key = path_key(path) if path else f"<{self.untitled}>"
        self.state = LOADING
        self.info: LoadedText | None = None
        self.error_text = ""
        self.language = H.AUTO
        self.syntax_on = app.settings.default_view == "syntax"
        self.rendered = False                   # Rendered view (Markdown shown as a formatted page)
        md = app.settings.markdown_view
        if md != "same" and render.is_markdown_name(self.path):
            self.rendered, self.syntax_on = md == "rendered", md == "syntax"
        if not self.path:                       # a new file starts where you can type
            self.rendered = self.syntax_on = False
        self.detected = H.PLAIN
        self.wrap = bool(app.settings.word_wrap)
        self.stamp: tuple | None = None
        self.progress = ""                      # short text for the status bar: "Loading 40%", "Colouring 12%"
        self.big_plain = False                  # opened in plain view because it is over the colour size limit
        self.closed = False
        self._afters: dict = {}
        self._job: dict | None = None
        self._src: str | None = None            # text being inserted / coloured, dropped afterwards
        self._li: H.LineIndex | None = None
        self._hl_gen = None
        self._hl_done = False
        self._hl_total = 1
        self._hl_last_paint = 0.0
        self._find_pos = "1.0"
        self._find_starts: list = []
        self._gutter_job = None
        self._changed_stamp: tuple | None = None
        self._missing_noted = False
        self._force_text = False
        self._xrange = (0.0, 1.0)
        self._r_busy = False                    # the Rendered page is still being built
        self._r_done = False                    # the Rendered page holds the whole file
        self._r_gen = 0
        self._r_iter = None
        self._r_blocks: dict = {}               # block style key -> tag name
        self._r_links: dict = {}                # line -> [(start col, end col, url)] for clickable links
        self._r_last_paint = 0.0
        self._r_frac = 0.0                      # where to scroll to once the page is built
        self._ends_nl = False                   # the file ended with a line break (kept out of the text area, saved back)
        self._chars = 0
        self._dirty_shown = False               # what the tab and title last showed (see the dirty property)
        self._tracking = False                  # edits are being watched (off while the file is being read in)
        self._edited = False                    # changed since it was read (line count etc. come from the text area)
        self._preview_stale = False             # an edit has not reached the Syntax / Rendered previews yet
        self._hl_tags_stale = False             # colour tags belong to older text: clear them before colouring again
        self._hl_replace = False                # this colouring run replaces older colours as it goes
        self._hl_cleared = 0                    # ... and has replaced them up to this character
        self._lossy_ok = False                  # you agreed once to save a file whose unreadable bytes became \ufffd
        self._build()
        self.restyle()

    # ------------------------------------------------------------------ widgets
    def _build(self):
        self.banner_frame = tk.Frame(self, bg=T.VOID_RAISED)
        self.body = tk.Frame(self, bg=T.VOID_PANEL)
        self.body.pack(side="top", fill="both", expand=True)
        self.gutter = tk.Canvas(self.body, width=px(40), highlightthickness=0, bd=0, bg=T.VOID)
        self.vsb = ttk.Scrollbar(self.body, orient="vertical", command=self._yview)
        self.hsb = ttk.Scrollbar(self.body, orient="horizontal")
        self.text = tk.Text(self.body, wrap="word" if self.wrap else "none", undo=False, state="disabled",
                            maxundo=-1, autoseparators=True,
                            borderwidth=0, highlightthickness=0, padx=px(8), pady=px(4), cursor="xterm",
                            exportselection=False, takefocus=True, font=self.app.f_text,
                            yscrollcommand=lambda a, b: self._on_yscroll(a, b, self.text),
                            xscrollcommand=lambda a, b: self._on_xscroll(a, b, self.text))
        self.hsb.configure(command=self.text.xview)
        self.rtext = tk.Text(self.body, wrap="word", undo=False, state="disabled", borderwidth=0, highlightthickness=0,
                             padx=px(28), pady=px(14), cursor="arrow", exportselection=False, takefocus=True,
                             font=self.app.r_fonts["body"], spacing2=px(2),
                             yscrollcommand=lambda a, b: self._on_yscroll(a, b, self.rtext),
                             xscrollcommand=lambda a, b: self._on_xscroll(a, b, self.rtext))
        self.panel = tk.Frame(self.body, bg=T.VOID_PANEL)           # shown instead of the text for binary / error
        self.vsb.pack(side="right", fill="y")
        self.hsb.pack(side="bottom", fill="x")
        self.gutter.pack(side="left", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        for tag in H.TAG_NAMES:
            self.text.tag_configure(H.SYN_PREFIX + tag)
        for name in ("find_all", "find_cur", "goto", "sel"):
            self.text.tag_configure(name)
        for name in ("find_all", "goto", "find_cur", "sel"):
            self.text.tag_raise(name)
        self._build_rendered_tags()
        t = self.text
        t.bind("<Button-1>", self._click, add="+")
        t.bind("<ButtonRelease-1>", lambda e: self._notify(), add="+")
        t.bind("<KeyRelease>", lambda e: self._notify(), add="+")
        t.bind("<Control-a>", self._select_all)
        t.bind("<Control-A>", self._select_all)
        for seq in ("<Control-z>",):
            t.bind(seq, lambda e: self.undo() or "break")
        for seq in ("<Control-y>", "<Control-Z>", "<Control-Shift-Z>", "<Control-Shift-z>"):
            t.bind(seq, lambda e: self.redo() or "break")
        t.bind("<<Undo>>", lambda e: self.undo() or "break")
        t.bind("<<Redo>>", lambda e: self.redo() or "break")
        t.bind("<<Modified>>", lambda e: self._on_modified())
        t.bind("<Key>", self._key_in_preview, add="+")
        if not self.tk.call("info", "procs", "::tv_edit_trace"):
            self.tk.eval(_EDIT_TRACE)
        self.tk.call("trace", "add", "execution", str(t), "leave", ("::tv_edit_trace", self.register(self._on_edit)))
        t.bind("<Configure>", lambda e: self.schedule_gutter())
        for seq, d in (("<Control-MouseWheel>", None), ("<Control-Button-4>", 1), ("<Control-Button-5>", -1)):
            t.bind(seq, lambda e, d=d: self._zoom_wheel(e, d))
            self.rtext.bind(seq, lambda e, d=d: self._zoom_wheel(e, d))
        r = self.rtext
        r.bind("<Button-1>", self._click, add="+")
        r.bind("<Key>", self._key_in_preview, add="+")
        r.bind("<Control-a>", self._select_all)
        r.bind("<Control-A>", self._select_all)
        r.bind("<Configure>", lambda e: self._r_resized(), add="+")

    def restyle(self):
        """Apply the current theme and fonts. Safe to call any time (settings changes, theme switch)."""
        p = T.active()
        self.configure(bg=T.VOID_PANEL)
        self.body.configure(bg=T.VOID_PANEL)
        self.panel.configure(bg=T.VOID_PANEL)
        self.text.configure(bg=T.VOID_PANEL, fg=T.TEXT, insertbackground=T.CYAN, selectbackground=T.TEAL_DIM,
                            selectforeground=T.ICE, inactiveselectbackground=T.TEAL_DIM, font=self.app.f_text,
                            padx=px(8), pady=px(4))
        self.gutter.configure(bg=T.VOID)
        self._style_rendered()
        self.text.tag_configure("find_all", background=T.mix(T.AMBER, T.VOID_PANEL, 0.62))
        self.text.tag_configure("find_cur", background=T.GOLD, foreground=T.TEXT_ON_GOLD)
        self.text.tag_configure("goto", background=T.TEAL_DIM)
        self.text.tag_configure("sel", background=T.TEAL_DIM, foreground=T.ICE)
        self._apply_syntax_tags()
        self.banner_frame.configure(bg=T.VOID_RAISED)
        self._relayout()
        self._paint_banner()
        self._paint_panel()
        self.schedule_gutter(immediate=True)

    def _apply_syntax_tags(self):
        cols = H.syntax_colours(T.active(), T.VOID_PANEL)
        for tag in H.TAG_NAMES:
            on = self.syntax_on
            self.text.tag_configure(H.SYN_PREFIX + tag, foreground=cols[tag] if on else "")
        code_cols = H.syntax_colours(T.active(), T.VOID_RAISED)          # fenced code sits on a shaded box
        for tag in H.TAG_NAMES:
            self.rtext.tag_configure(H.SYN_PREFIX + tag, foreground=code_cols[tag])

    def _relayout(self):
        """Show the right parts: text + gutter + scrollbars, or the notice panel."""
        if self.state in (BINARY, ERROR):
            self.gutter.pack_forget()
            self.text.pack_forget()
            self.rtext.pack_forget()
            self.vsb.pack_forget()
            self.hsb.pack_forget()
            self.panel.pack(fill="both", expand=True)
            return
        self.panel.pack_forget()
        self.vsb.pack_forget()
        self.hsb.pack_forget()
        self.gutter.pack_forget()
        self.text.pack_forget()
        self.rtext.pack_forget()
        self.vsb.pack(side="right", fill="y")
        self.hsb.configure(command=self.shown.xview)
        try:
            self._xrange = tuple(float(v) for v in self.shown.xview())     # the widget on show, not the one just hidden
        except (tk.TclError, ValueError):
            self._xrange = (0.0, 1.0)
        if self.is_rendered():
            self.gutter.delete("all")
            self.rtext.pack(side="left", fill="both", expand=True)       # no line numbers on a formatted page
        else:
            if self.app.settings.line_numbers:
                self.gutter.pack(side="left", fill="y")
            self.text.pack(side="left", fill="both", expand=True)
        self._place_hsb()

    def _place_hsb(self):
        """The sideways scrollbar shows only when lines are wider than the window (and wrap is off)."""
        if getattr(self, "_placing_hsb", False):
            return
        try:
            self._xrange = tuple(float(v) for v in self.shown.xview())     # ask the widget, not the last message
        except (tk.TclError, ValueError):
            pass
        need = (self.is_rendered() or not self.wrap) and self._xrange[1] - self._xrange[0] < 0.999
        mapped = bool(self.hsb.winfo_manager())
        if need == mapped:
            return
        self._placing_hsb = True
        try:
            if need:
                anchor = self.gutter if self.gutter.winfo_manager() else self.shown
                self.hsb.pack(side="bottom", fill="x", before=anchor)
            else:
                self.hsb.pack_forget()
        finally:
            self._placing_hsb = False

    # ------------------------------------------------------------------ banner and panel
    def banner(self, text: str, buttons=(), warn=False, key: str = ""):
        self._banner = (text, tuple(buttons), warn, key)
        self._paint_banner()

    def clear_banner(self, key: str | None = None):
        cur = getattr(self, "_banner", None)
        if cur and (key is None or cur[3] == key):
            self._banner = None
            self._paint_banner()

    def _paint_banner(self):
        for w in self.banner_frame.winfo_children():
            w.destroy()
        cur = getattr(self, "_banner", None)
        if not cur:
            self.banner_frame.pack_forget()
            return
        from .widgets import FlatButton
        text, buttons, warn, _key = cur
        bg, fg = (T.PILL_WARN_BG, T.PILL_WARN_FG) if warn else (T.VOID_RAISED, T.TEXT)
        self.banner_frame.configure(bg=bg, highlightthickness=hair(), highlightbackground=T.VOID_LINE)
        tk.Label(self.banner_frame, text=text, bg=bg, fg=fg, font=self.app.f_small, anchor="w", justify="left",
                 wraplength=px(900)).pack(side="left", padx=px(12), pady=px(6))
        FlatButton(self.banner_frame, "✕", lambda: self.clear_banner(), kind="bare", font=self.app.f_small, padx=8,
                   pady=2).pack(side="right", padx=px(6))
        for label, cmd in reversed(buttons):
            FlatButton(self.banner_frame, label, cmd, font=self.app.f_small, padx=10, pady=3).pack(
                side="right", padx=(0, px(6)))
        self.banner_frame.pack(side="top", fill="x", before=self.body)

    def _paint_panel(self):
        for w in self.panel.winfo_children():
            w.destroy()
        if self.state not in (BINARY, ERROR):
            return
        from .widgets import FlatButton
        box = tk.Frame(self.panel, bg=T.VOID_PANEL)
        box.place(relx=0.5, rely=0.4, anchor="center")
        name = os.path.basename(self.path)
        if self.state == BINARY:
            title = "This doesn't look like a text file"
            msg = (f"“{name}” looks like {self.info.binary_kind}. Showing it as text would just be noise, "
                   "so it was not opened.\nNothing was changed.")
        else:
            title = "Couldn't open this file"
            msg = self.error_text
        tk.Label(box, text=title, bg=T.VOID_PANEL, fg=T.GOLD, font=self.app.f_title).pack(pady=(0, px(8)))
        tk.Label(box, text=msg, bg=T.VOID_PANEL, fg=T.TEXT, font=self.app.f_body, wraplength=px(560),
                 justify="center").pack()
        row = tk.Frame(box, bg=T.VOID_PANEL)
        row.pack(pady=px(14))
        if self.state == BINARY:
            FlatButton(row, "Show as text anyway", self.show_binary_as_text, kind="secondary",
                       font=self.app.f_btn).pack(side="left", padx=px(6))
        else:
            FlatButton(row, "Try again", self.reload, kind="primary", font=self.app.f_btn).pack(side="left", padx=px(6))

    # ------------------------------------------------------------------ loading
    def load(self, force_text: bool = False):
        """Read the file on a helper thread, then fill the text area in slices."""
        self._force_text = force_text
        self.state = LOADING
        self.progress = "Loading…"
        self._stop_editing()
        self._cancel_hl()
        self._reset_render()
        self._set_text("")
        self._relayout()
        self._paint_panel()
        if not self.path:                               # a new file: nothing to read
            self.info = LoadedText(path="", newline="none")
            self.detected = H.PLAIN
            self._ends_nl, self._chars, self._body = False, 0, ""
            self._later("insert", 1, self._finish_load)
            return
        job = self._job = {"done": False, "info": None, "error": None}
        limit = reader.MAX_LOAD_BYTES

        def work():
            with gcguard.paused():                         # no cycle collection on this thread (see gcguard.py)
                try:
                    job["info"] = reader.load_file(self.path, limit, force_text=force_text)
                except ViewerError as exc:
                    job["error"] = str(exc)
                except Exception as exc:                   # never let a helper thread die silently
                    job["error"] = f"Something unexpected went wrong while reading the file ({exc.__class__.__name__})."
            job["done"] = True

        threading.Thread(target=work, daemon=True).start()
        self._later("poll", 15, lambda: self._poll_load(job))
        self._notify()

    def _poll_load(self, job):
        if self.closed or job is not self._job:
            return
        if not job["done"]:
            self._later("poll", 20, lambda: self._poll_load(job))
            return
        if job["error"]:
            self.state, self.error_text, self.progress = ERROR, job["error"], ""
            self.info = None
            self._relayout()
            self._paint_panel()
            self._notify()
            return
        info: LoadedText = job["info"]
        self.info = info
        self.stamp = info.stamp
        self._changed_stamp = None
        self._missing_noted = False
        if info.binary:
            self.state, self.progress = BINARY, ""
            self._relayout()
            self._paint_panel()
            self._notify()
            return
        self.detected = H.detect_language(self.path, info.text[:4096])
        self._ends_nl = info.text.endswith("\n")
        self._chars = len(info.text)
        self._src = info.text
        self._insert_pos = 0
        self._body = info.text[:-1] if self._ends_nl else info.text
        info.text = ""                              # the text now lives in the widget; don't keep a second copy
        self._set_text("")
        self._relayout()
        self._paint_panel()
        self._insert_slice()

    def _set_text(self, s: str):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        if s:
            self.text.insert("1.0", s)
        self.text.configure(state="disabled")
        self._find_pos = "1.0"
        self.text.tag_remove("find_all", "1.0", "end")
        self.text.tag_remove("find_cur", "1.0", "end")

    def _insert_slice(self):
        if self.closed:
            return
        body, pos = self._body, self._insert_pos
        end = min(len(body), pos + INSERT_CHUNK)
        if end < len(body):
            nl = body.find("\n", end)
            end = len(body) if nl == -1 else nl + 1
        self.text.configure(state="normal")
        self.text.insert("end", body[pos:end])
        self.text.configure(state="disabled")
        self._insert_pos = end
        if end < len(body):
            self.progress = f"Loading {end * 100 // max(1, len(body))}%"
            self._notify(light=True)
            self._later("insert", 1, self._insert_slice)
            return
        self._body = ""
        # Never finish in the same turn as the last insert: that pair was one long hitch on Windows.
        self._later("insert", 1, self._finish_load)

    def _finish_load(self):
        self.state = READY
        self.progress = ""
        info = self.info
        self.text.mark_set("insert", "1.0")
        self._start_editing()
        for note in info.notes:
            self.banner(note, warn=True, key="note")
        limit = self.app.settings.syntax_limit_mb * MB
        self.big_plain = self._chars > limit
        if self.rendered and self._chars > render.MAX_CHARS:
            self.rendered = False
            self.banner(f"This file is too big to show as a page (over {render.MAX_CHARS // MB} MB), so it opened in "
                        "plain view.", warn=True, key="render")
        if self.big_plain and (self.syntax_on or self.rendered) and not self._force_text:
            wanted_render = self.rendered
            self.syntax_on = self.rendered = False
            mb = self._chars / MB
            buttons = [("Colour it anyway", lambda: self.set_syntax(True))]
            if self.can_render():
                buttons.append(("Render it anyway", self.set_rendered))
            self.banner(f"Big file ({mb:.0f} MB): opened in plain view so it stays quick. Click Syntax"
                        f"{' or Rendered' if self.can_render() else ''} to colour it anyway (this can take a while).",
                        buttons=buttons, key="big")
        self._apply_syntax_tags()
        self._relayout()
        self.schedule_gutter(immediate=True)
        if self.syntax_on:
            self._start_highlight()
        else:
            self._release_source()
        if self.rendered:
            self._start_render()
        # Status, tabs and "file is ready" (session remember) get their own turn. After a large
        # insert they were costing ~0.5s on Windows, on top of the insert itself.
        self._later("insert", 0, self._announce_ready)   # after_idle: next event, still this update() for wait_idle

    def _announce_ready(self):
        if self.closed or self.state != READY:
            return
        self._notify()
        self.app.on_doc_ready(self)

    def reload(self):
        """Read the file again, keeping the scroll position (or following the end if you were at the end).
        With unsaved changes it asks first, since reading the file again throws them away."""
        if not self.path:
            return
        if self.dirty and not self.app.confirm_discard(self):
            return
        frac = self.text.yview()
        at_end = frac[1] >= 0.999 and frac[0] > 0
        insert = self.text.index("insert")
        self.clear_banner()
        self._changed_stamp = None
        self.load(force_text=self._force_text)
        self._restore = (frac[0], at_end, insert)
        self._later("restore", 10, self._restore_when_ready)

    def _restore_when_ready(self):
        if self.closed:
            return
        if self.state in (LOADING,):
            self._later("restore", 30, self._restore_when_ready)
            return
        frac, at_end, insert = self._restore
        if self.state == READY:
            if at_end:
                self.text.see("end")
                self.text.yview_moveto(1.0)
            else:
                self.text.yview_moveto(frac)
                try:
                    self.text.mark_set("insert", insert)
                except tk.TclError:
                    pass

    def show_binary_as_text(self):
        self.load(force_text=True)

    # ------------------------------------------------------------------ colouring
    def effective_language(self) -> str:
        return self.detected if self.language == H.AUTO else self.language

    def set_syntax(self, on: bool):
        """The Plain / Syntax buttons. Both leave the Rendered view."""
        if self.state != READY and self.state != LOADING:
            self.syntax_on = on
            return
        self._flush_previews()
        self._leave_rendered()
        self.syntax_on = on
        self.clear_banner("big")
        self._apply_syntax_tags()
        if on:
            self._start_highlight()
        else:
            self._pause_hl()
        self._sync_edit_state()
        self._notify()

    def set_language(self, name: str):
        self.language = name or H.AUTO
        if self.rendered and not self.can_render():             # not Markdown any more: fall back to colours
            self._leave_rendered()
            self.syntax_on = True
            self._apply_syntax_tags()
        if self.state == READY:
            self._reset_highlight()
            if self.syntax_on:
                self._start_highlight()
        self._notify()

    def _reset_highlight(self):
        self._cancel_hl()
        for tag in H.TAG_NAMES:
            self.text.tag_remove(H.SYN_PREFIX + tag, "1.0", "end")

    def _cancel_hl(self):
        self._cancel("hl")
        self._hl_gen = None
        self._hl_done = False
        self._li = None

    def _pause_hl(self):
        self._cancel("hl")
        if self._hl_gen is not None:
            self.progress = ""

    def _release_source(self):
        if self._hl_gen is None:
            self._src = None
            self._li = None

    def _start_highlight(self):
        if self._hl_done or self.state != READY:
            return
        if self._hl_gen is not None:                    # paused earlier: carry on
            self._later("hl", 1, self._hl_tick)
            return
        lexer = H.lexer_for_language(self.effective_language())
        if lexer is None:
            if self._hl_tags_stale:                     # e.g. saved under a name with no colours: drop the old ones
                self._reset_highlight()
            self._hl_tags_stale = False
            self._hl_done = True
            self._src = None
            return
        self._hl_replace = self._hl_tags_stale          # edited: swap old colours for new ones slice by slice
        self._hl_tags_stale = False
        self._hl_cleared = 0
        if self._src is None:
            src = self.text.get("1.0", "end-1c")
        else:
            src = self._src[:-1] if self._ends_nl else self._src
        self._src = src
        self._li = H.LineIndex(src)
        self._hl_total = max(1, len(src))
        self._hl_gen = H.iter_tag_ranges(src, lexer)
        self._hl_last_paint = 0.0
        self._later("hl", 1, self._hl_tick)

    def _hl_tick(self):
        if self.closed or self._hl_gen is None or not self.syntax_on:
            return
        t0 = time.perf_counter()
        batch: dict[str, list] = {}
        at = self._li.at
        last_end = 0
        finished = False
        n = 0
        try:
            while True:
                try:
                    tag, s, e = next(self._hl_gen)
                except StopIteration:
                    finished = True
                    break
                except Exception:                       # a lexer bug must never break the viewer
                    finished = True
                    break
                batch.setdefault(H.SYN_PREFIX + tag, []).extend((at(s), at(e)))
                last_end = e
                n += 1
                if n % 64 == 0 and time.perf_counter() - t0 > HL_BUDGET:
                    break
        finally:
            if self._hl_replace:           # drop the old colours over the stretch just redone
                upto = "end" if finished else at(last_end)
                if finished or last_end > self._hl_cleared:
                    start = at(self._hl_cleared)
                    for tag in H.TAG_NAMES:
                        self.text.tag_remove(H.SYN_PREFIX + tag, start, upto)
                    self._hl_cleared = last_end
            for name, idx in batch.items():
                for i in range(0, len(idx), 4000):
                    self.text.tag_add(name, *idx[i:i + 4000])
        if finished:
            self._hl_gen, self._hl_done, self._li, self._src = None, True, None, None
            self.progress = ""
            self._notify()
            return
        now = time.perf_counter()
        if now - self._hl_last_paint > 0.3:
            self.progress = f"Colouring {min(99, last_end * 100 // self._hl_total)}%"
            self._hl_last_paint = now
            self._notify(light=True)
        self._later("hl", 6, self._hl_tick)

    def highlight_idle(self) -> bool:
        """True when loading and colouring have both finished (or colouring is off). For tests and screenshots."""
        return self.state != LOADING and (self._hl_gen is None or not self.syntax_on)

    # ------------------------------------------------------------------ Rendered view (Markdown as a formatted page)
    def can_render(self) -> bool:
        """Rendered is for Markdown: .md / .markdown / .mdown, or any file you set the language of to Markdown."""
        if self.language == H.AUTO:
            return render.is_markdown_name(self.path)
        return self.language == "Markdown"

    def is_rendered(self) -> bool:
        """True while the formatted page (not the source text) is what the tab shows."""
        return self.rendered and self.state == READY

    @property
    def shown(self) -> tk.Text:
        """The text widget you are looking at: the source text, or the formatted page."""
        return self.rtext if self.is_rendered() else self.text

    def view_name(self) -> str:
        return "rendered" if self.rendered else ("syntax" if self.syntax_on else "plain")

    def set_rendered(self) -> bool:
        """Switch this tab to the formatted page. False (and nothing changes) if the file is not Markdown."""
        if not self.can_render():
            return False
        if self.rendered:
            return True
        self._flush_previews()
        if self.state == READY and self._chars > render.MAX_CHARS:
            self.banner(f"This file is too big to show as a page (over {render.MAX_CHARS // MB} MB). Plain and Syntax "
                        "views still work.", warn=True, key="render")
            return False
        frac = self.shown.yview()[0] if self.state == READY else 0.0
        self._flush_previews()
        self.rendered = True
        self.clear_banner("big")
        self.clear_find()
        if self.state == READY:
            self._r_frac = frac
            self._relayout()
            self._start_render()
            self.shown.focus_set()
        self._sync_edit_state()
        self._notify()
        return True

    def _leave_rendered(self):
        if not self.rendered:
            return
        frac = self.rtext.yview()[0] if self.state == READY else 0.0
        self._cancel_render()
        self.rendered = False
        self.clear_find()
        if self.state == READY:
            self._relayout()
            self.schedule_gutter(immediate=True)
            self.text.update_idletasks()
            self.text.yview_moveto(frac)
        self._sync_edit_state()

    def render_idle(self) -> bool:
        """True when the formatted page is complete (or not wanted). For tests and screenshots."""
        return not self._r_busy

    def _cancel_render(self):
        self._r_gen += 1
        self._cancel("render")
        self._r_iter = None
        self._r_busy = False

    def _reset_render(self):
        """Forget the formatted page (the file is being read again)."""
        self._cancel_render()
        self._r_done = False
        self._r_links = {}
        self.rtext.configure(state="normal")
        self.rtext.delete("1.0", "end")
        self.rtext.configure(state="disabled")

    def _start_render(self):
        """Parse the Markdown on a helper thread, then fill the page in small slices so the window stays alive."""
        if self.state != READY or not self.rendered or self._r_busy:
            return
        if self._r_done:
            self._finish_render(first=False)
            return
        self._cancel_render()
        gen = self._r_gen
        self._r_busy = True
        self._r_links = {}
        self.rtext.configure(state="normal")
        self.rtext.delete("1.0", "end")
        self.rtext.configure(state="disabled")
        source = self.text.get("1.0", "end-1c")
        job = {"done": False, "tokens": None, "error": ""}

        def work():
            try:
                job["tokens"] = render.parse(source)
            except BaseException as exc:                       # RecursionError etc.: never kill the helper silently
                job["error"] = exc.__class__.__name__
            job["done"] = True

        threading.Thread(target=work, daemon=True).start()
        self.progress = "Rendering…"
        self._later("render", 10, lambda: self._poll_render(job, gen))

    def _poll_render(self, job, gen):
        if self.closed or gen != self._r_gen:
            return
        if not job["done"]:
            self._later("render", 15, lambda: self._poll_render(job, gen))
            return
        if job["error"]:
            self._r_busy = False
            self.progress = ""
            self.rendered = False
            self.syntax_on = True
            self.banner("This file could not be shown as a formatted page, so the source is shown with colours "
                        f"instead ({job['error']}).", warn=True, key="render")
            self._apply_syntax_tags()
            self._relayout()
            self.schedule_gutter(immediate=True)
            self._start_highlight()
            self._notify()
            return
        self._r_iter = render.segments(job["tokens"])
        job["tokens"] = None
        self._render_tick(gen)

    def _render_tick(self, gen):
        if self.closed or gen != self._r_gen or self._r_iter is None:
            return
        t0 = time.perf_counter()
        r = self.rtext
        r.configure(state="normal")
        try:
            while True:
                try:
                    batch = next(self._r_iter)
                except StopIteration:
                    self._r_iter = None
                    break
                self._insert_segments(batch)
                if time.perf_counter() - t0 > HL_BUDGET:
                    break
        finally:
            r.configure(state="disabled")
        if self._r_iter is None:
            self._r_busy, self._r_done = False, True
            self.progress = ""
            self._finish_render(first=True)
            return
        now = time.perf_counter()
        if now - self._r_last_paint > 0.3:
            self.progress = f"Rendering {min(99, int(self._r_iter.fraction * 100))}%"
            self._r_last_paint = now
            self._notify(light=True)
        self._later("render", 4, lambda: self._render_tick(gen))

    def _insert_segments(self, batch):
        r = self.rtext
        for seg in batch:
            tags = (self._block_tag(seg.block),) + seg.inline
            if seg.url:
                start = r.index("end-1c")
                r.insert("end", seg.text, tags)
                end = r.index("end-1c")
                line, c0 = (int(x) for x in start.split("."))
                eline, c1 = (int(x) for x in end.split("."))
                if eline == line:
                    self._r_links.setdefault(line, []).append((c0, c1, seg.url))
            else:
                r.insert("end", seg.text, tags)

    def _finish_render(self, first: bool):
        self.rtext.update_idletasks()
        self.rtext.yview_moveto(self._r_frac)
        self._r_frac = 0.0
        self._place_hsb()
        self._notify()
        self.app.on_view_ready(self)

    # tag names: one per kind of paragraph, e.g. rb_h2_0_0 (heading 2, no quote, no list) or rb_li_0_1
    def _block_tag(self, key: tuple) -> str:
        name = self._r_blocks.get(key)
        if name is None:
            name = "rb_%s_%d_%d" % key
            self._r_blocks[key] = name
            self.rtext.tag_configure(name)
            self.rtext.tag_lower(name)                  # inline styles, colours, find and selection stay above
            self._style_block(name, key)
        return name

    def _build_rendered_tags(self):
        r = self.rtext
        for name in ("r_b", "r_i", "r_bi", "r_s", "r_img", "r_html", "r_task", "r_thead", "r_tborder", "r_c",
                     "r_deadlink", "r_link"):
            r.tag_configure(name)
        for tag in H.TAG_NAMES:
            r.tag_configure(H.SYN_PREFIX + tag)
        for name in ("find_all", "find_cur", "goto", "sel"):
            r.tag_configure(name)
        for name in ("find_all", "goto", "find_cur", "sel"):
            r.tag_raise(name)
        r.tag_bind("r_link", "<Enter>", self._link_enter)
        r.tag_bind("r_link", "<Leave>", lambda e: self.rtext.configure(cursor="arrow"))
        r.tag_bind("r_link", "<ButtonRelease-1>", self._link_click)

    def _style_rendered(self):
        """Colours, fonts and spacing of the formatted page, from the current theme and zoom. Safe to repeat."""
        r, f = self.rtext, self.app.r_fonts
        panel, shade = T.VOID_PANEL, T.VOID_RAISED
        r.configure(bg=panel, fg=T.TEXT, insertbackground=T.CYAN, selectbackground=T.TEAL_DIM, selectforeground=T.ICE,
                    inactiveselectbackground=T.TEAL_DIM, font=f["body"], padx=px(28), pady=px(14))
        r.tag_configure("find_all", background=T.mix(T.AMBER, panel, 0.62))
        r.tag_configure("find_cur", background=T.GOLD, foreground=T.TEXT_ON_GOLD)
        r.tag_configure("goto", background=T.TEAL_DIM)
        r.tag_configure("sel", background=T.TEAL_DIM, foreground=T.ICE)
        r.tag_configure("r_b", font=f["b"])
        r.tag_configure("r_i", font=f["i"])
        r.tag_configure("r_bi", font=f["bi"])
        r.tag_configure("r_s", overstrike=True, foreground=T.TEXT_MUTED)
        r.tag_configure("r_img", font=f["i"], foreground=T.TEXT_MUTED)
        r.tag_configure("r_html", font=f["code"], foreground=T.TEXT_MUTED)
        r.tag_configure("r_task", foreground=H.ensure_contrast(T.TEAL, panel))
        r.tag_configure("r_thead", font=f["code_b"], foreground=H.ensure_contrast(T.GOLD, panel))
        r.tag_configure("r_tborder", foreground=T.mix(T.TEXT_MUTED, panel, 0.35))
        r.tag_configure("r_c", font=f["code"], background=shade, foreground=H.ensure_contrast(T.AMBER, shade))
        r.tag_configure("r_deadlink", foreground=T.TEXT_MUTED)
        r.tag_configure("r_link", foreground=H.ensure_contrast(T.CYAN, panel), underline=True)
        for key, name in self._r_blocks.items():
            self._style_block(name, key)

    def _style_block(self, name: str, key: tuple):
        kind, qd, ld = key
        r, f = self.rtext, self.app.r_fonts
        em = max(6, f["body"].measure("M"))
        panel, shade = T.VOID_PANEL, T.VOID_RAISED
        quote = int(qd * em * 0.8)
        ind = int(em * 2.2)
        base = quote + ld * ind
        opts = dict(font=f["body"], foreground=T.TEXT, background="", lmargin1=base, lmargin2=base, spacing1=0,
                    spacing3=0, wrap="word", tabs="", lmargincolor="")
        if qd:
            tint = T.mix(T.TEAL, panel, 0.55) if ld == 0 else shade
            opts.update(background=T.mix(T.TEAL, panel, 0.9), lmargincolor=tint)
        gap = int(em * 0.7)
        if kind == "p":
            opts.update(spacing3=gap)
        elif kind[0] == "h" and kind[1:].isdigit():
            n = int(kind[1:])
            colour = (T.GOLD, T.GOLD, T.CYAN, T.CYAN, T.TEXT, T.TEXT_MUTED)[n - 1]
            opts.update(font=f[kind], foreground=H.ensure_contrast(colour, panel),
                        spacing1=int(em * (0.9 if n <= 2 else 0.5)), spacing3=int(em * 0.45))
        elif kind == "li":
            text_at = quote + (ld + 1) * ind
            opts.update(lmargin1=quote + int(ld * ind + ind * 0.35), lmargin2=text_at, tabs=(text_at,),
                        spacing3=int(em * 0.25))
        elif kind in ("code", "codepad"):
            pad = int(em * 0.8)
            opts.update(font=f["code"] if kind == "code" else f["tiny"], background=shade, wrap="none",
                        lmargin1=base + pad, lmargin2=base + pad, lmargincolor=shade if ld == 0 and not qd else "")
            if kind == "code":
                opts.update(foreground=T.TEXT)
        elif kind == "table":
            opts.update(font=f["code"], wrap="none", spacing1=0, spacing3=0)
        elif kind == "html":
            opts.update(font=f["code"], foreground=T.TEXT_MUTED, wrap="char")
        elif kind == "gap":
            opts.update(font=f["tiny"], spacing3=int(em * 0.45), background="", lmargincolor="")
        elif kind == "hr":
            opts.update(font=f["rule"], background=T.mix(T.TEXT_MUTED, panel, 0.45), lmargincolor="")
        for k, v in opts.items():
            try:
                r.tag_configure(name, **{k: v})
            except tk.TclError:                              # an older Tk without this option: skip it
                pass

    # links: only http and https, only on a click, and never anything fetched here
    def _url_at(self, x: int, y: int) -> str:
        line, col = (int(v) for v in self.rtext.index(f"@{x},{y}").split("."))
        for c0, c1, url in self._r_links.get(line, ()):
            if c0 <= col < c1:
                return url
        return ""

    def _link_enter(self, event):
        self.rtext.configure(cursor="hand2")
        url = self._url_at(event.x, event.y)
        if url:
            self.app.flash(url, 4000)

    def _link_click(self, event):
        if self.rtext.tag_ranges("sel"):                      # the mouse was used to select text, not to click
            return
        url = self._url_at(event.x, event.y)
        if url:
            self.app.open_link(url)

    def _r_resized(self):
        """The formatted page changed width: scrollbar need may have changed."""
        if self.is_rendered():
            self._later("hsb", 16, self._place_hsb)

    # ------------------------------------------------------------------ view options
    def set_wrap(self, on: bool):
        self.wrap = bool(on)
        self.text.configure(wrap="word" if on else "none")
        self._relayout()
        self.schedule_gutter(immediate=True)
        self._notify()

    def on_options_changed(self):
        """Settings changed line numbers or fonts."""
        self._style_rendered()
        self._relayout()
        self.schedule_gutter(immediate=True)

    # ------------------------------------------------------------------ line numbers
    def total_lines(self) -> int:
        try:
            return int(self.text.index("end-1c").split(".")[0])
        except (tk.TclError, ValueError):
            return 1

    def _gutter_numbers(self) -> list:
        return [self.gutter.itemcget(i, "text") for i in self.gutter.find_all() if self.gutter.type(i) == "text"]

    def _visible_line_starts(self):
        """Logical line numbers whose start is on screen, or None if the text area is not laid out yet."""
        try:
            height = self.text.winfo_height()
            if height < 2:
                return None
            if self.text.dlineinfo(self.text.index("@0,0")) is None:
                return None
        except tk.TclError:
            return None
        nums, idx, last_bottom, last_h = [], self.text.index("@0,0"), 0, 0
        for _ in range(400):
            info = self.text.dlineinfo(idx)
            if info is None:
                break
            y, h = info[1], info[3]
            if y >= height:
                break
            last_bottom, last_h = y + h, h
            if idx.endswith(".0"):
                nums.append(idx.split(".")[0])
            nxt = self.text.index(f"{idx} +1display lines")
            if nxt == idx:
                break
            idx = self.text.index(f"{nxt} display linestart")
        last_num = int(nums[-1]) if nums else 0
        # A short first pass can report only the first few lines while the rest have not been
        # laid out. Treat that as not ready so wait_idle (and screenshots) do not cut off early.
        # Leave a one-line slack: a few leftover pixels at the bottom of the pane are normal
        # (the next line may start just past the fold).
        if last_num < self.total_lines() and last_bottom + max(last_h, 1) < height:
            return None
        return nums

    def gutter_ready(self) -> bool:
        """True when the line-number gutter is up to date, or does not need to be (hidden / not ready to show)."""
        if self.closed or not self.app.settings.line_numbers or self.state != READY or self.is_rendered():
            return True
        if not self.gutter.winfo_manager():
            return True
        expected = self._visible_line_starts()
        if expected is None:
            return False
        return self._gutter_numbers() == expected

    def schedule_gutter(self, immediate: bool = False):
        # Do not queue another draw while a draw is already running: changing the gutter width
        # fires the text widget's <Configure>, which would otherwise reschedule forever.
        if self.closed or not self.app.settings.line_numbers or getattr(self, "_drawing_gutter", False):
            return
        if self.is_rendered():                                  # the formatted page has no line numbers
            self._cancel_gutter_job()
            return
        if immediate:
            self._cancel_gutter_job()
            try:
                self.update_idletasks()
            except tk.TclError:
                return
            if self._draw_gutter_if_ready():
                return
        if self._gutter_job is None:
            # after() not after_idle: tests (and our own wait) call update(), which would
            # immediately rerun an idle handler in a tight loop if anything retriggers a draw.
            self._gutter_job = self.after(16, self._draw_gutter)

    def _cancel_gutter_job(self):
        job = self._gutter_job
        self._gutter_job = None
        if job is not None:
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass

    def _draw_gutter(self):
        self._gutter_job = None
        if self.closed or not self.app.settings.line_numbers or self.is_rendered():
            return
        if not self._draw_gutter_if_ready():
            # The text area cannot report line positions yet. Try again shortly; do not leave it blank.
            if self._gutter_job is None and not self.closed:
                self._gutter_job = self.after(16, self._draw_gutter)

    def _draw_gutter_if_ready(self) -> bool:
        """Draw numbers for the visible lines. False if the text area cannot report positions yet."""
        try:
            if not self.gutter.winfo_manager():
                return False
        except tk.TclError:
            return False
        if self._visible_line_starts() is None:
            return False
        self._drawing_gutter = True
        try:
            self._draw_gutter_body()
        finally:
            self._drawing_gutter = False
        expected = self._visible_line_starts()
        return expected is not None and self._gutter_numbers() == expected

    def _draw_gutter_body(self):
        g = self.gutter
        total = self.total_lines()
        font = self.app.f_text
        width = font.measure("0" * max(3, len(str(total)))) + px(18)
        if getattr(self, "_gutter_width", None) != width:
            self._gutter_width = width
            g.configure(width=width)
        g.delete("all")
        fg = T.mix(T.TEXT_MUTED, T.VOID, 0.2)
        height = self.text.winfo_height()
        idx = self.text.index("@0,0")
        guard = 0
        while guard < 400:
            guard += 1
            info = self.text.dlineinfo(idx)
            if info is None:
                break
            x, y, w, h, base = info
            if y >= height:
                break
            if idx.endswith(".0"):
                g.create_text(width - px(8), y + h // 2, text=idx.split(".")[0], anchor="e", fill=fg, font=font)
            nxt = self.text.index(f"{idx} +1display lines")
            if nxt == idx:
                break
            idx = self.text.index(f"{nxt} display linestart")

    def _on_yscroll(self, first, last, sender=None):
        if sender is not None and sender is not self.shown:          # the hidden one is not on screen
            return
        self.vsb.set(first, last)
        self.schedule_gutter()

    def _on_xscroll(self, first, last, sender=None):
        if sender is not None and sender is not self.shown:
            return
        self.hsb.set(first, last)
        rng = (float(first), float(last))
        if rng != self._xrange:
            self._xrange = rng
            self._later("hsb", 16, self._place_hsb)

    def _yview(self, *args):
        self.shown.yview(*args)

    # ------------------------------------------------------------------ cursor, selection, copy
    def _click(self, event):
        self.text.focus_set()

    def _select_all(self, _e=None):
        t = self.shown
        t.tag_add("sel", "1.0", "end-1c")
        return "break"

    def _zoom_wheel(self, event, d):
        up = d == 1 if d is not None else event.delta > 0
        self.app.zoom(1 if up else -1)
        return "break"

    def cursor_pos(self) -> tuple[int, int]:
        line, col = self.shown.index("insert").split(".")
        return int(line), int(col) + 1

    def selection(self) -> str:
        t = self.shown
        if t.tag_ranges("sel"):
            return t.get("sel.first", "sel.last")
        return ""

    def whole_text(self) -> str:
        return self.text.get("1.0", "end-1c")

    def goto_line(self, n: int) -> int:
        total = self.total_lines()
        n = max(1, min(total, int(n)))
        self.text.mark_set("insert", f"{n}.0")
        self.text.see(f"{n}.0")
        self.text.tag_remove("goto", "1.0", "end")
        self.text.tag_add("goto", f"{n}.0", f"{n}.0 lineend +1c")
        self._cancel("goto")
        self._later("goto", 1400, lambda: self.text.tag_remove("goto", "1.0", "end"))
        self.schedule_gutter(immediate=True)
        self._notify()
        return n

    # ------------------------------------------------------------------ find
    # Searching is done here in Python, in blocks of lines fetched from the text area. Tk's own search can
    # crash the whole program on text that contains emoji, so it is not used.
    def clear_find(self):
        for t in (self.text, self.rtext):
            t.tag_remove("find_all", "1.0", "end")
            t.tag_remove("find_cur", "1.0", "end")
        self._find_starts = []

    def find_lines(self) -> int:
        """Number of lines in whichever page is on screen (source text, or the formatted page)."""
        try:
            return int(self.shown.index("end-1c").split(".")[0])
        except (tk.TclError, ValueError):
            return 1

    @staticmethod
    def _regex(query: str, match_case: bool):
        query = (query or "").splitlines()[0] if query else ""
        if not query:
            return None
        return re.compile(re.escape(query), 0 if match_case else re.IGNORECASE)

    def _blocks(self, first: int, last: int, forward: bool = True):
        """Yield (first line number, text of those lines) for lines first..last inclusive, BLOCK_LINES at a time."""
        if forward:
            a = first
            while a <= last:
                b = min(last, a + BLOCK_LINES - 1)
                yield a, self.shown.get(f"{a}.0", f"{b}.0 lineend")
                a = b + 1
        else:
            b = last
            while b >= first:
                a = max(first, b - BLOCK_LINES + 1)
                yield a, self.shown.get(f"{a}.0", f"{b}.0 lineend")
                b = a - 1

    @staticmethod
    def _hits(rx, block: str, first_line: int):
        """Yield (line, tk column, tk length) for every match in a block, in order."""
        astral = bool(_ASTRAL.search(block))
        line, pos = first_line, 0
        for m in rx.finditer(block):
            st = m.start()
            line += block.count("\n", pos, st)
            pos = st
            ls = block.rfind("\n", 0, st) + 1
            col, length = st - ls, m.end() - st
            if astral:
                col += len(_ASTRAL.findall(block, ls, st))
                length += len(_ASTRAL.findall(block, st, m.end()))
            yield line, col, length

    def find_all(self, query: str, match_case: bool) -> tuple[int, bool]:
        """Mark every match (when there are not too many). -> (count, capped)."""
        t = self.shown
        t.tag_remove("find_all", "1.0", "end")
        self._find_starts = []
        rx = self._regex(query, match_case)
        if rx is None:
            return 0, False
        total = self.find_lines()
        n, capped, t0 = 0, False, time.perf_counter()
        spans = []
        for first, block in self._blocks(1, total):
            for line, col, length in self._hits(rx, block, first):
                spans.append((line, col, length))
                n += 1
                if n >= FIND_CAP:
                    capped = True
                    break
            if capped or time.perf_counter() - t0 > FIND_SECONDS:
                capped = capped or first + BLOCK_LINES <= total
                break
        self._find_starts = [(l, c) for l, c, _ in spans]
        if n <= 2000:
            flat = []
            for l, c, ln in spans:
                flat += [f"{l}.{c}", f"{l}.{c + ln}"]
            for i in range(0, len(flat), 4000):
                t.tag_add("find_all", *flat[i:i + 4000])
        return n, capped

    def _scan(self, rx, forward: bool, line: int, col: int, wrap: bool = False):
        """First match after (forward) or before (backward) the position (line, tk column). -> (line, col, length) or None."""
        total = self.find_lines()
        if forward:
            if not wrap:
                spans = ((line, total, line, col), (line + 1, total, None, None)) if line < total else ((line, total, line, col),)
            else:
                spans = ((1, line, None, None),)
        else:
            if not wrap:
                spans = ((1, line, line, col),)
            else:
                spans = ((line, total, None, None),)
        for first, last, edge_line, edge_col in spans:
            for a, block in self._blocks(first, last, forward):
                hits = list(self._hits(rx, block, a))
                if forward:
                    for ln, c, length in hits:
                        if edge_line is not None and ln == edge_line and c < edge_col:
                            continue
                        return ln, c, length
                else:
                    for ln, c, length in reversed(hits):
                        if edge_line is not None and ln == edge_line and c >= edge_col:
                            continue
                        return ln, c, length
        return None

    def find(self, query: str, forward: bool = True, match_case: bool = False, stay: bool = False) -> tuple[bool, bool]:
        """Go to the next/previous match. -> (found, wrapped). `stay` re-searches from the current match (typing)."""
        t = self.shown
        rx = self._regex(query, match_case)
        if rx is None or self.state != READY:
            t.tag_remove("find_cur", "1.0", "end")
            return False, False
        cur = t.tag_ranges("find_cur")
        if cur:
            s_idx, e_idx = str(cur[0]), str(cur[1])
            start = s_idx if (stay or not forward) else e_idx
        else:
            sel = t.tag_ranges("sel")
            if sel and not stay:
                start = str(sel[1 if forward else 0])
            else:
                start = t.index("@0,0") if self._find_pos == "1.0" else self._find_pos
        line, col = (int(x) for x in start.split("."))
        hit = self._scan(rx, forward, line, col)
        wrapped = False
        if hit is None:
            wrapped = True
            hit = self._scan(rx, forward, line, col, wrap=True)
        if hit is None:
            t.tag_remove("find_cur", "1.0", "end")
            return False, False
        ln, c, length = hit
        t.tag_remove("find_cur", "1.0", "end")
        t.tag_add("find_cur", f"{ln}.{c}", f"{ln}.{c + length}")
        t.mark_set("insert", f"{ln}.{c}")
        t.see(f"{ln}.{c}")
        self._find_pos = f"{ln}.{c}"
        self.schedule_gutter(immediate=True)
        return True, wrapped

    def match_rank(self) -> int:
        """1-based position of the current match among the counted matches, or 0 if unknown."""
        cur = self.shown.tag_ranges("find_cur")
        if not cur or not self._find_starts:
            return 0
        key = tuple(int(x) for x in str(cur[0]).split("."))
        i = bisect.bisect_left(self._find_starts, key)
        return i + 1 if i < len(self._find_starts) and self._find_starts[i] == key else 0

    # ------------------------------------------------------------------ editing
    def can_edit(self) -> bool:
        """True when what you see is the whole file as it really is, so typing and saving are safe."""
        return self.state == READY and self.info is not None and self.info.editable and not self._force_text

    def edit_block_reason(self) -> str:
        """A plain sentence on why this tab can't be edited, or '' when it can."""
        if self.state != READY or self.info is None:
            return "Wait for the file to finish opening."
        if self.info.truncated:
            return "Only the start of this very big file is loaded, so it can't be edited or saved here."
        if self._force_text or not self.info.editable:
            return "This isn't a text file, so it can't be edited here."
        return ""

    def is_editing(self) -> bool:
        """True when you can type right now: an editable file in the Plain or Syntax view (not Rendered)."""
        return self.can_edit() and not self.rendered

    @property
    def dirty(self) -> bool:
        """Unsaved changes. Read straight from Tk's own "modified" flag, so it is never behind a keystroke, and
        undo back to the saved text clears it."""
        if not self._tracking or self.closed:
            return False
        try:
            return bool(self.text.edit_modified())
        except tk.TclError:
            return False

    def _start_editing(self):
        """The file is in the text area: start fresh undo history and watch for edits."""
        t = self.text
        t.configure(undo=True, maxundo=-1, autoseparators=True)
        t.edit_reset()
        t.edit_modified(False)
        self._dirty_shown = False
        self._edited = False
        self._preview_stale = False
        self._tracking = True
        self._sync_edit_state()

    def _stop_editing(self):
        """The text area is about to be refilled (open / reload): no undo history, no edit watching."""
        self._tracking = False
        self._cancel("preview")
        self._preview_stale = False
        self._hl_tags_stale = False
        self._lossy_ok = False
        try:
            self.text.configure(undo=False)
            self.text.edit_reset()
        except tk.TclError:
            pass
        was = self._dirty_shown
        self._dirty_shown = False
        self._edited = False
        if was:
            self._notify()

    def _sync_edit_state(self):
        """Typing works in Plain and Syntax (one shared text area); Rendered is a read-only preview."""
        if self.state != READY or self.closed:
            return
        want = "normal" if self.is_editing() else "disabled"
        try:
            if str(self.text.cget("state")) != want:
                self.text.configure(state=want)
        except tk.TclError:
            pass

    def _on_edit(self):
        """Called by Tk after every insert / delete / replace on the text area."""
        if not self._tracking or self.closed:
            return
        self._edited = True
        self._preview_stale = True
        self._find_starts = []
        self._cancel("hl")                                      # colouring in progress is for the old text: hold it
        self._later("preview", PREVIEW_MS, self._refresh_previews)
        self.schedule_gutter()                                  # new or removed lines renumber at once
        self._notify(light=True)

    def _on_modified(self):
        """Tk's modified flag changed: it turns on with the first edit, and off on Save or undo back to the save."""
        if not self._tracking or self.closed:
            return
        now = self.dirty
        if now != self._dirty_shown:
            self._dirty_shown = now
            self._notify()

    def _key_in_preview(self, event):
        """A key typed into a read-only preview: say how to edit instead of silently ignoring it."""
        if self.state != READY or self.is_editing() or not event.char or not event.char.isprintable():
            return
        if event.state & 0x4:                                   # Ctrl held: a shortcut, not typing
            return
        reason = self.edit_block_reason()
        self.app.flash(reason or "The Rendered page is a read-only preview. Click Plain or Syntax to edit.", 5000)

    def _refresh_previews(self):
        """Bring the previews up to date with the edited text. The one on screen rebuilds now; a hidden one
        just forgets its old content and rebuilds when you switch to it, so typing in a big file stays quick."""
        self._cancel("preview")
        if not self._preview_stale or self.closed or self.state != READY:
            return
        self._preview_stale = False
        try:
            self._chars = int(self.text.tk.call(self.text._w, "count", "-chars", "1.0", "end-1c"))
        except (tk.TclError, ValueError):
            pass
        # colours: drop the old work; old tags are cleared just before colouring again
        self._cancel_hl()
        self._src = None
        self._hl_tags_stale = True
        if self.syntax_on:
            self._start_highlight()
        # formatted page
        self._cancel_render()
        self._r_done = False
        if self.rendered:
            self._start_render()
        self._notify(light=True)

    def _flush_previews(self):
        """Switching views: never show a preview that is behind the text."""
        if self._preview_stale:
            self._refresh_previews()

    def preview_pending(self) -> bool:
        return self._preview_stale

    def undo(self):
        if not self.is_editing():
            self._key_hint()
            return
        try:
            self.text.edit_undo()
        except tk.TclError:                                     # nothing to undo
            return
        self._after_undo_redo()

    def redo(self):
        if not self.is_editing():
            self._key_hint()
            return
        try:
            self.text.edit_redo()
        except tk.TclError:
            return
        self._after_undo_redo()

    def _after_undo_redo(self):
        self.text.see("insert")
        self._on_edit()
        self._on_modified()
        self.schedule_gutter()

    def _key_hint(self):
        if self.state == READY:
            self.app.flash(self.edit_block_reason() or "Undo and Redo work in the Plain and Syntax views, where you edit.", 4000)

    def cut(self):
        if self.is_editing():
            self.text.event_generate("<<Cut>>")
        else:
            self._key_hint()

    def copy(self):
        self.shown.event_generate("<<Copy>>")

    def paste(self):
        if self.is_editing():
            self.text.event_generate("<<Paste>>")
            self.text.see("insert")
        else:
            self._key_hint()

    def select_all(self):
        self._select_all()

    def text_to_save(self) -> str:
        """The whole text as it will be written, line breaks as \n (the file's own style is put back on save)."""
        body = self.text.get("1.0", "end-1c")
        return body + "\n" if self._ends_nl else body

    def save_to(self, path: str, encoding: tuple | None = None):
        """Write the text to `path`. Raises writer.SaveError / CannotEncode with a sentence for the user.

        Keeps the file's encoding (BOM only if it had one) and line-ending style. `encoding` (label, codec)
        overrides it, e.g. when you agree to switch a Windows-1252 file to UTF-8 to fit new characters.
        """
        info = self.info
        label, codec = encoding or (info.encoding, info.codec)
        nl = writer.newline_for(info.newline, info.newline_save)
        text = self.text_to_save()
        data = writer.encode_text(text, label, codec, nl)
        stamp = writer.save_bytes(path, data)
        new_path = os.path.abspath(path)
        renamed = path_key(new_path) != self.key
        self.path, self.key = new_path, path_key(new_path)
        self.untitled = ""
        info.path = new_path
        info.encoding, info.codec = label, codec
        info.mtime_ns, info.size = stamp
        info.lossy = False
        if "\n" in text:
            info.newline = writer.newline_label(nl) if info.newline in ("none", "") else info.newline
            info.newline_save = nl
        info.lines = reader.count_lines(text)
        self.stamp = stamp
        self._changed_stamp = None
        self._missing_noted = False
        self.clear_banner("disk")
        self.text.edit_separator()
        self.text.edit_modified(False)
        self._dirty_shown = False
        if renamed:                                             # Save As: a new name can mean a new language
            self.detected = H.detect_language(self.path, self.text.get("1.0", "80.0"))
            self._cancel_hl()
            self._src = None
            self._hl_tags_stale = True
            if self.rendered and not self.can_render():
                self._leave_rendered()
                self.syntax_on = True
                self._apply_syntax_tags()
            if self.syntax_on:
                self._start_highlight()
        self._notify()

    # ------------------------------------------------------------------ watching the file on disk
    def check_disk(self):
        """Called every couple of seconds for each tab. Shows a notice (never a pop-up) when the file changed."""
        if self.closed or not self.path or self.state not in (READY, BINARY) or self.stamp is None:
            return
        try:
            st = os.stat(self.path)
        except OSError:
            if not self._missing_noted:
                self._missing_noted = True
                self.banner("This file was moved or deleted. What you see here is the last copy that was read.",
                            warn=True, key="disk")
            return
        self._missing_noted = False
        now = (st.st_mtime_ns, st.st_size)
        if now != self.stamp and now != self._changed_stamp:
            self._changed_stamp = now
            self.banner("This file changed on disk.", buttons=[("Reload", self.reload)], warn=True, key="disk")

    # ------------------------------------------------------------------ plumbing
    def _later(self, name, ms, fn):
        self._cancel(name)
        if self.closed:
            return
        try:
            self._afters[name] = self.after_idle(fn) if ms <= 0 else self.after(ms, fn)
        except tk.TclError:
            pass

    def _cancel(self, name):
        job = self._afters.pop(name, None)
        if job:
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass

    def _notify(self, light: bool = False):
        if not self.closed and self.app._alive(self):
            self.app.on_doc_changed(self, light=light)

    def close(self):
        self.closed = True
        self._tracking = False
        for name in list(self._afters):
            self._cancel(name)
        self._cancel_gutter_job()
        self._r_gen += 1
        self._r_iter = None
        self._job = None
        self._hl_gen = None
        self._src = None
        self.destroy()

    # ------------------------------------------------------------------ for the tab bar and status bar
    def title(self) -> str:
        if not self.path:
            return self.untitled
        return os.path.basename(self.path) or self.path

    def status(self) -> dict:
        i = self.info
        lines = 0
        if i and self.state == READY:
            lines = self.total_lines() if (self._edited or not self.path) else i.lines
        return {
            "path": self.path or f"{self.untitled}  ·  not saved yet",
            "size": i.size if i else 0,
            "lines": lines,
            "dirty": self.dirty,
            "encoding": i.encoding if i and not i.binary else "",
            "newline": i.newline if i and not i.binary else "",
            "language": self.effective_language() if self.state == READY else "",
            "progress": self.progress,
            "state": self.state,
            "view": self.view_name(),
        }
