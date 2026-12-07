"""Settings and About windows."""
from __future__ import annotations

import os
import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import colorchooser, ttk

from . import APP_COPYRIGHT, APP_LICENSE, APP_NAME, APP_VERSION, URL_GITHUB, URL_OVERSEER, config
from . import scaling
from . import theme as T
from .scaling import hair, px
from .settings import (FONT_SIZE_DEFAULT, FONT_SIZE_MAX, FONT_SIZE_MIN, SYNTAX_LIMIT_CHOICES,
                       Settings)
from .widgets import FlatButton, Link, Panel, ScrollArea, logo_image

AUTO_FONT = "Automatic (Segoe UI)"
AUTO_MONO = "Automatic (Cascadia Mono / Consolas)"
VIEW_LABELS = {"syntax": "Syntax colours", "plain": "Plain text"}
MARKDOWN_LABELS = {"rendered": "Rendered", "syntax": "Syntax colours", "plain": "Plain text",
                   "same": "Same as other files"}
COLOUR_ROWS = (("text", "Text colour", "custom_text"), ("accent", "Accent colour", "custom_accent"),
               ("bg", "Background", "custom_bg"), ("action", "Buttons", "custom_action"))
SAMPLE = "The quick brown fox jumps over the lazy dog  0123456789"


def style_titlebar(win, dark: bool) -> None:
    """Dark title bar on Windows 10/11 so the window frame matches the theme. Harmless elsewhere."""
    if os.name != "nt":
        return
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        val = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):   # DWMWA_USE_IMMERSIVE_DARK_MODE (20 on 20H1+, 19 before)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)) == 0:
                break
    except Exception:
        pass


def center_over(win, parent) -> None:
    """Centre a dialog over its parent, then clamp it to the visible work area."""
    scaling.fit_window(win, parent=parent, grow=True)


def size_scroll_dialog(win, scroll, footer, parent=None) -> None:
    """Size a dialog whose body lives in a ScrollArea to the body + pinned footer, then clamp."""
    win.update_idletasks()
    w = scroll.body.winfo_reqwidth() + px(52)
    h = scroll.body.winfo_reqheight() + footer.winfo_reqheight() + px(52)
    wx, wy, ww, wh = scaling.work_area(win)
    if parent is not None:
        try:
            x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
            y = parent.winfo_rooty() + (parent.winfo_height() - h) // 3
        except tk.TclError:
            x, y = wx + (ww - w) // 2, wy + (wh - h) // 3
    else:
        x, y = wx + (ww - w) // 2, wy + (wh - h) // 3
    scaling.clamp_window(win, width=w, height=h, x=x, y=y, grow=True)


