"""Small custom Tk widgets that follow the active theme (flat buttons, links, panels, status pill).

Sizes passed in are design pixels (authored at 100%); they are scaled here through scaling.px.
Colours are read from the theme module when each widget is built, so rebuilding the UI re-themes it.
"""
from __future__ import annotations

import os
import sys
import tkinter as tk
import webbrowser

from . import theme as T
from .scaling import hair, px


def _styles() -> dict:
    return {
        "primary": (T.GOLD, T.TEXT_ON_GOLD, T.GOLD_HOVER, T.GOLD),
        "secondary": (T.VOID_RAISED, T.ICE, T.VOID_HOVER, T.TEAL_DIM),
        "ghost": (T.VOID_PANEL, T.TEXT_MUTED, T.VOID_HOVER, T.VOID_PANEL),
        "warn": (T.AMBER, T.TEXT_ON_AMBER, T.AMBER_HOVER, T.AMBER),
        "bare": (T.VOID, T.TEXT_MUTED, T.VOID_HOVER, T.VOID),   # for buttons sitting directly on the window
    }


class FlatButton(tk.Label):
    """Flat label-button with hover state. kind: primary (gold), secondary (teal outline), ghost, warn, bare."""

    def __init__(self, master, text, command=None, kind="secondary", font=None, padx=14, pady=6, **kw):
        self.kind = kind
        bg, fg, self._hover, border = _styles()[kind]
        super().__init__(master, text=text, bg=bg, fg=fg, font=font, padx=px(padx), pady=px(pady), cursor="hand2",
                         highlightthickness=hair(), highlightbackground=border, highlightcolor=border, **kw)
        self._bg, self._fg = bg, fg
        self._command = command
        self._enabled = True
        self.bind("<Enter>", lambda e: self._enabled and self.config(bg=self._hover))
        self.bind("<Leave>", lambda e: self.config(bg=self._bg if self._enabled else T.VOID_RAISED))
        self.bind("<ButtonRelease-1>", self._click)

    def _click(self, _e):
        if self._enabled and self._command:
            self._command()

    def set_kind(self, kind):
        self.kind = kind
        self._bg, self._fg, self._hover, border = _styles()[kind]
        self.config(bg=self._bg, fg=self._fg, highlightbackground=border, highlightcolor=border)

    def set_enabled(self, on: bool):
        self._enabled = on
        if on:
            self.config(bg=self._bg, fg=self._fg, cursor="hand2")
        else:
            self.config(bg=T.VOID_RAISED, fg=T.DISABLED_FG, cursor="arrow")


class Link(tk.Label):
    """Clickable text link (opens in the default browser; only fixed project URLs are ever passed in)."""

    def __init__(self, master, text, url, font, bg=None, command=None, **kw):
        super().__init__(master, text=text, fg=T.CYAN, bg=bg or T.VOID, font=font, cursor="hand2", **kw)
        self.url = url
        self.command = command
        self.bind("<ButtonRelease-1>", lambda e: self.command() if self.command else webbrowser.open(self.url))
        self.bind("<Enter>", lambda e: self.config(fg=T.ICE))
        self.bind("<Leave>", lambda e: self.config(fg=T.CYAN))


class Panel(tk.Frame):
    """Panel with a small-caps header and a gold accent tick."""

    def __init__(self, master, title, font_head, **kw):
        super().__init__(master, bg=T.VOID_PANEL, highlightthickness=hair(), highlightbackground=T.VOID_LINE, **kw)
        head = tk.Frame(self, bg=T.VOID_PANEL)
        head.pack(fill="x", padx=px(14), pady=(px(9), px(5)))
        tk.Frame(head, bg=T.GOLD, width=px(3), height=px(14)).pack(side="left", padx=(0, px(8)))
        tk.Label(head, text=title.upper(), bg=T.VOID_PANEL, fg=T.TEXT_MUTED, font=font_head).pack(side="left")
        self.head = head
        self.body = tk.Frame(self, bg=T.VOID_PANEL)
        self.body.pack(fill="both", expand=True, padx=px(14), pady=(0, px(10)))


