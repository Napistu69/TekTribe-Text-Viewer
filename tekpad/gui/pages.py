"""TekPad's screens: the editor page (menus, toolbar, tabs, view row, text, find bar, status) and About.

Every row that holds several controls uses a wrapping (flow) layout, so at big text sizes controls move onto a
new line instead of sliding under each other. The whole editor page scrolls as a last resort when the window is
too short for its rows, so nothing is ever drawn on top of anything else.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QHBoxLayout, QLineEdit, QSizePolicy, QStackedWidget, QTabBar,
                               QVBoxLayout, QWidget)

from .. import APP_FORMER_NAME, APP_NAME, APP_VERSION, URL_GITHUB, URL_OVERSEER
from .. import highlight as H
from .editor import CodeEditor
from .quickbar import QuickBar, ToolButton
from .rendered import RenderedView
from .theme.brand import AppLogo, SplitTitle
from .theme.flowlayout import FlowLayout
from .theme.layout import SideBySide, pad, px, scroll_page, scrolled
from .theme.manager import css_color, manager
from .theme.widgets import (AppMark, FitCombo, ElidedLabel, GlassCombo, GlassPanel, SegmentedControl, ToggleSwitch, button,
                            ibutton, label)

VIEWS = [("plain", "Plain"), ("syntax", "Syntax"), ("rendered", "Rendered")]
TITLE_ROLES = ("action", "danger")          # "Tek" in the theme's gold button colour, "Pad" in its ember red


def title_widget(role: str | None = None) -> SplitTitle:
    t = SplitTitle("Tek", "Pad", first_role=TITLE_ROLES[0], second_role=TITLE_ROLES[1])
    if role:
        t.setProperty("role", role)
    return t


class FlowBox(QWidget):
    """A row that wraps. It asks for room for everything on one line (so it stays one line when there is room),
    but needs only its widest item (so it wraps instead of pushing the page wider)."""

    def sizeHint(self) -> QSize:
        lay = self.layout()
        items = [lay.itemAt(i) for i in range(lay.count())]
        items = [it for it in items if it.widget() is None or not it.widget().isHidden()]
        if not items:
            return super().sizeHint()
        m = lay.contentsMargins()
        w = sum(it.sizeHint().width() for it in items) + lay.spacing() * (len(items) - 1) + m.left() + m.right()
        h = max(it.sizeHint().height() for it in items) + m.top() + m.bottom()
        return QSize(w, h)


def flow_box(spacing: int = 8) -> tuple[QWidget, FlowLayout]:
    w = FlowBox()
    f = FlowLayout(w, spacing=spacing)
    f.setContentsMargins(0, 0, 0, 0)
    sp = QSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
    sp.setHeightForWidth(True)
    w.setSizePolicy(sp)
    return w, f


class LangCombo(FitCombo):
    """The Language picker: as wide as the language it shows, not as wide as the longest of the ~600 names
    Pygments knows (which at big text sizes was wider than the window)."""


class LabeledToggle(QWidget):
    """A switch with its words beside it. Clicking the words flips it too."""
    toggled = Signal(bool)

    def __init__(self, text: str, on: bool, tip: str = ""):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(px(8))
        self.switch = ToggleSwitch(on)
        self.text = label(text)
        h.addWidget(self.switch, 0, Qt.AlignVCenter)
        h.addWidget(self.text, 0, Qt.AlignVCenter)
        self.switch.toggled.connect(self.toggled.emit)
        self.setToolTip(tip)
        self.setAccessibleName(text)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def isChecked(self) -> bool:
        return self.switch.isChecked()

    def setChecked(self, on: bool):
        self.switch.setChecked(on)

    def mousePressEvent(self, e):
        self.switch.toggle()


class TabClose(QAbstractButton):
    """The × on a tab, drawn at the current scale (Qt's own one stays tiny on 4K screens)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAttribute(Qt.WA_Hover, True)
        self.setToolTip("Close tab (Ctrl+W)")
        s = round(manager().base_px * 1.15)
        self.setFixedSize(s, s)

    def paintEvent(self, ev):
        t = manager().theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.underMouse():
            p.setBrush(css_color(t.hover_bg, 2.0))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QRectF(self.rect()).adjusted(1, 1, -1, -1))
        p.setPen(QPen(QColor(t.text) if self.underMouse() else css_color(t.text_dim), max(1.2, self.width() / 12)))
        m = self.width() * 0.32
        p.drawLine(QRectF(self.rect()).adjusted(m, m, -m, -m).topLeft(), QRectF(self.rect()).adjusted(m, m, -m, -m).bottomRight())
        p.drawLine(QRectF(self.rect()).adjusted(m, m, -m, -m).topRight(), QRectF(self.rect()).adjusted(m, m, -m, -m).bottomLeft())
        p.end()