class SettingsDialog:
    def __init__(self, app):
        self.app = app
        self.work: Settings = app.settings.copy()
        self.pick_colour = self._pick_colour_native   # tests replace this
        self.win = tk.Toplevel(app.root)
        self.win.title(f"{APP_NAME} · Settings")
        self.win.transient(app.root)
        self.win.resizable(True, True)
        self.win.protocol("WM_DELETE_WINDOW", self.cancel)
        self.win.bind("<Escape>", lambda e: self.cancel())
        self.win.bind("<Return>", lambda e: self.ok())
        self.win.bind("<KP_Enter>", lambda e: self.ok())
        self.content: tk.Frame | None = None
        self.btn_ok = self.btn_apply = self.btn_cancel = self.btn_reset = None
        self._two_col = None
        self._build(first=True)
        scaling.clamp_when_mapped(self.win)
        self.win.grab_set()

    # ------------------------------------------------------------------ build
    def _vars_from(self, s: Settings):
        w = self.win
        self.v_font = tk.StringVar(w, value=s.font_family or AUTO_FONT)
        self.v_size = tk.StringVar(w, value=str(s.font_size))
        self.v_scale = tk.StringVar(w, value=Settings.scale_label(s.ui_scale))
        self.v_theme = tk.StringVar(w, value=T.PRESETS[s.theme]["label"])
        self.v_col = {key: tk.StringVar(w, value=getattr(s, attr)) for key, _, attr in COLOUR_ROWS}
        self.v_textfont = tk.StringVar(w, value=s.text_font or AUTO_MONO)
        self.v_view = tk.StringVar(w, value=VIEW_LABELS[s.default_view])
        self.v_mdview = tk.StringVar(w, value=MARKDOWN_LABELS[s.markdown_view])
        self.v_wrap = tk.BooleanVar(w, value=s.word_wrap)
        self.v_lines = tk.BooleanVar(w, value=s.line_numbers)
        self.v_session = tk.BooleanVar(w, value=s.restore_session)
        self.v_watch = tk.BooleanVar(w, value=s.watch_files)
        self.v_limit = tk.StringVar(w, value=f"{s.syntax_limit_mb} MB")
        self.v_remember = tk.BooleanVar(w, value=s.remember_window)
        self.v_updates = tk.BooleanVar(w, value=s.check_updates_on_startup)

    def _build(self, first=False):
        app = self.app
        self.win.configure(bg=T.VOID_PANEL)
        style_titlebar(self.win, T.is_dark(T.VOID))
        prev = None
        if self.content is not None:
            self.win.update_idletasks()
            if self.win.winfo_width() > 1:
                prev = (self.win.winfo_width(), self.win.winfo_height(), *scaling.frame_rect(self.win)[:2])
            self.content.destroy()
        self._vars_from(self.work)
        self._two_col = None
        c = self.content = tk.Frame(self.win, bg=T.VOID_PANEL)
        c.pack(fill="both", expand=True)

        # Footer is packed first (side=bottom) so it stays pinned while the panels scroll.
        bar = tk.Frame(c, bg=T.VOID_PANEL)
        bar.pack(side="bottom", fill="x", padx=px(18), pady=(px(8), px(12)))
        self.footer = bar
        self.btn_reset = FlatButton(bar, "Reset to defaults", self.reset, kind="ghost", font=app.f_small)
        self._footer_btns = tk.Frame(bar, bg=T.VOID_PANEL)
        self.btn_ok = FlatButton(self._footer_btns, "OK", self.ok, kind="primary", font=app.f_btn, padx=22)
        self.btn_apply = FlatButton(self._footer_btns, "Apply", self.apply, font=app.f_btn, padx=18)
        self.btn_cancel = FlatButton(self._footer_btns, "Cancel", self.cancel, kind="ghost", font=app.f_btn)
        self.btn_ok.pack(side="right")
        self.btn_apply.pack(side="right", padx=px(8))
        self.btn_cancel.pack(side="right")
        self._layout_footer(stacked=False)
        tk.Frame(c, bg=T.VOID_LINE, height=hair()).pack(side="bottom", fill="x", padx=px(18))

        self.scroll = ScrollArea(c, bg=T.VOID_PANEL)
        self.scroll.pack(fill="both", expand=True, padx=px(18), pady=(px(16), 0))
        inner = self.scroll.body
        inner.columnconfigure(0, weight=1)
        self.col_left = tk.Frame(inner, bg=T.VOID_PANEL)
        self.col_right = tk.Frame(inner, bg=T.VOID_PANEL)
        self._build_appearance(self.col_left)
        self._build_preview(self.col_left)
        self._build_colours(self.col_right)
        self._build_behaviour(self.col_right)
        self.win.update_idletasks()
        self._two_col_need = self.col_left.winfo_reqwidth() + self.col_right.winfo_reqwidth() + px(24)
        self.scroll.canvas.bind("<Configure>", self._on_scroll_resize)

        for v in (self.v_font, self.v_size, self.v_scale, self.v_theme, *self.v_col.values()):
            v.trace_add("write", lambda *a: self._refresh_preview())
        self._refresh_preview()
        self._bind_keys(c)
        if first or prev is None:
            self._layout_columns(force_two=True)
            self.win.update_idletasks()
            # ScrollArea itself has almost no requested size; size to the panels plus the pinned footer.
            size_scroll_dialog(self.win, self.scroll, self.footer, parent=app.root)
        else:
            w, h, x, y = prev
            # Grow only if the pinned footer needs room, never past the work area.
            scaling.clamp_window(self.win, width=w, height=h, x=x, y=y, grow=False,
                                 min_width=self._footer_min_width(), min_height=self._footer_min_height())
        self._layout_footer()
        self._layout_columns()
        self.win.update_idletasks()

    def _bind_keys(self, widget):
        """Enter/Escape must work even when a combobox or entry has focus."""
        widget.bind("<Return>", lambda e: self.ok())
        widget.bind("<KP_Enter>", lambda e: self.ok())
        widget.bind("<Escape>", lambda e: self.cancel())
        for child in widget.winfo_children():
            self._bind_keys(child)

    def _footer_min_width(self):
        self.win.update_idletasks()
        return self.footer.winfo_reqwidth() + px(36)

    def _footer_min_height(self):
        self.win.update_idletasks()
        # Footer plus a small slice of the scrolling panels, so the title bar and buttons stay usable.
        return self.footer.winfo_reqheight() + px(160)

    def _layout_footer(self, stacked=None):
        """One row when there is room; Reset above the other buttons when the window is narrow."""
        bar = self.footer
        self.win.update_idletasks()
        need = self.btn_reset.winfo_reqwidth() + self._footer_btns.winfo_reqwidth() + px(24)
        avail = max(1, bar.winfo_width() if bar.winfo_width() > 1 else self.win.winfo_width() - px(36))
        if stacked is None:
            stacked = need > avail
        self.btn_reset.pack_forget()
        self._footer_btns.pack_forget()
        if stacked:
            self.btn_reset.pack(side="top", anchor="w")
            self._footer_btns.pack(side="top", anchor="e", pady=(px(6), 0))
        else:
            self.btn_reset.pack(side="left")
            self._footer_btns.pack(side="right")

    def _on_scroll_resize(self, event):
        self.scroll._canvas_cfg(event)
        self._layout_footer()
        self._layout_columns()

    def _layout_columns(self, force_two=False):
        """Two columns when there is room; one column when the window is narrow."""
        self.win.update_idletasks()
        width = self.scroll.canvas.winfo_width()
        if width <= 1:
            width = self.win.winfo_width()
        need = getattr(self, "_two_col_need", px(640))
        two = True if force_two else (width >= px(640) and width >= need)
        if two == self._two_col:
            return
        self._two_col = two
        left, right, inner = self.col_left, self.col_right, self.scroll.body
        left.grid_forget()
        right.grid_forget()
        if two:
            inner.columnconfigure(0, weight=1, uniform="s")
            inner.columnconfigure(1, weight=1, uniform="s")
            left.grid(row=0, column=0, sticky="nsew", padx=(0, px(16)))
            right.grid(row=0, column=1, sticky="nsew")
        else:
            inner.columnconfigure(0, weight=1)
            inner.columnconfigure(1, weight=0)
            left.grid(row=0, column=0, sticky="nsew")
            right.grid(row=1, column=0, sticky="nsew", pady=(px(4), 0))

    def _panel(self, parent, title):
        p = Panel(parent, title, self.app.f_head)
        p.pack(fill="x", pady=(0, px(12)))
        p.body.columnconfigure(1, weight=1)
        return p.body

    def _lbl(self, parent, text, row, muted=True):
        tk.Label(parent, text=text, bg=T.VOID_PANEL, fg=T.TEXT_MUTED if muted else T.TEXT,
                 font=self.app.f_small, anchor="w").grid(row=row, column=0, sticky="w", pady=px(4), padx=(0, px(12)))

    def _build_appearance(self, parent):
        app = self.app
        b = self._panel(parent, "Appearance")
        self._lbl(b, "Font", 0)
        families = sorted({f for f in tkfont.families(app.root) if not f.startswith("@")}, key=str.lower)
        self.cb_font = ttk.Combobox(b, textvariable=self.v_font, values=[AUTO_FONT] + families, state="readonly",
                                    width=28, font=app.f_small)
        self.cb_font.grid(row=0, column=1, sticky="ew")
        self._lbl(b, "Font size (pt)", 1)
        row = tk.Frame(b, bg=T.VOID_PANEL)
        row.grid(row=1, column=1, sticky="w", pady=px(4))
        ttk.Spinbox(row, from_=FONT_SIZE_MIN, to=FONT_SIZE_MAX, textvariable=self.v_size, width=5, font=app.f_small,
                    wrap=False).pack(side="left")
        tk.Label(row, text=f"  {FONT_SIZE_MIN}–{FONT_SIZE_MAX}, default {FONT_SIZE_DEFAULT}", bg=T.VOID_PANEL, fg=T.TEXT_MUTED,
                 font=app.f_small).pack(side="left")
        self._lbl(b, "UI scale", 2)
        self.cb_scale = ttk.Combobox(b, textvariable=self.v_scale, values=Settings.scale_choices(), state="readonly",
                                     width=10, font=app.f_small)
        self.cb_scale.grid(row=2, column=1, sticky="w", pady=px(4))
        tk.Label(b, text=f"Auto uses this display: {app.auto_percent()}%. Raise it if text is tiny on a 4K screen.",
                 bg=T.VOID_PANEL, fg=T.TEXT_MUTED, font=app.f_small, anchor="w", justify="left",
                 wraplength=px(360)).grid(row=3, column=0, columnspan=2, sticky="w")
        self._lbl(b, "Colour theme", 4)
        self.cb_theme = ttk.Combobox(b, textvariable=self.v_theme, values=[p["label"] for p in T.PRESETS.values()],
                                     state="readonly", width=28, font=app.f_small)
        self.cb_theme.grid(row=4, column=1, sticky="ew", pady=(px(8), 0))
        self._lbl(b, "Text font", 5)
        mono = [f for f in families if any(k in f.lower() for k in ("mono", "consol", "courier", "code", "fixed", "typewriter"))]
        self.cb_textfont = ttk.Combobox(b, textvariable=self.v_textfont, values=[AUTO_MONO] + (mono or families),
                                        state="readonly", width=28, font=app.f_small)
        self.cb_textfont.grid(row=5, column=1, sticky="ew", pady=(px(8), 0))
        tk.Label(b, text="The font used for the file text. Ctrl + / Ctrl - change its size while you read.",
                 bg=T.VOID_PANEL, fg=T.TEXT_MUTED, font=app.f_small, anchor="w", justify="left",
                 wraplength=px(360)).grid(row=6, column=0, columnspan=2, sticky="w")

    def _build_preview(self, parent):
        b = self._panel(parent, "Live preview")
        self.preview = tk.Frame(b, highlightthickness=hair())
        self.preview.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.pv_title = tk.Label(self.preview, text="TekTribe Text Viewer", anchor="w")
        self.pv_body = tk.Label(self.preview, text=SAMPLE, anchor="w", justify="left", wraplength=px(380))
        self.pv_muted = tk.Label(self.preview, text="Muted text · file name, size and other details", anchor="w")
        self.pv_row = tk.Frame(self.preview)
        self.pv_ok = tk.Label(self.pv_row, text="✓ Saved", padx=px(8), pady=px(2))
        self.pv_sel = tk.Label(self.pv_row, text="Selected row", padx=px(8), pady=px(2))
        self.pv_btn = tk.Label(self.pv_row, text="OPEN", padx=px(12), pady=px(3))
        for w in (self.pv_title, self.pv_body, self.pv_muted):
            w.pack(fill="x", padx=px(12), pady=(px(6), 0))
        self.pv_row.pack(fill="x", padx=px(12), pady=px(10))
        for w in (self.pv_ok, self.pv_sel, self.pv_btn):
            w.pack(side="left", padx=(0, px(8)))
        self.note = tk.Label(b, text="", bg=T.VOID_PANEL, fg=T.AMBER, font=self.app.f_small, anchor="w",
                             justify="left", wraplength=px(400))
        self.note.grid(row=1, column=0, columnspan=2, sticky="w", pady=(px(8), 0))

    def _build_colours(self, parent):
        app = self.app
        b = self._panel(parent, "Custom colours  ·  override the theme")
        self.swatches = {}
        for i, (key, label, _attr) in enumerate(COLOUR_ROWS):
            self._lbl(b, label, i)
            row = tk.Frame(b, bg=T.VOID_PANEL)
            row.grid(row=i, column=1, sticky="ew", pady=px(3))
            sw = tk.Label(row, width=3, bg=T.VOID_RAISED, highlightthickness=hair(), highlightbackground=T.VOID_LINE, cursor="hand2")
            sw.pack(side="left", ipady=px(2))
            sw.bind("<ButtonRelease-1>", lambda e, k=key: self.pick(k))
            self.swatches[key] = sw
            e = app.entry(row, self.v_col[key], width=9)
            e.pack(side="left", padx=px(8), ipady=px(2))
            FlatButton(row, "Pick…", lambda k=key: self.pick(k), font=app.f_small, padx=8, pady=3).pack(side="left")
            FlatButton(row, "Theme", lambda k=key: self.v_col[k].set(""), kind="ghost", font=app.f_small, padx=8, pady=3).pack(
                side="left", padx=px(4))
        tk.Label(b, text="Leave a field empty to use the theme's colour. Hex like #1FB88A.", bg=T.VOID_PANEL,
                 fg=T.TEXT_MUTED, font=app.f_small, anchor="w").grid(row=len(COLOUR_ROWS), column=0, columnspan=2,
                                                                       sticky="w", pady=(px(4), 0))

    def _build_behaviour(self, parent):
        app = self.app
        b = self._panel(parent, "Behaviour")
        self._lbl(b, "Files open in", 0)
        ttk.Combobox(b, textvariable=self.v_view, values=list(VIEW_LABELS.values()), state="readonly", width=18,
                     font=app.f_small).grid(row=0, column=1, sticky="w", pady=px(4))
        self._lbl(b, "Markdown files open in", 1)
        ttk.Combobox(b, textvariable=self.v_mdview, values=list(MARKDOWN_LABELS.values()), state="readonly", width=18,
                     font=app.f_small).grid(row=1, column=1, sticky="w", pady=px(4))
        self._lbl(b, "Colour files up to", 2)
        ttk.Combobox(b, textvariable=self.v_limit, values=[f"{n} MB" for n in SYNTAX_LIMIT_CHOICES], state="readonly",
                     width=8, font=app.f_small).grid(row=2, column=1, sticky="w", pady=px(4))
        tk.Label(b, text="Rendered shows .md files with proper headings, lists and code. Bigger files open in plain "
                         "view so they stay quick; you can still switch any tab to Syntax or Rendered.",
                 bg=T.VOID_PANEL, fg=T.TEXT_MUTED, font=app.f_small, anchor="w", justify="left",
                 wraplength=px(380)).grid(row=3, column=0, columnspan=2, sticky="w")
        checks = [(self.v_wrap, "Wrap long lines"),
                  (self.v_lines, "Show line numbers"),
                  (self.v_session, "Reopen last time's tabs when the app starts"),
                  (self.v_watch, "Tell me when an open file changes on disk"),
                  (self.v_remember, "Remember window size and position"),
                  (self.v_updates, "Check for updates when the app starts (off = fully offline)")]
        for i, (var, text) in enumerate(checks, start=4):
            ttk.Checkbutton(b, text=text, variable=var, style="Void.TCheckbutton").grid(
                row=i, column=0, columnspan=2, sticky="w", pady=px(3))
        rec_row = 4 + len(checks)
        row = tk.Frame(b, bg=T.VOID_PANEL)
        row.grid(row=rec_row, column=0, columnspan=2, sticky="ew", pady=(px(8), 0))
        FlatButton(row, "Clear recent files", self.clear_recent, kind="ghost", font=app.f_small, padx=10, pady=4).pack(side="left")
        FlatButton(row, "Check for updates now", app.check_updates_manual, font=app.f_small, padx=10, pady=4).pack(
            side="left", padx=px(8))
        tk.Label(b, text="Only contacts GitHub when you click. A file only changes when you press Save.",
                 bg=T.VOID_PANEL, fg=T.TEXT_MUTED, font=app.f_small, anchor="w", justify="left",
                 wraplength=px(380)).grid(row=rec_row + 1, column=0, columnspan=2, sticky="w", pady=(px(6), 0))

    def clear_recent(self):
        self.work.recent_files = []
        self.app.clear_recent()

    # ------------------------------------------------------------------ colours + preview
    def _pick_colour_native(self, initial, title):
        rgb, hexv = colorchooser.askcolor(color=initial or None, title=title, parent=self.win)
        return hexv if hexv else None

    def pick(self, key):
        label = next(l for k, l, _ in COLOUR_ROWS if k == key)
        current = T.clean_hex(self.v_col[key].get()) or self._palette()[
            {"text": "TEXT", "accent": "TEAL", "bg": "VOID", "action": "GOLD"}[key]]
        chosen = self.pick_colour(current, label)
        if chosen:
            self.v_col[key].set(T.clean_hex(chosen))

    def _theme_key(self):
        label = self.v_theme.get()
        return next((k for k, p in T.PRESETS.items() if p["label"] == label), T.DEFAULT_THEME)

    def _palette(self):
        ov = {k: self.v_col[k].get() for k in self.v_col}
        return T.build_palette(self._theme_key(), ov)

    def _font_family(self):
        fam = self.v_font.get()
        return "" if fam == AUTO_FONT else fam

    def _text_font(self) -> str:
        v = self.v_textfont.get()
        return "" if v in (AUTO_MONO, "") else v

    def _size(self):
        try:
            return int(min(FONT_SIZE_MAX, max(FONT_SIZE_MIN, int(float(self.v_size.get())))))
        except ValueError:
            return None

    def _refresh_preview(self):
        p = self._palette()
        size = self._size() or self.work.font_size
        family = self._font_family() or self.app.default_family
        f_body = (family, size)
        tfam = self._text_font() or self.app.mono_family
        f_title = (family, size + 6, "bold")
        f_small = (family, max(7, size - 1))
        self.preview.config(bg=p["VOID"], highlightbackground=p["VOID_LINE"])
        self.pv_row.config(bg=p["VOID"])
        self.pv_title.config(bg=p["VOID"], fg=p["GOLD"], font=f_title)
        self.pv_body.config(bg=p["VOID"], fg=p["TEXT"], font=(tfam, size))
        self.pv_muted.config(bg=p["VOID"], fg=p["TEXT_MUTED"], font=f_small)
        self.pv_ok.config(bg=p["PILL_OK_BG"], fg=p["ICE"], font=f_small)
        self.pv_sel.config(bg=p["TEAL_DIM"], fg=p["ICE"], font=f_small)
        self.pv_btn.config(bg=p["GOLD"], fg=p["TEXT_ON_GOLD"], font=(family, size, "bold"))
        for key, sw in self.swatches.items():
            custom = T.clean_hex(self.v_col[key].get())
            sw.config(bg=custom or {"text": p["TEXT"], "accent": p["TEAL"], "bg": p["VOID"], "action": p["GOLD"]}[key])
        notes = T.contrast_issues(p)
        for key in self.v_col:
            w = T.doctrine_warning(T.clean_hex(self.v_col[key].get()))
            if w:
                notes.append(w)
        bad = [k for k, v in self.v_col.items() if v.get().strip() and not T.clean_hex(v.get())]
        if bad:
            notes.append("Not a valid hex colour: " + ", ".join(bad) + " (use #RRGGBB)")
        if self._size() is None:
            notes.append("Font size must be a number.")
        self.note.config(text="\n".join(notes), fg=T.AMBER)

    # ------------------------------------------------------------------ actions
    def _collect(self) -> Settings:
        s = self.work
        s.font_family = self._font_family()
        s.font_size = self._size() or s.font_size
        s.ui_scale = Settings.parse_scale(self.v_scale.get())
        s.theme = self._theme_key()
        for key, _label, attr in COLOUR_ROWS:
            setattr(s, attr, T.clean_hex(self.v_col[key].get()))
        s.text_font = self._text_font()
        s.default_view = next((k for k, v in VIEW_LABELS.items() if v == self.v_view.get()), "syntax")
        s.word_wrap = self.v_wrap.get()
        s.markdown_view = next((k for k, v in MARKDOWN_LABELS.items() if v == self.v_mdview.get()), "rendered")
        s.line_numbers = self.v_lines.get()
        s.restore_session = self.v_session.get()
        s.watch_files = self.v_watch.get()
        try:
            s.syntax_limit_mb = int(self.v_limit.get().split()[0])
        except (ValueError, IndexError):
            pass
        s.remember_window = self.v_remember.get()
        s.check_updates_on_startup = self.v_updates.get()
        return Settings.from_dict(s.to_dict())   # validates and clamps

    def apply(self):
        self.work = self._collect()
        self.app.apply_settings(self.work)
        self._build()          # re-skin this window with the new theme and fonts
        self.win.grab_set()

    def ok(self):
        self.work = self._collect()
        self.app.apply_settings(self.work)
        self.win.destroy()

    def cancel(self):
        self.win.destroy()

    def reset(self):
        keep = self.work
        fresh = Settings()
        fresh.window_geometry, fresh.window_zoomed = keep.window_geometry, keep.window_zoomed
        # Paths and recents are not look-and-feel, so they stay when you reset the rest.
        fresh.last_folder, fresh.text_zoom = keep.last_folder, keep.text_zoom
        fresh.recent_files, fresh.session_tabs = list(keep.recent_files), list(keep.session_tabs)
        fresh.session_active = keep.session_active
        self.work = fresh
        self._build(first=False)