class StatusPill(tk.Canvas):
    """Rounded status pill: accent when a database is open, amber when not."""

    def __init__(self, master, font, **kw):
        super().__init__(master, bg=T.VOID, highlightthickness=0, height=px(28), width=px(170), **kw)
        self.font = font

    def show(self, text, ok: bool):
        self.delete("all")
        color = T.TEAL if ok else T.AMBER
        fill = T.PILL_OK_BG if ok else T.PILL_WARN_BG
        tmp = self.create_text(0, 0, text=text, font=self.font, anchor="nw")
        x1, y1, x2, y2 = self.bbox(tmp)
        self.delete(tmp)
        h = max(px(28), (y2 - y1) + px(12))
        w = (x2 - x1) + h + px(14)
        self.config(width=w, height=h)
        r = h // 2
        self.create_oval(1, 1, h - 1, h - 1, fill=fill, outline=color)
        self.create_oval(w - h, 1, w - 1, h - 1, fill=fill, outline=color)
        self.create_rectangle(r, 1, w - r, h - 1, fill=fill, outline="")
        self.create_line(r, 1, w - r, 1, fill=color)
        self.create_line(r, h - 1, w - r, h - 1, fill=color)
        dot = px(4)
        self.create_oval(r - dot, h // 2 - dot, r + dot, h // 2 + dot, fill=color, outline="")
        self.create_text(r + dot + px(8), h // 2, text=text, font=self.font, fill=T.ICE if ok else T.PILL_WARN_FG, anchor="w")


def logo_image(size_px: int, master=None):
    """The Text Viewer logo as a Tk image about size_px wide. Crisp at any scale when Pillow is there
    (it is a normal dependency); otherwise falls back to the nearest pre-rendered PNG.

    `master` must be the window that will show the image. Tk images belong to one window; creating
    them without one ties them to an earlier (maybe already closed) window, and the next window
    cannot use them.
    """
    base = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "assets")
    try:
        from PIL import Image, ImageTk
        im = Image.open(os.path.join(base, "png", "icon-512.png")).convert("RGBA")
        return ImageTk.PhotoImage(im.resize((size_px, size_px), Image.LANCZOS), master=master)
    except Exception:
        pass
    sizes = (16, 24, 32, 48, 64, 128, 256, 512)
    pick = min(sizes, key=lambda s: abs(s - size_px))
    try:
        return tk.PhotoImage(master=master, file=os.path.join(base, "png", f"icon-{pick}.png"))
    except tk.TclError:
        return None


class ScrollArea(tk.Frame):
    """Vertical scroll container. The inner frame is `.body`. The scrollbar appears only when needed.

    Pack a pinned footer *outside* this widget (side=bottom first) so it stays visible while `.body` scrolls.
    The mouse wheel is active over this area, but is left alone for Treeview, Text, Listbox and Combobox.
    """

    _NATIVE = {"Treeview", "Text", "Listbox", "Combobox", "Spinbox", "TCombobox", "TSpinbox"}

    def __init__(self, master, bg=None, **kw):
        bg = bg if bg is not None else T.VOID
        super().__init__(master, bg=bg, **kw)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.vsb = tk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self._on_scroll)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.body = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._inner_cfg)
        self.canvas.bind("<Configure>", self._canvas_cfg)
        self.bind("<Enter>", self._bind_wheel)
        self.bind("<Leave>", self._unbind_wheel)
        self.bind("<Destroy>", self._unbind_wheel)

    def _on_scroll(self, first, last):
        self.vsb.set(first, last)
        if float(first) <= 0.0 and float(last) >= 1.0:
            self.vsb.grid_remove()
        else:
            self.vsb.grid(row=0, column=1, sticky="ns")

    def _inner_cfg(self, _e=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all") or (0, 0, 0, 0))

    def _canvas_cfg(self, event):
        self.canvas.itemconfigure(self._win, width=event.width)
        # Stretch the inner frame when there is leftover height, so expand=True children can grow.
        req = self.body.winfo_reqheight()
        self.canvas.itemconfigure(self._win, height=event.height if req < event.height else req)
        self._inner_cfg()

    def _bind_wheel(self, _e=None):
        self.canvas.bind_all("<MouseWheel>", self._wheel)
        self.canvas.bind_all("<Button-4>", self._wheel)
        self.canvas.bind_all("<Button-5>", self._wheel)

    def _unbind_wheel(self, _e=None):
        self.canvas.unbind_all("<MouseWheel>")
        self.canvas.unbind_all("<Button-4>")
        self.canvas.unbind_all("<Button-5>")

    def _wheel(self, event):
        widget = event.widget
        if not self._inside(widget):
            return
        cls = widget.winfo_class() if hasattr(widget, "winfo_class") else ""
        if cls in self._NATIVE or any(cls.endswith(n) for n in self._NATIVE):
            return
        if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0:
            self.canvas.yview_scroll(-1, "units")
        else:
            self.canvas.yview_scroll(1, "units")
        return "break"

    def _inside(self, widget):
        try:
            w = widget
            while w:
                if w == self:
                    return True
                w = w.nametowidget(w.winfo_parent()) if w.winfo_parent() else None
        except (tk.TclError, KeyError, AttributeError):
            return False
        return False
