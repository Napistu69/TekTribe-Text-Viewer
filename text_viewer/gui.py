"""Tk window for the TekTribe Text Viewer: header, tabs, view bar, find bar, text area, status bar."""
from __future__ import annotations

import os
import re
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from tkinter import filedialog, messagebox, ttk

from . import APP_NAME, APP_VERSION, URL_GITHUB, URL_OVERSEER, config, scaling, updates, writer
from . import gcguard
from . import highlight as H
from . import render
from . import theme as T
from .dialogs import AboutDialog, GoToDialog, SaveChangesDialog, SettingsDialog, style_titlebar
from .docview import BINARY, ERROR, LOADING, READY, DocView, path_key
from .reader import MB, UTF8
from .scaling import hair, px
from .settings import RECENT_MAX, ZOOM_MAX, ZOOM_MIN, Settings
from .widgets import FlatButton, Link, logo_image

UI_FONTS = ["Segoe UI Variable Text", "Segoe UI", "Inter", "Noto Sans", "DejaVu Sans"]
MONO_FONTS = ["Cascadia Mono", "Consolas", "JetBrains Mono", "DejaVu Sans Mono", "Liberation Mono"]
COPY_ALL_LIMIT = 5 * MB
DISK_CHECK_MS = 2000
TAB_TITLE_MAX = 26
DIRTY_MARK = "● "                    # in front of a tab / window title with unsaved changes
FILE_TYPES = [("All files", "*.*"),
              ("Text and code", "*.txt *.md *.json *.yaml *.yml *.log *.py *.js *.ts *.html *.css *.xml *.ini *.toml "
                                "*.csv *.sh *.ps1 *.bat")]


def enable_windows_dpi_awareness() -> str:
    return scaling.make_dpi_aware()


def _pick_font(root, names, fallback):
    fams = set(tkfont.families(root))
    return next((n for n in names if n in fams), fallback)


def shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def middle_ellipsis(text: str, limit: int) -> str:
    if len(text) <= limit or limit < 12:
        return text
    keep = limit - 1
    return text[: keep // 3] + "…" + text[-(keep - keep // 3):]


def human_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < MB:
        return f"{n / 1024:.1f} KB"
    if n < 1024 * MB:
        return f"{n / MB:.1f} MB"
    return f"{n / (1024 * MB):.2f} GB"


_DROP_ITEM = re.compile(r"\{([^}]*)\}|(\S+)")


def split_drop(data: str) -> list[str]:
    """Split a drag-and-drop payload into paths.

    Names with spaces arrive wrapped in {braces}. Tcl's own list splitter would also treat every backslash as an
    escape, which wrecks Windows paths like C:\\Users\\Nefs\\notes.txt, so the payload is read by hand instead.
    """
    data = data.strip()
    if not data:
        return []
    if os.path.exists(data):                       # one path, spaces and all, arrived without braces
        return [data]
    return [a or b for a, b in _DROP_ITEM.findall(data)]


class App:
    def __init__(self, root: tk.Tk, settings: Settings | None = None, open_paths=(), restore: bool = True):
        self.root = root
        self.settings = settings or Settings.load()
        self.docs: list[DocView] = []
        self.active: DocView | None = None
        self.closed_stack: list[str] = []
        self.status_msg = ""
        self.update_result: updates.UpdateResult | None = None
        self._checking = False
        self._flash_job = None
        self._find_job = None
        self._watch_job = None
        self.find_visible = False
        self.dnd_ok = False
        self.ask_open = self._ask_open_native            # tests replace these four, so nothing blocks
        self.ask_save_as = self._ask_save_as_native
        self.ask_unsaved = self._ask_unsaved_native
        self.confirm = self._confirm_native
        self.tab_widgets: dict = {}
        self.missing_from_session = 0
        self._session_job = None

        self.settings.apply_theme()
        self.factor = scaling.resolve(root, self.settings.ui_scale)
        scaling.apply_to_tk(root, self.factor)
        self.f_body = self.f_small = self.f_head = self.f_title = self.f_btn = self.f_cta = self.f_text = None
        self.r_fonts: dict = {}
        self._fonts()
        self._init_vars()
        self._styles()
        root.title(f"{APP_NAME}  ·  v{APP_VERSION}")
        root.configure(bg=T.VOID)
        self._icon()
        self.top = tk.Frame(root, bg=T.VOID)
        self.status_frame = tk.Frame(root, bg=T.VOID)
        self.doc_host = tk.Frame(root, bg=T.VOID_PANEL)
        self.top.pack(side="top", fill="x")
        self.status_frame.pack(side="bottom", fill="x")
        self.doc_host.pack(side="top", fill="both", expand=True)
        self.empty = tk.Frame(self.doc_host, bg=T.VOID_PANEL)
        self._build_chrome()
        self._place_window(first=True)
        scaling.clamp_when_mapped(root)
        style_titlebar(root, T.is_dark(T.VOID))
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._bind_keys()
        self._setup_dnd()
        self.refresh_all()
        self._schedule_watch()
        self._startup(open_paths, restore)
        if self.settings.check_updates_on_startup:
            self.root.after(1500, lambda: self.check_updates(manual=False))

    # ------------------------------------------------------------------ setup
    def _fonts(self):
        s = self.settings
        families = set(tkfont.families(self.root))
        self.default_family = _pick_font(self.root, UI_FONTS, "TkDefaultFont")
        family = s.font_family if s.font_family in families else self.default_family
        self.mono_family = _pick_font(self.root, MONO_FONTS, "TkFixedFont")
        tfam = s.text_font if s.text_font in families else self.mono_family
        n = s.font_size
        specs = {
            "f_body": dict(family=family, size=n), "f_small": dict(family=family, size=max(7, n - 1)),
            "f_head": dict(family=family, size=max(7, n - 1), weight="bold"),
            "f_title": dict(family=family, size=n + 6, weight="bold"), "f_btn": dict(family=family, size=n, weight="bold"),
            "f_cta": dict(family=family, size=n + 2, weight="bold"),
            "f_text": dict(family=tfam, size=max(5, n + 1 + s.text_zoom)),
        }
        for name, spec in specs.items():
            font = getattr(self, name)
            if font is None:
                setattr(self, name, tkfont.Font(root=self.root, **spec))
            else:
                font.configure(**spec)
        # Fonts for the Rendered view: body text in the interface font at the same size as the file text (so zoom
        # moves both), headings in bold at larger sizes, code in the text font.
        base = max(5, n + 1 + s.text_zoom)
        rspecs = {
            "body": dict(family=family, size=base), "b": dict(family=family, size=base, weight="bold"),
            "i": dict(family=family, size=base, slant="italic"),
            "bi": dict(family=family, size=base, weight="bold", slant="italic"),
            "code": dict(family=tfam, size=max(5, base - 1)),
            "code_b": dict(family=tfam, size=max(5, base - 1), weight="bold"),
            "tiny": dict(family=family, size=max(2, round(base * 0.4))),
            "rule": dict(family=family, size=-max(2, px(2))),
        }
        for level, mult in zip(range(1, 7), (1.9, 1.55, 1.3, 1.12, 1.0, 0.92)):
            rspecs[f"h{level}"] = dict(family=family, size=max(6, round(base * mult)), weight="bold")
        for name, spec in rspecs.items():
            font = self.r_fonts.get(name)
            if font is None:
                self.r_fonts[name] = tkfont.Font(root=self.root, **spec)
            else:
                font.configure(**spec)

    def _init_vars(self):
        self.find_var = tk.StringVar(self.root)
        self.case_var = tk.BooleanVar(self.root, value=False)
        self.lang_var = tk.StringVar(self.root)
        self.wrap_var = tk.BooleanVar(self.root, value=self.settings.word_wrap)
        self.lines_var = tk.BooleanVar(self.root, value=self.settings.line_numbers)

    def _styles(self):
        st = ttk.Style(self.root)
        st.theme_use("clam")
        arrow = px(16)
        st.configure(".", background=T.VOID_PANEL, foreground=T.TEXT, fieldbackground=T.VOID_RAISED,
                     bordercolor=T.VOID_LINE, lightcolor=T.VOID_LINE, darkcolor=T.VOID_LINE, troughcolor=T.VOID_RAISED,
                     focuscolor=T.TEAL, selectbackground=T.TEAL_DIM, selectforeground=T.ICE, font=self.f_body)
        for orient in ("Vertical", "Horizontal"):
            st.configure(f"{orient}.TScrollbar", background=T.VOID_LINE, troughcolor=T.VOID, arrowcolor=T.TEXT_MUTED,
                         bordercolor=T.VOID, gripcount=0, arrowsize=arrow)
            st.map(f"{orient}.TScrollbar", background=[("active", T.TEAL_DIM)])
        st.configure("TCombobox", fieldbackground=T.VOID_RAISED, background=T.VOID_RAISED, foreground=T.TEXT,
                     arrowcolor=T.CYAN, bordercolor=T.VOID_LINE, padding=px(4), arrowsize=arrow)
        st.map("TCombobox", fieldbackground=[("readonly", T.VOID_RAISED)], foreground=[("readonly", T.TEXT)],
               selectbackground=[("readonly", T.VOID_RAISED)], selectforeground=[("readonly", T.TEXT)],
               bordercolor=[("focus", T.TEAL)])
        st.configure("TSpinbox", fieldbackground=T.VOID_RAISED, background=T.VOID_RAISED, foreground=T.TEXT,
                     arrowcolor=T.CYAN, bordercolor=T.VOID_LINE, padding=px(4), arrowsize=arrow)
        st.configure("Void.TCheckbutton", background=T.VOID_PANEL, foreground=T.TEXT_MUTED, indicatorbackground=T.VOID_RAISED,
                     indicatorforeground=T.CYAN, font=self.f_small, indicatorsize=px(14), indicatormargin=px(4))
        st.map("Void.TCheckbutton", background=[("active", T.VOID_PANEL)], indicatorbackground=[("selected", T.TEAL_DIM)])
        st.configure("Bar.TCheckbutton", background=T.VOID_PANEL, foreground=T.TEXT, indicatorbackground=T.VOID_RAISED,
                     indicatorforeground=T.CYAN, font=self.f_small, indicatorsize=px(14), indicatormargin=px(4))
        st.map("Bar.TCheckbutton", background=[("active", T.VOID_PANEL)], indicatorbackground=[("selected", T.TEAL_DIM)])
        st.configure("Find.TCheckbutton", background=T.VOID_RAISED, foreground=T.TEXT, indicatorbackground=T.VOID_PANEL,
                     indicatorforeground=T.CYAN, font=self.f_small, indicatorsize=px(14), indicatormargin=px(4))
        st.map("Find.TCheckbutton", background=[("active", T.VOID_RAISED)], indicatorbackground=[("selected", T.TEAL_DIM)])
        self.root.option_add("*TCombobox*Listbox.background", T.VOID_RAISED)
        self.root.option_add("*TCombobox*Listbox.foreground", T.TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", T.TEAL_DIM)
        self.root.option_add("*TCombobox*Listbox.selectForeground", T.ICE)
        self.root.option_add("*TCombobox*Listbox.font", self.f_small)

    def _icon(self):
        here = os.path.join(getattr(sys, "_MEIPASS", config.app_dir()), "assets", "icon.png")
        try:
            self._icon_img = tk.PhotoImage(master=self.root, file=here)
            self.root.iconphoto(True, self._icon_img)
        except Exception:
            pass

    def entry(self, parent, var, **kw):
        return tk.Entry(parent, textvariable=var, bg=T.VOID_RAISED, fg=T.TEXT, insertbackground=T.CYAN,
                        relief="flat", highlightthickness=hair(), highlightbackground=T.VOID_LINE, highlightcolor=T.TEAL,
                        font=self.f_body, disabledbackground=T.VOID_PANEL, readonlybackground=T.VOID_PANEL, **kw)

    def auto_percent(self) -> int:
        return int(round(scaling.auto_factor(self.root) * 100))

    def files_summary(self) -> str:
        n = len(self.docs)
        return "none open" if not n else f"{n} open"

    def display_summary(self) -> str:
        mode = "Auto" if not self.settings.ui_scale else "manual"
        dpi = scaling.detect_dpi(self.root)
        wx, wy, ww, wh = scaling.work_area(self.root)
        dnd = "drag and drop on" if self.dnd_ok else "drag and drop unavailable"
        return (f"UI scale {self.factor * 100:.0f}% ({mode}), system {dpi:.0f} DPI, "
                f"screen {self.root.winfo_screenwidth()}x{self.root.winfo_screenheight()}, work area {ww}x{wh}; {dnd}")

    # ------------------------------------------------------------------ chrome (everything except the open files)
    def _build_chrome(self):
        for fr in (self.top, self.status_frame):
            for w in fr.winfo_children():
                w.destroy()
        self.root.configure(bg=T.VOID)
        self.top.configure(bg=T.VOID)
        self.status_frame.configure(bg=T.VOID)
        self.doc_host.configure(bg=T.VOID_PANEL)
        self._build_header()
        self._build_tabbar()
        self._build_viewbar()
        self.findbar = tk.Frame(self.top, bg=T.VOID_RAISED, highlightthickness=hair(), highlightbackground=T.VOID_LINE)
        self._build_findbar()
        if self.find_visible:
            self.findbar.pack(side="top", fill="x")
        self._build_status()
        self._build_empty()
        for d in self.docs:
            d.restyle()
        self._paint_tabs()

    def _build_header(self):
        h = tk.Frame(self.top, bg=T.VOID)
        h.pack(side="top", fill="x", padx=px(12), pady=(px(8), px(6)))
        self._logo = logo_image(px(30), master=self.root)
        if self._logo is not None:
            tk.Label(h, image=self._logo, bg=T.VOID).pack(side="left", padx=(0, px(10)))
        tk.Label(h, text=APP_NAME.replace("TekTribe ", "TekTribe  "), bg=T.VOID, fg=T.GOLD, font=self.f_cta).pack(side="left")
        self.btn_file = FlatButton(h, "File ▾", self.file_menu_popup, kind="primary", font=self.f_btn)
        self.btn_file.pack(side="left", padx=(px(18), px(6)))
        self.btn_edit = FlatButton(h, "Edit ▾", self.edit_menu_popup, font=self.f_btn)
        self.btn_edit.pack(side="left", padx=(0, px(6)))
        self.btn_save = FlatButton(h, "Save", self.save_active, kind="secondary", font=self.f_btn)
        self.btn_save.pack(side="left", padx=(0, px(6)))
        self.btn_recent = FlatButton(h, "Recent ▾", self.recent_menu, font=self.f_btn)
        self.btn_recent.pack(side="left")
        self.update_lbl = Link(h, "", URL_GITHUB, self.f_small, bg=T.VOID, command=self._open_release_page)
        self.update_lbl.pack(side="left", padx=px(14))
        FlatButton(h, "About", self.open_about, kind="bare", font=self.f_btn).pack(side="right")
        FlatButton(h, "Settings", self.open_settings, kind="secondary", font=self.f_btn).pack(side="right", padx=px(6))
        self._paint_update_label()
        tk.Frame(self.top, bg=T.VOID_LINE, height=hair()).pack(side="top", fill="x")

    def _build_tabbar(self):
        self.tabbar = tk.Frame(self.top, bg=T.VOID)
        self.tabbar.pack(side="top", fill="x")
        right = tk.Frame(self.tabbar, bg=T.VOID)
        right.pack(side="right")
        self.btn_tabs = FlatButton(right, "▾", self.tab_list_menu, kind="bare", font=self.f_btn, padx=10, pady=4)
        self.btn_tabs.pack(side="right", padx=px(4))
        self.tab_canvas = tk.Canvas(self.tabbar, bg=T.VOID, highlightthickness=0, bd=0, height=px(36))
        self.tab_canvas.pack(side="left", fill="x", expand=True)
        self.tab_inner = tk.Frame(self.tab_canvas, bg=T.VOID)
        self._tab_win = self.tab_canvas.create_window((0, 0), window=self.tab_inner, anchor="nw")
        self.tab_inner.bind("<Configure>", self._tabs_configure)
        self.tab_canvas.bind("<Configure>", lambda e: self._tabs_configure())
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.tab_canvas.bind(seq, self._tabs_wheel)
            self.tab_inner.bind(seq, self._tabs_wheel)
        self.tab_widgets = {}

    def _build_viewbar(self):
        bar = self.viewbar = tk.Frame(self.top, bg=T.VOID_PANEL)
        bar.pack(side="top", fill="x")
        inner = tk.Frame(bar, bg=T.VOID_PANEL)
        inner.pack(side="top", fill="x", padx=px(12), pady=px(6))
        seg = tk.Frame(inner, bg=T.VOID_PANEL)
        seg.pack(side="left")
        self.btn_plain = FlatButton(seg, "Plain", lambda: self.set_view(False), kind="ghost", font=self.f_btn, padx=14, pady=4)
        self.btn_syntax = FlatButton(seg, "Syntax", lambda: self.set_view(True), kind="ghost", font=self.f_btn, padx=14, pady=4)
        self.btn_rendered = FlatButton(seg, "Rendered", lambda: self.set_view("rendered"), kind="ghost", font=self.f_btn,
                                       padx=14, pady=4)
        self.btn_plain.pack(side="left")
        self.btn_syntax.pack(side="left", padx=(px(2), 0))
        self.btn_rendered.pack(side="left", padx=(px(2), 0))
        tk.Label(inner, text="Language", bg=T.VOID_PANEL, fg=T.TEXT_MUTED, font=self.f_small).pack(side="left", padx=(px(16), px(6)))
        self.cb_lang = ttk.Combobox(inner, textvariable=self.lang_var, values=H.language_choices(), state="readonly",
                                    width=22, font=self.f_small)
        self.cb_lang.pack(side="left")
        self.cb_lang.bind("<<ComboboxSelected>>", self._on_lang_picked)
        self.chk_wrap = ttk.Checkbutton(inner, text="Wrap", variable=self.wrap_var, style="Bar.TCheckbutton",
                                        command=self.toggle_wrap)
        self.chk_wrap.pack(side="left", padx=(px(16), 0))
        self.chk_lines = ttk.Checkbutton(inner, text="Line numbers", variable=self.lines_var, style="Bar.TCheckbutton",
                                         command=self.toggle_lines)
        self.chk_lines.pack(side="left", padx=(px(8), 0))
        right = tk.Frame(inner, bg=T.VOID_PANEL)
        right.pack(side="right")
        self.btn_copy = FlatButton(right, "Copy", self.copy_action, kind="ghost", font=self.f_small, padx=10, pady=4)
        self.btn_copy.pack(side="right", padx=(px(6), 0))
        self.btn_reload = FlatButton(right, "Reload", self.reload_active, kind="ghost", font=self.f_small, padx=10, pady=4)
        self.btn_reload.pack(side="right", padx=(px(6), 0))
        FlatButton(right, "A+", lambda: self.zoom(1), kind="ghost", font=self.f_small, padx=8, pady=4).pack(side="right", padx=(px(6), 0))
        FlatButton(right, "A−", lambda: self.zoom(-1), kind="ghost", font=self.f_small, padx=8, pady=4).pack(side="right", padx=(px(6), 0))
        FlatButton(right, "Go to line", self.goto_dialog, kind="ghost", font=self.f_small, padx=10, pady=4).pack(side="right", padx=(px(6), 0))
        FlatButton(right, "Find", self.open_find, kind="ghost", font=self.f_small, padx=10, pady=4).pack(side="right", padx=(px(6), 0))
        tk.Frame(self.top, bg=T.VOID_LINE, height=hair()).pack(side="top", fill="x")

    def _build_findbar(self):
        f = self.findbar
        for w in f.winfo_children():
            w.destroy()
        row = tk.Frame(f, bg=T.VOID_RAISED)
        row.pack(fill="x", padx=px(12), pady=px(6))
        tk.Label(row, text="Find", bg=T.VOID_RAISED, fg=T.TEXT_MUTED, font=self.f_small).pack(side="left", padx=(0, px(8)))
        self.find_entry = self.entry(row, self.find_var, width=30)
        self.find_entry.pack(side="left", ipady=px(2))
        self.find_entry.bind("<Return>", lambda e: self.find_step(True))
        self.find_entry.bind("<Shift-Return>", lambda e: self.find_step(False))
        self.find_entry.bind("<Escape>", lambda e: self.close_find())
        self.find_var.trace_add("write", lambda *a: self._find_typed())
        FlatButton(row, "▲ Prev", lambda: self.find_step(False), kind="secondary", font=self.f_small, padx=10, pady=3).pack(
            side="left", padx=(px(8), 0))
        FlatButton(row, "▼ Next", lambda: self.find_step(True), kind="secondary", font=self.f_small, padx=10, pady=3).pack(
            side="left", padx=(px(4), 0))
        ttk.Checkbutton(row, text="Match case", variable=self.case_var, style="Find.TCheckbutton",
                        command=self._find_typed).pack(side="left", padx=(px(12), 0))
        self.find_lbl = tk.Label(row, text="", bg=T.VOID_RAISED, fg=T.TEXT_MUTED, font=self.f_small)
        self.find_lbl.pack(side="left", padx=px(12))
        FlatButton(row, "✕", self.close_find, kind="bare", font=self.f_small, padx=8, pady=2).pack(side="right")

    def _build_status(self):
        sf = self.status_frame
        tk.Frame(sf, bg=T.VOID_LINE, height=hair()).pack(side="top", fill="x")
        bar = tk.Frame(sf, bg=T.VOID)
        bar.pack(side="top", fill="x", padx=px(12), pady=px(5))
        self.st_right = tk.Frame(bar, bg=T.VOID)
        self.st_right.pack(side="right")
        self.st_left = tk.Label(bar, text="", bg=T.VOID, fg=T.TEXT_MUTED, font=self.f_small, anchor="w")
        self.st_left.pack(side="left", fill="x", expand=True)
        self.st_labels = {}
        for key in ("edited", "pos", "lines", "size", "encoding", "newline", "language", "view"):
            lab = tk.Label(self.st_right, text="", bg=T.VOID, fg=T.TEXT, font=self.f_small)
            lab.pack(side="left", padx=(px(14), 0))
            self.st_labels[key] = lab
        self.st_labels["edited"].config(fg=T.AMBER)
        self._st_left_width = 0
        self._painting_status = False
        self.st_left.bind("<Configure>", self._on_status_resize)

    def _build_empty(self):
        e = self.empty
        for w in e.winfo_children():
            w.destroy()
        e.configure(bg=T.VOID_PANEL)
        box = tk.Frame(e, bg=T.VOID_PANEL)
        box.place(relx=0.5, rely=0.38, anchor="center")
        tk.Label(box, text="Open a text file to begin", bg=T.VOID_PANEL, fg=T.GOLD, font=self.f_title).pack()
        hint = "Press Ctrl+O, click Open…" + (", or drag files onto this window." if self.dnd_ok else ".")
        tk.Label(box, text=hint + "\nCtrl+N starts a new file. A file only changes when you press Save.",
                 bg=T.VOID_PANEL, fg=T.TEXT_MUTED, font=self.f_body, justify="center").pack(pady=(px(8), px(14)))
        btns = tk.Frame(box, bg=T.VOID_PANEL)
        btns.pack()
        FlatButton(btns, "Open…", self.open_dialog, kind="primary", font=self.f_cta, padx=24, pady=8).pack(side="left")
        FlatButton(btns, "New file", self.new_file, kind="secondary", font=self.f_cta, padx=24, pady=8).pack(
            side="left", padx=(px(10), 0))
        self.empty_recent = tk.Frame(box, bg=T.VOID_PANEL)
        self.empty_recent.pack(pady=(px(18), 0))
        self._paint_empty_recent()

    def _paint_empty_recent(self):
        for w in self.empty_recent.winfo_children():
            w.destroy()
        files = [p for p in self.settings.recent_files if os.path.isfile(p)][:5]
        if not files:
            return
        tk.Label(self.empty_recent, text="Recent files", bg=T.VOID_PANEL, fg=T.TEXT_MUTED, font=self.f_small).pack(pady=(0, px(4)))
        for p in files:
            Link(self.empty_recent, middle_ellipsis(p, 70), p, self.f_body, bg=T.VOID_PANEL,
                 command=lambda p=p: self.open_paths([p])).pack(anchor="w")

    # ------------------------------------------------------------------ keys
    def _bind_keys(self):
        r = self.root
        for seq, fn in self._shortcuts():
            r.bind(seq, lambda e, fn=fn: fn())
        r.bind("<Control-Tab>", lambda e: self.cycle(1) or "break")
        r.bind("<Control-Shift-Tab>", lambda e: self.cycle(-1) or "break")
        try:
            r.bind("<Control-ISO_Left_Tab>", lambda e: self.cycle(-1) or "break")     # Shift+Tab on X11
        except tk.TclError:
            pass
        r.bind("<Control-Next>", lambda e: self.cycle(1))
        r.bind("<Control-Prior>", lambda e: self.cycle(-1))
        r.bind("<F3>", lambda e: self.find_step(True))
        r.bind("<Shift-F3>", lambda e: self.find_step(False))
        for seq in ("<Control-plus>", "<Control-equal>", "<Control-KP_Add>"):
            r.bind(seq, lambda e: self.zoom(1))
        for seq in ("<Control-minus>", "<Control-KP_Subtract>"):
            r.bind(seq, lambda e: self.zoom(-1))
        r.bind("<Control-0>", lambda e: self.zoom_reset())
        r.bind("<F5>", lambda e: self.reload_active())
        r.bind("<Alt-z>", lambda e: self.toggle_wrap(flip=True))
        r.bind("<Alt-f>", lambda e: self.file_menu_popup())
        r.bind("<Alt-e>", lambda e: self.edit_menu_popup())
        r.bind("<Control-comma>", lambda e: self.open_settings())
        r.bind("<F1>", lambda e: self.open_about())

    def _shortcuts(self):
        """App shortcuts that also go on each text area (ahead of Tk's own text keys, so e.g. Ctrl+O never
        types a line break into the file before the Open window shows)."""
        return [
            ("<Control-n>", self.new_file), ("<Control-o>", self.open_dialog), ("<Control-s>", self.save_active),
            ("<Control-Shift-S>", self.save_as_active), ("<Control-Shift-s>", self.save_as_active),
            ("<Control-w>", self.close_active), ("<Control-Shift-T>", self.reopen_closed),
            ("<Control-Shift-H>", self.toggle_view), ("<Control-Shift-h>", self.toggle_view),
            ("<Control-Shift-R>", self.toggle_rendered), ("<Control-Shift-r>", self.toggle_rendered),
            ("<Control-f>", self.open_find), ("<Control-g>", self.goto_dialog), ("<Control-r>", self.reload_active),
        ]

    def _bind_doc_keys(self, doc):
        for seq, fn in self._shortcuts():
            doc.text.bind(seq, lambda e, fn=fn: (fn(), "break")[1])
            doc.rtext.bind(seq, lambda e, fn=fn: (fn(), "break")[1])

    # ------------------------------------------------------------------ drag and drop (optional)
    def _setup_dnd(self):
        """Works when the optional tkinterdnd2 package is installed and the root window was made by it."""
        try:
            from tkinterdnd2 import DND_FILES
            if not hasattr(self.root, "drop_target_register"):
                return
            self._dnd_files = DND_FILES
            self.register_drop(self.root)
            self.register_drop(self.doc_host)
            self.register_drop(self.empty)
            self.dnd_ok = True
        except Exception:
            self.dnd_ok = False

    def register_drop(self, widget):
        if not self.dnd_ok and not hasattr(self, "_dnd_files"):
            return
        try:
            widget.drop_target_register(self._dnd_files)
            widget.dnd_bind("<<Drop>>", lambda e: self.on_drop(e.data))
        except Exception:
            pass

    def on_drop(self, data: str):
        paths = split_drop(data)
        files = [p for p in paths if os.path.isfile(p)]
        folders = [p for p in paths if os.path.isdir(p)]
        if files:
            self.open_paths(files)
        if folders and not files:
            self.flash("That's a folder. Drop the files themselves to open them.")
        return "copy"

    # ------------------------------------------------------------------ opening
    def _startup(self, open_paths, restore: bool):
        s = self.settings
        want_active = None
        if restore and s.restore_session and s.session_tabs:
            existing = [p for p in s.session_tabs if os.path.isfile(p)]
            self.missing_from_session = len(s.session_tabs) - len(existing)
            active_key = path_key(s.session_active) if s.session_active else None
            for p in existing:
                is_active = active_key is not None and path_key(p) == active_key
                self._add_doc(p, load=is_active or (active_key is None and p == existing[-1]))
                if is_active:
                    want_active = path_key(p)
            if self.missing_from_session:
                n = self.missing_from_session
                self.flash(f"{n} file{'s' if n != 1 else ''} from last time {'were' if n != 1 else 'was'} not found and left out.", 6000)
        paths = [p for p in open_paths if p]
        if paths:
            self.open_paths(paths)
        elif self.docs:
            target = next((d for d in self.docs if d.key == want_active), self.docs[-1])
            self.select(target)

    def _ask_open_native(self):
        return filedialog.askopenfilenames(
            parent=self.root, title="Open text files", initialdir=self.settings.last_folder or None,
            filetypes=FILE_TYPES)

    def open_dialog(self):
        paths = self.ask_open()
        if paths:
            self.settings.last_folder = os.path.dirname(paths[0])
            self.open_paths(list(paths))

    def open_paths(self, paths, focus: bool = True):
        """Open each file in its own tab. A file that is already open just gets focus.
        An untouched, empty new tab that is on screen makes way for the file, as in Notepad++."""
        blank = self.active if self.active is not None and self._is_blank(self.active) else None
        last = None
        for p in paths:
            if not p:
                continue
            key = path_key(p)
            doc = next((d for d in self.docs if d.key == key), None)
            if doc is None:
                doc = self._add_doc(p, load=True)
            last = doc
        if last is not None and focus:
            self.select(last)
        if blank is not None and last is not None and blank is not last:
            self.close(blank)
        return last

    @staticmethod
    def _is_blank(doc) -> bool:
        return not doc.path and not doc.dirty and doc.state == READY and not doc.text.get("1.0", "1.1")

    def _add_doc(self, path: str | None, load: bool) -> DocView:
        doc = DocView(self.doc_host, self, path)
        doc.deferred = not load
        self.docs.append(doc)
        self.register_drop(doc)
        self.register_drop(doc.text)
        self.register_drop(doc.rtext)
        self._bind_doc_keys(doc)
        self._add_tab(doc)
        if load:
            doc.load()
        self.save_session(immediate=False)
        return doc

    def on_doc_ready(self, doc: DocView):
        if doc.path:
            self.settings.remember_file(doc.path)
        self.save_session(immediate=False)   # remember in memory now; write the file in the background
        self._paint_empty_recent()

    # ------------------------------------------------------------------ new, save, save as, unsaved changes
    def new_file(self) -> DocView:
        """Ctrl+N: a new, empty tab called Untitled, in the Plain view, ready to type in."""
        doc = self._add_doc(None, load=True)
        self.select(doc)
        return doc

    def save_active(self) -> bool:
        return self.save_doc(self.active) if self.active else False

    def save_as_active(self) -> bool:
        return self.save_doc(self.active, save_as=True) if self.active else False

    def save_doc(self, doc: DocView, save_as: bool = False) -> bool:
        """Save a tab (Ctrl+S), or pick a new name first (Save As, Ctrl+Shift+S, and the first save of a new file).
        True when the file was written."""
        if doc is None or doc not in self.docs:
            return False
        reason = doc.edit_block_reason()
        if reason:
            self.flash(reason, 6000)
            return False
        path = doc.path
        if path and not save_as and not doc.dirty and os.path.exists(path):
            self.flash("No changes to save.")                    # leave the file (and its modified time) alone
            return True
        if save_as or not path:
            path = self.ask_save_as(doc)
            if not path:
                return False
            path = os.path.abspath(path)
            other = next((d for d in self.docs if d is not doc and d.key == path_key(path)), None)
            if other is not None:
                self.flash(f"“{os.path.basename(path)}” is open in another tab. Close that tab first, or pick "
                           "another name.", 7000)
                return False
        if doc.info.lossy and not doc._lossy_ok:
            if not self.confirm("Save this file?",
                                f"Some bytes in “{doc.title()}” could not be read as text and show as \ufffd. "
                                "Saving writes them as \ufffd too, so those bytes will change.\n\nSave anyway?"):
                return False
            doc._lossy_ok = True
        try:
            try:
                doc.save_to(path)
            except writer.CannotEncode as exc:
                if not self.confirm("Save as UTF-8?", f"{exc}\n\nSave it as UTF-8 instead? UTF-8 can hold every "
                                    "character and opens in any modern program."):
                    return False
                doc.save_to(path, encoding=UTF8)
        except writer.SaveError as exc:
            messagebox.showerror("Couldn't save", str(exc), parent=self.root)
            return False
        self.settings.remember_file(doc.path)
        self.settings.last_folder = os.path.dirname(doc.path)
        self.save_session(immediate=False)
        self._paint_empty_recent()
        self.refresh_all()
        self.flash(f"Saved {doc.title()}.")
        return True

    def keep_or_discard(self, doc: DocView) -> bool:
        """Before a tab with unsaved changes goes away: Save / Don't save / Cancel. True = carry on closing."""
        if not doc.dirty:
            return True
        if doc is not self.active:
            self.select(doc)
        answer = self.ask_unsaved(doc)
        if answer == "save":
            return self.save_doc(doc)
        return answer == "discard"

    def confirm_discard(self, doc: DocView) -> bool:
        """Reload of a tab with unsaved changes: reading the file again throws them away."""
        return self.confirm("Reload and lose your changes?",
                            f"“{doc.title()}” has changes that are not saved. Reading the file again will throw them "
                            "away.\n\nReload anyway?")

    def _ask_save_as_native(self, doc: DocView):
        name = doc.title() if doc.path else "Untitled.txt"
        folder = os.path.dirname(doc.path) if doc.path else (self.settings.last_folder or None)
        ext = os.path.splitext(name)[1] or ".txt"
        return filedialog.asksaveasfilename(parent=self.root, title="Save as", initialdir=folder, initialfile=name,
                                            defaultextension=ext, filetypes=FILE_TYPES) or ""

    def _ask_unsaved_native(self, doc: DocView) -> str:
        return SaveChangesDialog(self, doc.title()).run()

    def _confirm_native(self, title: str, message: str) -> bool:
        return bool(messagebox.askyesno(title, message, parent=self.root))

    # ------------------------------------------------------------------ File and Edit menus
    def _menu(self):
        return tk.Menu(self.root, tearoff=0, bg=T.VOID_RAISED, fg=T.TEXT, activebackground=T.TEAL_DIM,
                       activeforeground=T.ICE, font=self.f_small, disabledforeground=T.DISABLED_FG)

    def build_file_menu(self) -> tk.Menu:
        d = self.active
        has = d is not None and d.state == READY
        on = "normal" if has else "disabled"
        m = self._menu()
        m.add_command(label="New", accelerator="Ctrl+N", command=self.new_file)
        m.add_command(label="Open…", accelerator="Ctrl+O", command=self.open_dialog)
        m.add_separator()
        m.add_command(label="Save", accelerator="Ctrl+S", command=self.save_active, state=on)
        m.add_command(label="Save as…", accelerator="Ctrl+Shift+S", command=self.save_as_active, state=on)
        m.add_separator()
        m.add_command(label="Reload from disk", accelerator="F5", command=self.reload_active,
                      state="normal" if has and d.path else "disabled")
        m.add_command(label="Close tab", accelerator="Ctrl+W", command=self.close_active,
                      state="normal" if d is not None else "disabled")
        m.add_separator()
        m.add_command(label="Exit", accelerator="Alt+F4", command=self.on_close)
        return m

    def build_edit_menu(self) -> tk.Menu:
        d = self.active
        editing = "normal" if d is not None and d.is_editing() else "disabled"
        ready = "normal" if d is not None and d.state == READY else "disabled"
        m = self._menu()
        m.add_command(label="Undo", accelerator="Ctrl+Z", command=lambda: self._edit("undo"), state=editing)
        m.add_command(label="Redo", accelerator="Ctrl+Y", command=lambda: self._edit("redo"), state=editing)
        m.add_separator()
        m.add_command(label="Cut", accelerator="Ctrl+X", command=lambda: self._edit("cut"), state=editing)
        m.add_command(label="Copy", accelerator="Ctrl+C", command=lambda: self._edit("copy"), state=ready)
        m.add_command(label="Paste", accelerator="Ctrl+V", command=lambda: self._edit("paste"), state=editing)
        m.add_command(label="Select all", accelerator="Ctrl+A", command=lambda: self._edit("select_all"), state=ready)
        m.add_separator()
        m.add_command(label="Find…", accelerator="Ctrl+F", command=self.open_find, state=ready)
        m.add_command(label="Go to line…", accelerator="Ctrl+G", command=self.goto_dialog, state=ready)
        if d is not None and d.state == READY and not d.is_editing():
            m.add_separator()
            m.add_command(label=d.edit_block_reason() or "To edit, switch to the Plain or Syntax view", state="disabled")
        return m

    def _edit(self, action: str):
        d = self.active
        if d is None:
            return
        getattr(d, action)()
        d.shown.focus_set()

    def _popup_under(self, menu, button):
        menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())

    def file_menu_popup(self):
        self._popup_under(self.build_file_menu(), self.btn_file)
        return "break"

    def edit_menu_popup(self):
        self._popup_under(self.build_edit_menu(), self.btn_edit)
        return "break"

    # ------------------------------------------------------------------ tabs
    def _add_tab(self, doc: DocView):
        f = tk.Frame(self.tab_inner, bg=T.VOID_RAISED, highlightthickness=0)
        f.pack(side="left", padx=(0, px(2)), pady=(px(4), 0))
        accent = tk.Frame(f, height=px(3), bg=T.VOID_RAISED)
        accent.pack(side="top", fill="x")
        row = tk.Frame(f, bg=T.VOID_RAISED)
        row.pack(side="top")
        lab = tk.Label(row, text=shorten(doc.title(), TAB_TITLE_MAX), bg=T.VOID_RAISED, fg=T.TEXT_MUTED, font=self.f_small,
                       padx=px(10), pady=px(5), cursor="hand2")
        lab.pack(side="left")
        x = tk.Label(row, text="✕", bg=T.VOID_RAISED, fg=T.TEXT_MUTED, font=self.f_small, padx=px(6), pady=px(5), cursor="hand2")
        x.pack(side="left")
        for w in (f, accent, row, lab):
            w.bind("<Button-1>", lambda e, d=doc: self.select(d))
            w.bind("<Button-2>", lambda e, d=doc: self.close(d))
            w.bind("<Button-3>", lambda e, d=doc: self.tab_context_menu(e, d))
            w.bind("<MouseWheel>", self._tabs_wheel)
        x.bind("<Button-1>", lambda e, d=doc: self.close(d))
        x.bind("<Button-2>", lambda e, d=doc: self.close(d))
        x.bind("<Enter>", lambda e: x.config(fg=T.ERROR))
        x.bind("<Leave>", lambda e: self._paint_tabs())
        self.tab_widgets[doc] = (f, accent, row, lab, x)
        self._paint_tabs()

    def _paint_tabs(self):
        for doc, (f, accent, row, lab, x) in list(self.tab_widgets.items()):
            if not self._alive(f):                    # tab already gone (closing, rebuilt): nothing to paint
                continue
            on = doc is self.active
            bg = T.VOID_PANEL if on else T.VOID_RAISED
            for w in (f, row, lab, x):
                w.configure(bg=bg)
            accent.configure(bg=T.GOLD if on else T.VOID_RAISED)
            mark = {ERROR: "⚠ ", BINARY: "⚠ "}.get(doc.state, DIRTY_MARK if doc.dirty else "")
            lab.configure(text=mark + shorten(doc.title(), TAB_TITLE_MAX), fg=T.TEXT if on else T.TEXT_MUTED,
                          font=self.f_small)
            x.configure(fg=T.TEXT_MUTED, font=self.f_small)
        self._tabs_configure()

    def _tabs_configure(self, _e=None):
        """Size the tab strip to its labels. Guarded so setting the height cannot retrigger this forever."""
        if getattr(self, "_tabs_configuring", False):
            return
        self._tabs_configuring = True
        try:
            w, h = self.tab_inner.winfo_reqwidth(), self.tab_inner.winfo_reqheight()
            if h < 1:
                self.tab_inner.update_idletasks()
                w, h = self.tab_inner.winfo_reqwidth(), self.tab_inner.winfo_reqheight()
            if (w, h) != getattr(self, "_tab_wh", None):
                self._tab_wh = (w, h)
                self.tab_canvas.configure(scrollregion=(0, 0, w, h), height=max(h, 1))
        except tk.TclError:
            pass
        finally:
            self._tabs_configuring = False

    def _tabs_wheel(self, event):
        d = -1 if (getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0) else 1
        self.tab_canvas.xview_scroll(d * 3, "units")
        return "break"

    def _reveal_tab(self, doc):
        w = self.tab_widgets.get(doc)
        if not w:
            return
        self.tab_canvas.update_idletasks()
        f = w[0]
        total = max(1, self.tab_inner.winfo_reqwidth())
        view_w = self.tab_canvas.winfo_width()
        left, right = f.winfo_x(), f.winfo_x() + f.winfo_width()
        cur = self.tab_canvas.canvasx(0)
        if left < cur:
            self.tab_canvas.xview_moveto(left / total)
        elif right > cur + view_w:
            self.tab_canvas.xview_moveto(max(0, right - view_w) / total)

    def select(self, doc: DocView):
        if doc not in self.docs:
            return
        if self.active is not None and self.active is not doc:
            self.active.pack_forget()
        self.empty.pack_forget()
        self.active = doc
        doc.pack(fill="both", expand=True)
        if getattr(doc, "deferred", False):
            doc.deferred = False
            doc.load()
        doc.update_idletasks()
        doc._place_hsb()                      # settle the sideways scrollbar now, not 16 ms from now
        doc.schedule_gutter(immediate=True)
        doc.shown.focus_set()
        self.save_session(immediate=False)
        self._reveal_tab(doc)
        self.refresh_all()
        if self.find_visible:
            self._find_typed()

    def close(self, doc: DocView, ask: bool = True) -> bool:
        """Close a tab. With unsaved changes it asks first; False means you chose Cancel (the tab stays)."""
        if doc not in self.docs:
            return True
        if ask and not self.keep_or_discard(doc):
            return False
        i = self.docs.index(doc)
        self.docs.remove(doc)
        if doc.path:
            self.closed_stack.append(doc.path)
            del self.closed_stack[:-20]
        w = self.tab_widgets.pop(doc, None)
        if w:
            w[0].destroy()
        was_active = doc is self.active
        doc.close()
        if was_active:
            self.active = None
            if self.docs:
                self.select(self.docs[min(i, len(self.docs) - 1)])
        self.save_session(immediate=False)
        self.refresh_all()
        return True

    def close_active(self):
        if self.active:
            self.close(self.active)

    def close_others(self, keep: DocView):
        for d in [d for d in self.docs if d is not keep]:
            if not self.close(d):
                return False
        return True

    def close_all(self):
        for d in list(self.docs):
            if not self.close(d):
                return False
        return True

    def reopen_closed(self):
        while self.closed_stack:
            p = self.closed_stack.pop()
            if os.path.isfile(p):
                self.open_paths([p])
                return True
        self.flash("No closed tab to reopen.")
        return False

    def cycle(self, delta: int):
        if len(self.docs) < 2 or self.active is None:
            return
        i = (self.docs.index(self.active) + delta) % len(self.docs)
        self.select(self.docs[i])
        return "break"

    def tab_context_menu(self, event, doc):
        m = tk.Menu(self.root, tearoff=0, bg=T.VOID_RAISED, fg=T.TEXT, activebackground=T.TEAL_DIM, activeforeground=T.ICE,
                    font=self.f_small)
        m.add_command(label="Save", command=lambda: self.save_doc(doc))
        m.add_command(label="Save as…", command=lambda: self.save_doc(doc, save_as=True))
        m.add_separator()
        m.add_command(label="Close", command=lambda: self.close(doc))
        m.add_command(label="Close other tabs", command=lambda: self.close_others(doc))
        m.add_command(label="Close all tabs", command=self.close_all)
        m.add_separator()
        m.add_command(label="Copy file path", command=lambda: self._copy_to_clipboard(doc.path, "Path copied."),
                      state="normal" if doc.path else "disabled")
        m.tk_popup(event.x_root, event.y_root)

    def tab_list_menu(self):
        m = tk.Menu(self.root, tearoff=0, bg=T.VOID_RAISED, fg=T.TEXT, activebackground=T.TEAL_DIM, activeforeground=T.ICE,
                    font=self.f_small)
        if not self.docs:
            m.add_command(label="No tabs open", state="disabled")
        for d in self.docs:
            m.add_command(label=("▸ " if d is self.active else "   ") + (DIRTY_MARK if d.dirty else "") + d.title(),
                          command=lambda d=d: self.select(d))
        b = self.btn_tabs
        m.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    def recent_menu(self):
        m = tk.Menu(self.root, tearoff=0, bg=T.VOID_RAISED, fg=T.TEXT, activebackground=T.TEAL_DIM, activeforeground=T.ICE,
                    font=self.f_small)
        files = list(self.settings.recent_files)
        if not files:
            m.add_command(label="No recent files yet", state="disabled")
        for p in files:
            m.add_command(label=middle_ellipsis(p, 80), command=lambda p=p: self._open_recent(p))
        if files:
            m.add_separator()
            m.add_command(label="Clear recent files", command=self.clear_recent)
        b = self.btn_recent
        m.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    def _open_recent(self, path):
        if not os.path.isfile(path):
            self.settings.forget_file(path)
            self.settings.save()
            self.flash("That file isn't there any more. Removed it from the recent list.")
            return
        self.open_paths([path])

    def clear_recent(self):
        self.settings.recent_files = []
        self.settings.save()
        self._paint_empty_recent()

    # ------------------------------------------------------------------ view actions
    def set_view(self, view):
        """Switch the active tab: True / "syntax" = colours, False / "plain" = plain, "rendered" = formatted Markdown."""
        d = self.active
        if not d:
            return
        if view == "rendered":
            if d.state in (BINARY, ERROR):
                return
            if not d.can_render():
                self.flash("Rendered view is for Markdown files (.md, .markdown, .mdown). "
                           "For another file, set Language to Markdown first.", 6000)
                return
            if not d.set_rendered():
                return
        else:
            d.set_syntax(view is True or view == "syntax")
        if self.find_visible:
            self._find_typed()
        self.refresh_all()
        if d.state == READY:
            d.shown.focus_set()

    def toggle_view(self):
        """Ctrl+Shift+H: between Plain and Syntax (from Rendered it goes to Syntax)."""
        if self.active:
            self.set_view(True if self.active.rendered else not self.active.syntax_on)

    def toggle_rendered(self):
        """Ctrl+Shift+R: into Rendered, and back to Syntax or Plain, whichever the tab had before."""
        d = self.active
        if not d:
            return
        if d.rendered:
            self.set_view("syntax" if d.syntax_on else "plain")
        else:
            self.set_view("rendered")

    def open_link(self, url: str):
        """Open a link from the Rendered view in the browser. Only http and https; only ever called from a click."""
        if not render.safe_url(url):
            return
        try:
            webbrowser.open(url)
            self.flash("Opened in your browser.")
        except Exception:
            self.flash("Couldn't open the browser.", 5000)

    def on_view_ready(self, doc: DocView):
        """A Rendered page just finished building: redo the search so it covers the whole page."""
        if doc is self.active and self.find_visible:
            self._find_typed()
        self._paint_status()

    def toggle_wrap(self, flip: bool = False):
        if flip:
            self.wrap_var.set(not self.wrap_var.get())
        if self.active:
            self.active.set_wrap(self.wrap_var.get())

    def toggle_lines(self):
        self.settings.line_numbers = bool(self.lines_var.get())
        for d in self.docs:
            d.on_options_changed()
        self.settings.save()

    def _on_lang_picked(self, _e=None):
        name = self.lang_var.get()
        if self.active:
            self.active.set_language(name)
            self.refresh_all()

    def zoom(self, delta: int):
        s = self.settings
        s.text_zoom = max(ZOOM_MIN, min(ZOOM_MAX, s.text_zoom + delta))
        self._fonts()
        for d in self.docs:
            d.on_options_changed()
        s.save()
        self.flash(f"Text size {self.f_text.cget('size')} pt")

    def zoom_reset(self):
        self.settings.text_zoom = 0
        self.zoom(0)

    def reload_active(self):
        if self.active and self.active.state != LOADING:
            self.active.reload()

    def _copy_to_clipboard(self, text: str, message: str):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.flash(message)

    def copy_action(self):
        d = self.active
        if not d or d.state != READY:
            return
        sel = d.selection()
        if sel:
            self._copy_to_clipboard(sel, f"Copied {len(sel):,} characters.")
        elif d.info and d.info.size <= COPY_ALL_LIMIT:
            text = d.whole_text()
            self._copy_to_clipboard(text, f"Copied the whole file ({len(text):,} characters).")
        else:
            self.flash("This file is big. Select the part you want, then copy.", 5000)

    # ------------------------------------------------------------------ find / go to line
    def open_find(self):
        if not self.active or self.active.state != READY:
            return
        if not self.find_visible:
            self.find_visible = True
            self.findbar.pack(side="top", fill="x")
        sel = self.active.selection()
        if sel and "\n" not in sel and len(sel) < 120:
            self.find_var.set(sel)
        self.find_entry.focus_set()
        self.find_entry.selection_range(0, "end")
        self._find_typed()

    def close_find(self):
        self.find_visible = False
        self.findbar.pack_forget()
        for d in self.docs:
            d.clear_find()
        if self.active:
            self.active.shown.focus_set()

    def _find_typed(self):
        if self._find_job:
            self.root.after_cancel(self._find_job)
        self._find_job = self.root.after(120, self._run_find)

    def _run_find(self):
        self._find_job = None
        d = self.active
        if not d or not self.find_visible:
            return
        q, case = self.find_var.get(), bool(self.case_var.get())
        if not q:
            d.clear_find()
            self.find_lbl.config(text="")
            return
        n, capped = d.find_all(q, case)
        found, wrapped = d.find(q, True, case, stay=True)
        self._paint_find_count(d, n, capped, found)

    def find_step(self, forward: bool):
        d = self.active
        if not d or d.state != READY:
            return
        if not self.find_visible:
            self.open_find()
            return
        q, case = self.find_var.get(), bool(self.case_var.get())
        if not q:
            return
        if not d._find_starts:
            n, capped = d.find_all(q, case)
        else:
            n, capped = len(d._find_starts), len(d._find_starts) >= 10000
        found, wrapped = d.find(q, forward, case)
        self._paint_find_count(d, n, capped, found, wrapped)

    def _paint_find_count(self, d, n, capped, found, wrapped=False):
        if not found:
            self.find_lbl.config(text="Not found", fg=T.AMBER)
            return
        rank = d.match_rank()
        total = f"{n:,}+" if capped else f"{n:,}"
        text = f"{rank} of {total}" if rank and not capped else f"{total} matches"
        if wrapped:
            text += "  (wrapped around)"
        self.find_lbl.config(text=text, fg=T.TEXT_MUTED)

    def goto_dialog(self):
        d = self.active
        if not d or d.state != READY:
            return None
        if d.is_rendered():
            self.flash("Go to line works in Plain and Syntax view.", 5000)
            return None
        return GoToDialog(self, d.total_lines(), d.cursor_pos()[0])

    def goto_line(self, n: int):
        if self.active and self.active.state == READY:
            self.active.goto_line(n)
            self.active.shown.focus_set()

    # ------------------------------------------------------------------ keeping the bars in step with the active tab
    @staticmethod
    def _alive(widget) -> bool:
        try:
            return bool(widget.winfo_exists())
        except tk.TclError:
            return False

    def on_doc_changed(self, doc: DocView, light: bool = False):
        if doc not in self.docs or not self._alive(self.top) or not self._alive(self.viewbar):
            return                                    # a late repaint for a closed tab, or a window going away: skip
        self._paint_tabs() if not light else None
        if doc is self.active:
            self._paint_status()
            if not light:
                self._sync_viewbar()
                self._paint_title()

    def refresh_all(self):
        self._paint_tabs()
        self._sync_viewbar()
        self._paint_status()
        if not self.docs:
            self.empty.pack(fill="both", expand=True)
            self.root.title(f"{APP_NAME}  ·  v{APP_VERSION}")
        else:
            self._paint_title()

    def _paint_title(self):
        d = self.active
        if d is not None:
            title = f"{DIRTY_MARK if d.dirty else ''}{d.title()}  -  {APP_NAME}"
            if self.root.title() != title:
                self.root.title(title)

    def _sync_viewbar(self):
        d = self.active
        on = d is not None and d.state in (READY, LOADING)
        if d is None:
            self.btn_plain.set_kind("ghost")
            self.btn_syntax.set_kind("ghost")
            self.btn_rendered.set_kind("ghost")
            self.lang_var.set("")
            return
        view = d.view_name()
        self.btn_plain.set_kind("primary" if view == "plain" else "ghost")
        self.btn_syntax.set_kind("primary" if view == "syntax" else "ghost")
        self.btn_rendered.set_kind("primary" if view == "rendered" else "ghost")
        grey = d.can_render() or view == "rendered"                  # greyed out (still clickable, it explains why)
        self.btn_rendered.config(fg=self.btn_rendered._fg if grey else T.DISABLED_FG)
        for chk in (self.chk_wrap, self.chk_lines):
            chk.state(["disabled"] if view == "rendered" else ["!disabled"])
        shown = f"Auto: {d.detected}" if d.language == H.AUTO else d.language
        self.lang_var.set(shown)
        self.wrap_var.set(d.wrap)

    def _on_status_resize(self, event):
        """Remember the bar width from the event. Do not ask Tk to measure the window: after a large
        file is packed, winfo_width() can force a full layout and hitch the window."""
        if event.width == getattr(self, "_st_left_width", 0):
            return
        self._st_left_width = event.width
        self._paint_status()

    def _paint_status(self):
        if not hasattr(self, "st_left") or not self.st_left.winfo_exists():
            return
        if getattr(self, "_painting_status", False):
            return
        self._painting_status = True
        try:
            self._paint_status_body()
        finally:
            self._painting_status = False

    def _paint_status_body(self):
        d = self.active
        labs = self.st_labels
        if d is None:
            self._set_label(self.st_left, self.status_msg or "Ready")
            for lab in labs.values():
                self._set_label(lab, "")
            return
        st = d.status()
        width_chars = max(20, getattr(self, "_st_left_width", 0) // max(1, self.f_small.measure("0")))
        left = self.status_msg or middle_ellipsis(st["path"], width_chars)
        self._set_label(self.st_left, left)
        if d.state == READY:
            line, col = d.cursor_pos()
            self._set_label(labs["pos"], "" if d.is_rendered() else f"Ln {line:,}, Col {col:,}")
            self._set_label(labs["lines"], f"{st['lines']:,} lines")
        else:
            self._set_label(labs["pos"], "")
            self._set_label(labs["lines"], "")
        self._set_label(labs["size"], human_size(st["size"]) if st["size"] else "")
        self._set_label(labs["encoding"], st["encoding"])
        nl = st["newline"]
        self._set_label(labs["newline"], {"none": "", "": ""}.get(nl, nl))
        self._set_label(labs["language"], st["language"])
        self._set_label(labs["edited"], "Unsaved changes" if st["dirty"] else "")
        view = {"rendered": "Rendered view", "syntax": "Syntax view", "plain": "Plain view"}[d.view_name()]
        self._set_label(labs["view"], st["progress"] or (view if d.state == READY else {LOADING: "Loading…", ERROR: "Can't open", BINARY: "Not text"}.get(d.state, "")),
                        fg=T.AMBER if st["progress"] else T.TEXT)

    def _set_label(self, lab, text, **kw):
        """Update a status label only when the text (or a colour) actually changes, so we do not retrigger layout."""
        if kw or lab.cget("text") != text:
            lab.config(text=text, **kw)

    def flash(self, text: str, ms: int = 3500):
        self.status_msg = text
        self._paint_status()
        if self._flash_job:
            try:
                self.root.after_cancel(self._flash_job)
            except tk.TclError:
                pass
        self._flash_job = self.root.after(ms, self._clear_flash)

    def _clear_flash(self):
        self._flash_job = None
        self.status_msg = ""
        self._paint_status()

    # ------------------------------------------------------------------ watching files, session
    def _schedule_watch(self):
        self._watch_job = self.root.after(DISK_CHECK_MS, self._watch)

    def _watch(self):
        try:
            if self.settings.watch_files:
                for d in list(self.docs):
                    d.check_disk()
        finally:
            try:
                self._schedule_watch()
            except tk.TclError:
                pass

    def save_session(self, immediate: bool = True):
        """Remember open tabs in memory now. The file is written in a later turn unless you ask to write now
        (when the window is closing), so a slow disk or antivirus scan cannot freeze the window."""
        s = self.settings
        s.session_tabs = [d.path for d in self.docs if d.path]            # new, unsaved tabs have no file to reopen
        s.session_active = self.active.path if self.active else ""
        if immediate:
            self._cancel_session_job()
            try:
                s.save()
            except OSError:
                pass
        else:
            self._schedule_session_save()

    def _schedule_session_save(self):
        self._cancel_session_job()
        try:
            self._session_job = self.root.after(1, self._write_session)
        except tk.TclError:
            try:
                self.settings.save()
            except OSError:
                pass

    def _cancel_session_job(self):
        job = self._session_job
        self._session_job = None
        if job is not None:
            try:
                self.root.after_cancel(job)
            except tk.TclError:
                pass

    def _write_session(self):
        self._session_job = None
        try:
            self.settings.save()
        except OSError:
            pass

    # ------------------------------------------------------------------ window placement
    def chrome_minimums(self) -> tuple[int, int]:
        return px(820), px(520)

    def _place_window(self, first=False, old_factor=None):
        root = self.root
        root.update_idletasks()
        wx, wy, ww, wh = scaling.work_area(root)
        deco_w, deco_h = scaling.decoration(root)
        max_w, max_h = max(80, ww - deco_w), max(80, wh - deco_h)
        root.minsize(min(px(640), max_w), min(px(420), max_h))
        try:
            root.maxsize(max_w, max_h)
        except tk.TclError:
            pass
        mw, mh = self.chrome_minimums()
        if first:
            w, h = min(px(1180), max_w), min(px(780), max_h)
            x, y = wx + (ww - w) // 2, wy + (wh - h) // 3
            m = re.match(r"^(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)$", self.settings.window_geometry or "")
            if self.settings.remember_window and m:
                w, h = min(max_w, max(int(m[1]), min(px(640), max_w))), min(max_h, max(int(m[2]), min(px(420), max_h)))
                x, y = int(m[3]), int(m[4])
            scaling.clamp_window(root, width=w, height=h, x=x, y=y, grow=True, min_width=min(mw, max_w), min_height=min(mh, max_h))
            if self.settings.remember_window and self.settings.window_zoomed:
                try:
                    root.state("zoomed")
                except tk.TclError:
                    pass
        else:
            ratio = (self.factor / old_factor) if old_factor else 1.0
            w = min(max_w, int(round(root.winfo_width() * ratio)))
            h = min(max_h, int(round(root.winfo_height() * ratio)))
            scaling.clamp_window(root, width=w, height=h, grow=True, min_width=min(mw, max_w), min_height=min(mh, max_h))

    # ------------------------------------------------------------------ settings and about
    def open_settings(self):
        if getattr(self, "_settings_win", None) is not None:
            try:
                if self._settings_win.win.winfo_exists():
                    self._settings_win.win.lift()
                    return
            except tk.TclError:
                pass
        self._settings_win = SettingsDialog(self)
        return self._settings_win

    def open_about(self):
        return AboutDialog(self)

    def apply_settings(self, new: Settings):
        """Persist, then re-skin: new theme, fonts, scale. Open tabs stay as they are (only their colours change)."""
        old_factor = self.factor
        live = self.settings
        # Things the app keeps up to date itself must not be overwritten by the Settings window's older copy.
        new.recent_files, new.session_tabs, new.session_active = live.recent_files, live.session_tabs, live.session_active
        new.text_zoom = live.text_zoom if new.text_zoom == live.text_zoom else new.text_zoom
        new.last_folder = live.last_folder
        self.settings = new
        new.save()
        new.apply_theme()
        self.factor = scaling.resolve(self.root, new.ui_scale)
        scaling.apply_to_tk(self.root, self.factor)
        self._fonts()
        self._styles()
        self.wrap_var.set(self.active.wrap if self.active else new.word_wrap)
        self.lines_var.set(new.line_numbers)
        self._build_chrome()
        for d in self.docs:
            d.on_options_changed()
        self._place_window(first=False, old_factor=old_factor)
        style_titlebar(self.root, T.is_dark(T.VOID))
        self.refresh_all()
        if self.active is None:
            self.empty.pack(fill="both", expand=True)

    # ------------------------------------------------------------------ updates (the only network use; off unless asked)
    def check_updates_manual(self):
        self.check_updates(manual=True)

    def check_updates(self, manual: bool):
        if self._checking:
            return
        self._checking = True
        if manual:
            self.flash("Checking GitHub for a newer version…", 8000)
        job = {"done": False, "res": None}

        def work():
            with gcguard.paused():
                job["res"] = updates.check_latest()
            job["done"] = True

        def poll():
            if not job["done"]:
                self.root.after(100, poll)
                return
            self._on_update_result(job["res"], manual)

        threading.Thread(target=work, daemon=True).start()
        self.root.after(100, poll)

    def _open_release_page(self):
        if self.update_result and self.update_result.update_available:
            webbrowser.open(self.update_result.url)

    def _paint_update_label(self):
        r = self.update_result
        text = f"Update available: {r.latest.lstrip('vV')}  ·  open release page" if r and r.update_available else ""
        try:
            self.update_lbl.config(text=text)
        except (tk.TclError, AttributeError):
            pass

    def _on_update_result(self, res: updates.UpdateResult, manual: bool):
        self._checking = False
        self.update_result = res
        self._paint_update_label()
        if self.status_msg.startswith("Checking GitHub"):
            self._clear_flash()
        if not manual:
            return
        parent = self.root.grab_current() or self.root
        if res.update_available:
            if messagebox.askyesno("Update available", f"{res.message}\n\nOpen the release page in your browser?", parent=parent):
                webbrowser.open(res.url)
        elif res.status == updates.ERROR:
            messagebox.showwarning("Check for updates", res.message, parent=parent)
        else:
            messagebox.showinfo("Check for updates", res.message, parent=parent)

    def on_close(self):
        """The window's ✕ (and Alt+F4). Asks about each tab with unsaved changes; Cancel keeps the window open."""
        for d in [d for d in self.docs if d.dirty]:
            if not self.keep_or_discard(d):
                return False
        s = self.settings
        if s.remember_window:
            try:
                zoomed = self.root.state() == "zoomed"
                s.window_zoomed = zoomed
                if not zoomed:
                    s.window_geometry = self.root.geometry()
            except tk.TclError:
                pass
        self.save_session(immediate=True)    # wait for the file so a close does not drop the last session
        self.shutdown()
        self.root.destroy()
        return True

    def shutdown(self):
        """Cancel every timer this window started, so none fires after it is gone."""
        self._cancel_session_job()
        for name in ("_watch_job", "_flash_job", "_find_job"):
            job = getattr(self, name, None)
            if job:
                try:
                    self.root.after_cancel(job)
                except tk.TclError:
                    pass
                setattr(self, name, None)
        for d in list(self.docs):
            d.close()

    # ------------------------------------------------------------------ test and screenshot helper
    def wait_idle(self, timeout: float = 30.0) -> bool:
        """Pump the event loop until every tab has finished loading and colouring."""
        import time
        end = time.time() + timeout
        while time.time() < end:
            self.root.update()
            if self.active is not None and not self.active.gutter_ready():
                self.active.schedule_gutter()
            if all(d.state != LOADING or getattr(d, "deferred", False) for d in self.docs) and \
                    all(d.highlight_idle() or getattr(d, "deferred", False) for d in self.docs) and \
                    all(d.render_idle() or getattr(d, "deferred", False) for d in self.docs) and \
                    (self.active is None or self.active.gutter_ready()):
                self.root.update()
                return True
            time.sleep(0.005)
        return False


def parse_args(argv):
    """File paths from the command line (Open with / double-click). Anything starting with -- is ignored."""
    return [a for a in argv if a and not a.startswith("--")]


def make_root():
    """A Tk root with drag-and-drop when the optional package is there, else a plain one."""
    try:
        from tkinterdnd2 import TkinterDnD
        return TkinterDnD.Tk()
    except Exception:
        return tk.Tk()


def main(argv=None):
    scaling.make_dpi_aware()        # must happen before the first Tk() so Windows doesn't bitmap-scale us
    root = make_root()
    App(root, open_paths=parse_args(sys.argv[1:] if argv is None else argv))
    root.mainloop()