class AboutDialog:
    def __init__(self, app):
        self.app = app
        win = self.win = tk.Toplevel(app.root)
        win.title(f"About {APP_NAME}")
        win.configure(bg=T.VOID_PANEL)
        win.transient(app.root)
        win.resizable(True, True)
        win.bind("<Escape>", lambda e: win.destroy())
        win.bind("<Return>", lambda e: win.destroy())
        win.bind("<KP_Enter>", lambda e: win.destroy())
        style_titlebar(win, T.is_dark(T.VOID))
        shell = tk.Frame(win, bg=T.VOID_PANEL)
        shell.pack(fill="both", expand=True)

        bar = tk.Frame(shell, bg=T.VOID_PANEL)
        bar.pack(side="bottom", fill="x", padx=px(26), pady=(px(8), px(16)))
        self.footer = bar
        self.btn_close = FlatButton(bar, "Close", win.destroy, kind="primary", font=app.f_btn, padx=22)
        self.btn_close.pack(side="right")
        FlatButton(bar, "Check for updates", app.check_updates_manual, font=app.f_btn).pack(side="right", padx=px(8))
        FlatButton(bar, "Copy details", self.copy, kind="ghost", font=app.f_small).pack(side="left")

        scroll = ScrollArea(shell, bg=T.VOID_PANEL)
        scroll.pack(fill="both", expand=True, padx=px(26), pady=(px(22), 0))
        c = scroll.body

        head = tk.Frame(c, bg=T.VOID_PANEL)
        head.pack(fill="x")
        self._logo = logo_image(px(64), master=win)
        if self._logo is not None:
            tk.Label(head, image=self._logo, bg=T.VOID_PANEL).pack(side="left", padx=(0, px(14)))
        t = tk.Frame(head, bg=T.VOID_PANEL)
        t.pack(side="left")
        tk.Label(t, text=APP_NAME, bg=T.VOID_PANEL, fg=T.GOLD, font=app.f_title, anchor="w").pack(anchor="w")
        tk.Label(t, text=f"Version {APP_VERSION}", bg=T.VOID_PANEL, fg=T.TEXT, font=app.f_body, anchor="w").pack(anchor="w")

        tk.Label(c, text="Read and edit text files in plain, syntax-coloured or rendered (Markdown) view, with tabs.\n"
                         "A file only changes when you press Save. Everything runs on this PC.",
                 bg=T.VOID_PANEL, fg=T.TEXT_MUTED, font=app.f_small, justify="left", anchor="w",
                 wraplength=px(520)).pack(fill="x", pady=(px(14), px(10)))

        grid = tk.Frame(c, bg=T.VOID_PANEL)
        grid.pack(fill="x")
        rows = [("Licence", f"{APP_LICENSE} · {APP_COPYRIGHT}"),
                ("Colouring", "Pygments (BSD licence)"),
                ("Markdown", "mistune (BSD licence)"),
                ("Open files", app.files_summary()),
                ("Settings file", config.config_path()),
                ("Display", app.display_summary())]
        for i, (k, v) in enumerate(rows):
            tk.Label(grid, text=k, bg=T.VOID_PANEL, fg=T.TEXT_MUTED, font=app.f_small, anchor="nw").grid(
                row=i, column=0, sticky="nw", pady=px(2), padx=(0, px(14)))
            tk.Label(grid, text=v, bg=T.VOID_PANEL, fg=T.TEXT, font=app.f_small, anchor="w", justify="left",
                     wraplength=px(430)).grid(row=i, column=1, sticky="w", pady=px(2))

        links = tk.Frame(c, bg=T.VOID_PANEL)
        links.pack(fill="x", pady=(px(14), 0))
        Link(links, "GitHub: Napistu69/TekTribe-Text-Viewer", URL_GITHUB, app.f_body, bg=T.VOID_PANEL).pack(anchor="w")
        Link(links, "overseer.ae", URL_OVERSEER, app.f_body, bg=T.VOID_PANEL).pack(anchor="w", pady=(px(2), 0))
        size_scroll_dialog(win, scroll, bar, parent=app.root)
        scaling.clamp_when_mapped(win)
        win.grab_set()

    def copy(self):
        app = self.app
        text = "\n".join([f"{APP_NAME} {APP_VERSION}", f"Open files: {app.files_summary()}",
                          f"Settings file: {config.config_path()}", f"Display: {app.display_summary()}",
                          f"Python {sys.version.split()[0]}, Tk {tk.TkVersion}"])
        self.win.clipboard_clear()
        self.win.clipboard_append(text)