class TabStrip(QWidget):
    """The tabs, scrolling sideways when there are many, plus a ▾ list of every tab."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(px(4))
        self.bar = QTabBar()
        self.bar.setDocumentMode(True)
        self.bar.setExpanding(False)
        self.bar.setUsesScrollButtons(True)
        self.bar.setElideMode(Qt.ElideNone)
        self.bar.setDrawBase(False)
        self.bar.setFocusPolicy(Qt.NoFocus)
        self.bar.setContextMenuPolicy(Qt.CustomContextMenu)
        self.bar.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        t = manager().theme
        bp = manager().base_px
        self.bar.setStyleSheet(
            f"QTabBar::tab {{ background: transparent; color: {t.text_dim}; padding: {round(bp * .45)}px {round(bp * .9)}px;"
            f" border: 1px solid transparent; border-bottom: 2px solid transparent; margin-right: 2px;"
            f" border-top-left-radius: 8px; border-top-right-radius: 8px; }}"
            f"QTabBar::tab:selected {{ color: {t.text}; background: {t.select_bg}; border-color: {t.border};"
            f" border-bottom: 2px solid {t.accent}; }}"
            f"QTabBar::tab:hover:!selected {{ background: {t.hover_bg}; color: {t.text}; }}"
            f"QTabBar QToolButton {{ background: {t.menu_bg}; border: 1px solid {t.border}; border-radius: 6px; }}")
        h.addWidget(self.bar, 1)
        self.list_btn = ToolButton(win.act["tab_list"], "more", self)
        h.addWidget(self.list_btn, 0, Qt.AlignVCenter)

    def sizeHint(self):
        return QSize(200, max(self.bar.sizeHint().height(), ToolButton.side()))

    def minimumSizeHint(self):
        return QSize(ToolButton.side() * 3, self.sizeHint().height())


class Banner(GlassPanel):
    def __init__(self, page):
        super().__init__("card", 12)
        self.page = page
        self.flow = FlowLayout(self, spacing=px(8))
        self.flow.setContentsMargins(pad(14), pad(8), pad(14), pad(8))
        sp = QSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        sp.setHeightForWidth(True)
        self.setSizePolicy(sp)
        self.rows: list[QWidget] = []

    def show_for(self, doc):
        while self.flow.count():
            item = self.flow.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if doc is None or not doc.banners:
            self.hide()
            return
        for key, (text, buttons, warn) in doc.banners.items():
            lb = label(text, chip="warn" if warn else "accent")
            lb.setWordWrap(True)
            lb.setProperty("clip_ok", False)
            lb.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
            self.flow.addWidget(lb)
            for text_b, cb in buttons:
                b = button(text_b, "primary")
                b.clicked.connect(cb)
                self.flow.addWidget(b)
            x = button("Hide", "flat")
            x.setToolTip("Hide this notice")
            x.clicked.connect(lambda _=False, k=key, d=doc: d.clear_banner(k))
            self.flow.addWidget(x)
        self.show()
        self.updateGeometry()


class FindBar(GlassPanel):
    """Find (Ctrl+F), Find and replace (Ctrl+H) and Go to line (Ctrl+G), in one bar under the text."""

    def __init__(self, win):
        super().__init__("card", 12)
        self.win = win
        st = win.find
        v = QVBoxLayout(self)
        v.setContentsMargins(pad(14), pad(8), pad(14), pad(8))
        v.setSpacing(px(6))
        self.row1 = row1 = flow_box(px(8))[0]
        f1 = row1.layout()
        self.find_label = label("Find", "title")
        self.find_edit = QLineEdit(st.query)
        self.find_edit.setPlaceholderText("Text to find")
        self.find_edit.setMinimumWidth(round(manager().base_px * 10))   # about ten letters, at any text size
        self.find_edit.setAccessibleName("Find")
        self.prev = button("▲ Previous")
        self.next = button("▼ Next")
        self.case = LabeledToggle("Match case", st.match_case)
        self.count = label("", "caption")
        self.count.setWordWrap(False)
        self.close_btn = button("Close", "flat")
        self.close_btn.setToolTip("Close this bar (Esc)")
        for w in (self.find_label, self.find_edit, self.prev, self.next, self.case, self.count, self.close_btn):
            f1.addWidget(w)
        v.addWidget(row1)
        self.row2, f2 = flow_box(px(8))
        self.rep_label = label("Replace with", "title")
        self.rep_edit = QLineEdit(st.replacement)
        self.rep_edit.setPlaceholderText("New text")
        self.rep_edit.setMinimumWidth(round(manager().base_px * 10))
        self.rep_edit.setAccessibleName("Replace with")
        self.rep_one = button("Replace")
        self.rep_all = button("Replace all", "primary")
        for w in (self.rep_label, self.rep_edit, self.rep_one, self.rep_all):
            f2.addWidget(w)
        v.addWidget(self.row2)
        self.row3, f3 = flow_box(px(8))
        self.goto_label = label("Go to line", "title")
        self.goto_edit = QLineEdit("")
        self.goto_edit.setPlaceholderText("Line number")
        self.goto_edit.setMinimumWidth(round(manager().base_px * 7))
        self.goto_btn = button("Go", "primary")
        self.goto_info = label("", "caption")
        self.goto_info.setWordWrap(False)
        self.goto_close = button("Close", "flat")
        for w in (self.goto_label, self.goto_edit, self.goto_btn, self.goto_info, self.goto_close):
            f3.addWidget(w)
        v.addWidget(self.row3)
        self.find_edit.textChanged.connect(win.find_typed)
        self.find_edit.returnPressed.connect(lambda: win.find_step(True))
        self.rep_edit.textChanged.connect(lambda t: setattr(win.find, "replacement", t))
        self.rep_edit.returnPressed.connect(win.replace_one)
        self.prev.clicked.connect(lambda: win.find_step(False))
        self.next.clicked.connect(lambda: win.find_step(True))
        self.case.toggled.connect(win.set_match_case)
        self.rep_one.clicked.connect(win.replace_one)
        self.rep_all.clicked.connect(win.replace_all)
        self.close_btn.clicked.connect(win.close_find)
        self.goto_close.clicked.connect(win.close_find)
        self.goto_btn.clicked.connect(win.goto_typed)
        self.goto_edit.returnPressed.connect(win.goto_typed)
        sp = QSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        sp.setHeightForWidth(True)
        self.setSizePolicy(sp)
        self.sync()

    def sync(self):
        mode = self.win.find.mode
        self.setVisible(self.win.find.visible)
        self.row1.setVisible(mode in ("find", "replace"))
        self.row2.setVisible(mode == "replace")
        self.row3.setVisible(mode == "goto")
        doc = self.win.current_doc()
        can_replace = bool(doc and doc.editable() and doc.view != "rendered")
        self.rep_one.setEnabled(can_replace)
        self.rep_all.setEnabled(can_replace)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.win.close_find()
        else:
            super().keyPressEvent(e)


class StatusBar(QWidget):
    KEYS = ("edited", "pos", "lines", "size", "encoding", "newline", "language", "view")

    def __init__(self):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(px(4), 0, px(4), 0)
        v.setSpacing(px(2))
        # The path is the one control allowed to cut its text short ("…"); the whole path is in its tooltip.
        self.path = ElidedLabel("")
        self.path.setProperty("role", "caption")
        v.addWidget(self.path)
        box, self.flow = flow_box(px(16))
        self.labels: dict[str, QWidget] = {}
        for key in self.KEYS:
            lb = label("", "caption")
            lb.setWordWrap(False)
            lb.setProperty("clip_ok", False)
            if key == "edited":
                lb.setStyleSheet(f"color: {manager().theme.warn};")
            self.labels[key] = lb
            self.flow.addWidget(lb)
        v.addWidget(box)


class EditorPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        inner = QWidget()
        self.scroll = scrolled(inner)
        outer.addWidget(self.scroll)
        v = QVBoxLayout(inner)
        v.setContentsMargins(pad(16), pad(10), pad(16), pad(10))
        v.setSpacing(px(6))

        # menus
        self.menu_row, mf = flow_box(px(6))
        self.menu_buttons = {}
        for key, text in (("file", "File ▾"), ("edit", "Edit ▾"), ("view", "View ▾"), ("recent", "Recent ▾")):
            b = button(text, "flat")
            b.keep_full_text = True
            b.setAccessibleName(text)
            b.clicked.connect(lambda _=False, k=key, bb=b: win.popup_menu(k, bb))
            self.menu_buttons[key] = b
            mf.addWidget(b)
        v.addWidget(self.menu_row)

        # toolbar (its own row: nothing else shares it)
        self.toolbar_panel = GlassPanel("card", 12)
        tl = QHBoxLayout(self.toolbar_panel)
        tl.setContentsMargins(0, 0, 0, 0)
        self.quickbar = QuickBar(win.tool_groups())
        tl.addWidget(self.quickbar)
        v.addWidget(self.toolbar_panel)

        self.tabs = TabStrip(win)
        v.addWidget(self.tabs)

        # view row: switcher, language, wrap, line numbers (their own row, wrapping when narrow)
        self.view_row, vf = flow_box(px(14))
        self.view_switch = SegmentedControl(VIEWS, "syntax")
        self.view_switch.setAccessibleName("View")
        self.view_switch.setToolTip("Plain / Syntax (Ctrl+Shift+H), Rendered for Markdown (Ctrl+Shift+R)")
        lang_box, lh = flow_box(px(8))          # the picker drops under its word when the row is narrow
        self.lang_label = label("Language", "dim")
        self.lang = LangCombo()
        self.lang.addItems(H.language_choices())
        self.lang.setAccessibleName("Language")
        # the wrapping row lines items up by their tops, so give the word the picker's height and centre it
        self.lang_label.setMinimumHeight(self.lang.sizeHint().height())
        self.lang_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        lh.addWidget(self.lang_label)
        lh.addWidget(self.lang)
        self.wrap = LabeledToggle("Wrap", win.settings.word_wrap, "Wrap long lines (Alt+Z)")
        self.lines = LabeledToggle("Line numbers", win.settings.line_numbers, "Show line numbers")
        for w in (self.view_switch, lang_box, self.wrap, self.lines):
            vf.addWidget(w)
        v.addWidget(self.view_row)

        self.banner = Banner(self)
        v.addWidget(self.banner)

        # the text
        self.body = GlassPanel("panel", 14)
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(pad(4), pad(4), pad(4), pad(4))
        self.stack = QStackedWidget()
        self.empty = self._empty_state()
        self.editor = CodeEditor()
        self.browser = RenderedView()
        for w in (self.empty, self.editor, self.browser):
            self.stack.addWidget(w)
        bl.addWidget(self.stack)
        self.body.setMinimumHeight(max(px(160), 160))
        self.body.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        v.addWidget(self.body, 1)

        self.findbar = FindBar(win)
        v.addWidget(self.findbar)
        self.status = StatusBar()
        v.addWidget(self.status)

        self.view_switch.changed.connect(lambda key: win.set_view(key))
        self.lang.activated.connect(lambda i: win.set_language(self.lang.itemText(i)))
        self.wrap.toggled.connect(win.set_wrap)
        self.lines.toggled.connect(win.set_line_numbers)
        self.tabs.bar.currentChanged.connect(win.on_tab_changed)
        self.tabs.bar.tabBarClicked.connect(lambda i: None)
        self.tabs.bar.customContextMenuRequested.connect(win.tab_context_menu)
        self.tabs.bar.installEventFilter(win)
        self.browser.link_hovered.connect(lambda u: win.flash(u) if u else None)
        self.browser.link_opened.connect(win.open_link)

    def _empty_state(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.addStretch(1)
        t = label("Open a text file to begin", "h2")
        t.setAlignment(Qt.AlignCenter)
        t.setWordWrap(True)
        v.addWidget(t)
        hint = label("Press Ctrl+O, click Open, or drag files onto this window. Ctrl+N starts a new file. "
                     "A file only changes when you press Save.", "dim", wrap=True)
        hint.setAlignment(Qt.AlignCenter)
        v.addWidget(hint)
        row, f = flow_box(px(10))
        o = ibutton("Open…", "folder", "primary")
        n = ibutton("New file", "plus")
        o.keep_full_text = n.keep_full_text = True
        o.clicked.connect(self.win.open_dialog)
        n.clicked.connect(self.win.new_file)
        f.addWidget(o)
        f.addWidget(n)
        hold = QHBoxLayout()
        hold.addStretch(1)
        hold.addWidget(row)
        hold.addStretch(1)
        v.addLayout(hold)
        v.addStretch(2)
        return w


class AboutPage(QWidget):
    BUILT_ON = [("Qt for Python (PySide6)", "LGPL", "The windows and controls you see"),
                ("Pygments", "BSD", "Syntax colours for hundreds of languages"),
                ("mistune", "BSD", "Reads Markdown for the Rendered view")]

    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win
        root = scroll_page(self, 8)
        wrap = QHBoxLayout()
        wrap.addStretch(1)
        card = GlassPanel("panel", 20)
        card.setMaximumWidth(px(780))
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        wrap.addWidget(card, 100)
        wrap.addStretch(1)
        root.addLayout(wrap)
        root.addStretch(1)
        v = QVBoxLayout(card)
        side = min(pad(24), 28)               # at big text the room goes to the words, not the frame
        v.setContentsMargins(side, pad(28), side, pad(26))
        v.setSpacing(px(8))
        logo = AppLogo(win.logo_path, 68)
        col_holder = QWidget()
        col = QVBoxLayout(col_holder)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(3)
        row = FlowLayout(spacing=10)
        self.title = title_widget("h1")
        row.addWidget(self.title)
        row.addWidget(label(f"v{APP_VERSION}", chip="accent"))
        col.addLayout(row)
        col.addWidget(label("A free notepad for Windows: tabs, syntax colours and a Markdown preview. "
                            "MIT licence, no tracking, no account.", "dim", wrap=True))
        col.addWidget(label(f"Formerly {APP_FORMER_NAME}.", "faint", wrap=True))
        v.addWidget(SideBySide(logo if logo.has_image() else AppMark(68, "grid"), col_holder, min_main=300, spacing=20))
        v.addSpacing(px(14))
        v.addWidget(label("BUILT ON", "eyebrow"))
        for name, lic, why in self.BUILT_ON:
            r = FlowLayout(spacing=px(14))
            r.setContentsMargins(0, px(7), 0, px(7))
            r.addWidget(label(name, "title"))
            r.addWidget(label(why, "caption"))
            r.addWidget(label(lic, chip="accent"))
            holder = QWidget()
            holder.setLayout(r)
            v.addWidget(holder)
        v.addSpacing(px(6))
        v.addWidget(label("TekPad only goes online when you ask it to check for updates (one question to GitHub, "
                          "nothing about you is sent). Your files change only when you press Save.", "faint", wrap=True))
        v.addSpacing(px(12))
        row = FlowLayout(spacing=10)
        self.gh = ibutton("GitHub", "link", "primary")
        self.ov = ibutton("overseer.ae", "link")
        self.up = ibutton("Check for updates", "retry")
        for b in (self.gh, self.ov, self.up):
            b.keep_full_text = True
            row.addWidget(b)
        self.gh.clicked.connect(lambda: win.open_link(URL_GITHUB))
        self.ov.clicked.connect(lambda: win.open_link(URL_OVERSEER))
        self.up.clicked.connect(lambda: win.check_updates(manual=True))
        v.addLayout(row)
        self.update_status = label(win.update_status, "faint", wrap=True)
        v.addWidget(self.update_status)