class GoToDialog:
    """Tiny 'Go to line' window."""

    def __init__(self, app, total: int, current: int):
        self.app, self.total = app, max(1, total)
        win = self.win = tk.Toplevel(app.root)
        win.title("Go to line")
        win.configure(bg=T.VOID_PANEL)
        win.transient(app.root)
        win.resizable(False, False)
        style_titlebar(win, T.is_dark(T.VOID))
        self.result: int | None = None
        c = tk.Frame(win, bg=T.VOID_PANEL)
        c.pack(padx=px(18), pady=px(14))
        tk.Label(c, text=f"Line number (1 – {self.total:,})", bg=T.VOID_PANEL, fg=T.TEXT_MUTED, font=app.f_small).pack(anchor="w")
        self.var = tk.StringVar(win, value=str(current))
        self.entry = app.entry(c, self.var, width=14)
        self.entry.pack(fill="x", pady=(px(6), px(4)), ipady=px(3))
        self.note = tk.Label(c, text="", bg=T.VOID_PANEL, fg=T.AMBER, font=app.f_small, anchor="w")
        self.note.pack(fill="x")
        row = tk.Frame(c, bg=T.VOID_PANEL)
        row.pack(fill="x", pady=(px(10), 0))
        FlatButton(row, "Go", self.ok, kind="primary", font=app.f_btn, padx=20).pack(side="right")
        FlatButton(row, "Cancel", self.cancel, kind="ghost", font=app.f_btn).pack(side="right", padx=px(8))
        win.bind("<Return>", lambda e: self.ok())
        win.bind("<KP_Enter>", lambda e: self.ok())
        win.bind("<Escape>", lambda e: self.cancel())
        win.protocol("WM_DELETE_WINDOW", self.cancel)
        center_over(win, app.root)
        scaling.clamp_when_mapped(win)
        win.grab_set()
        self.entry.focus_set()
        self.entry.selection_range(0, "end")

    def ok(self):
        raw = self.var.get().strip().replace(",", "")
        if not raw.isdigit() or int(raw) < 1:
            self.note.config(text="Type a whole number, 1 or more.")
            return
        n = min(int(raw), self.total)
        self.result = n
        self.win.destroy()
        self.app.goto_line(n)

    def cancel(self):
        self.win.destroy()


class SaveChangesDialog:
    """'Save changes to notes.txt?' with Save / Don't save / Cancel, in the app's own colours and scale.

    Call .run() to wait for the answer: "save", "discard" or "cancel" (closing the window or Escape = cancel).
    """

    def __init__(self, app, name: str, detail: str = ""):
        self.app = app
        self.answer = "cancel"
        win = self.win = tk.Toplevel(app.root)
        win.title("Unsaved changes")
        win.configure(bg=T.VOID_PANEL)
        win.transient(app.root)
        win.resizable(False, False)
        style_titlebar(win, T.is_dark(T.VOID))
        c = tk.Frame(win, bg=T.VOID_PANEL)
        c.pack(padx=px(22), pady=px(18))
        tk.Label(c, text=f"Save changes to “{name}”?", bg=T.VOID_PANEL, fg=T.GOLD, font=app.f_cta,
                 anchor="w").pack(anchor="w")
        tk.Label(c, text=detail or "If you don't save, your changes will be lost.", bg=T.VOID_PANEL, fg=T.TEXT,
                 font=app.f_body, anchor="w", justify="left", wraplength=px(420)).pack(anchor="w", pady=(px(6), 0))
        row = tk.Frame(c, bg=T.VOID_PANEL)
        row.pack(fill="x", pady=(px(16), 0))
        self.btn_save = FlatButton(row, "Save", lambda: self.done("save"), kind="primary", font=app.f_btn, padx=20)
        self.btn_save.pack(side="right")
        self.btn_discard = FlatButton(row, "Don't save", lambda: self.done("discard"), kind="secondary", font=app.f_btn)
        self.btn_discard.pack(side="right", padx=px(8))
        self.btn_cancel = FlatButton(row, "Cancel", lambda: self.done("cancel"), kind="ghost", font=app.f_btn)
        self.btn_cancel.pack(side="right")
        win.bind("<Return>", lambda e: self.done("save"))
        win.bind("<KP_Enter>", lambda e: self.done("save"))
        win.bind("<Escape>", lambda e: self.done("cancel"))
        win.protocol("WM_DELETE_WINDOW", lambda: self.done("cancel"))
        center_over(win, app.root)
        scaling.clamp_when_mapped(win)
        win.focus_set()

    def done(self, answer: str):
        self.answer = answer
        try:
            self.win.grab_release()
        except tk.TclError:
            pass
        self.win.destroy()

    def run(self) -> str:
        try:
            self.win.grab_set()
        except tk.TclError:
            pass
        self.app.root.wait_window(self.win)
        return self.answer
