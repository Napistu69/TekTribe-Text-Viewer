"""The Rendered view: draws render.py's Seg pieces (Markdown read by mistune) into a QTextDocument, and the
read-only browser that shows it.

Safe by design, as in 0.1.0: links open in your web browser only on a click and only for http:// and https://;
pictures are never loaded (render.py writes "[image: …]" instead); raw HTML is shown as grey text, never run;
nothing here touches the network.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QTextOption, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument, QTextFormat
from PySide6.QtWidgets import QTextBrowser

from .. import highlight as H
from .. import render as R
from .editor import page_colour, syntax_palette, text_px
from .theme import fonts
from .theme.colour import mix
from .theme.manager import manager

HEADING_SCALE = (1.9, 1.55, 1.3, 1.12, 1.0, 0.92)


class _Paper:
    """Dark-on-white colours for printing the page (theme colours are made for a dark screen)."""
    text, text_dim, accent, accent_hover, action, panel_tint = "#1A140E", "#5E5246", "#A4520F", "#8A4A10", "#7A5410", "#FFFFFF"


PAPER = _Paper()
PAPER_SYNTAX = {"CYAN": "#A4520F", "TEAL": "#5A6B1E", "GOLD": "#7A5410", "AMBER": "#9A4A00", "COPPER": "#8F5424",
                "ICE": "#1A140E", "TEXT": "#1A140E", "TEXT_MUTED": "#5E5246", "ERROR": "#B03A1A"}


class Styles:
    """Fonts and colours for one build of the page (from the current theme and zoom)."""

    def __init__(self, text_family: str = "", zoom: int = 0, paper: bool = False):
        t = PAPER if paper else manager().theme
        self.t = t
        self.page = "#FFFFFF" if paper else page_colour()
        self.shade = "#F1ECE4" if paper else mix(t.panel_tint, t.text, 0.08)
        self.body_px = 14 if paper else text_px(zoom) + 1
        self.ui = manager().family
        self.mono = text_family or fonts.mono_family()
        self.em = self.body_px
        pal = PAPER_SYNTAX if paper else syntax_palette()
        self.syn = H.syntax_colours(dict(pal, VOID_PANEL=self.shade), self.shade)

    def ec(self, colour: str, bg: str | None = None) -> QColor:
        return QColor(H.ensure_contrast(colour, bg or self.page))

    def font(self, family: str, px: int, bold=False, italic=False) -> QFont:
        f = QFont(family)
        f.setPixelSize(max(4, px))
        f.setBold(bold)
        f.setItalic(italic)
        return f

    def block(self, key: tuple) -> tuple[QTextBlockFormat, QTextCharFormat]:
        kind, qd, ld = key
        t, em = self.t, self.em
        quote = int(qd * em * 0.8)
        ind = int(em * 2.2)
        base = quote + ld * ind
        bf = QTextBlockFormat()
        cf = QTextCharFormat()
        cf.setFont(self.font(self.ui, self.body_px))
        cf.setForeground(QColor(t.text))
        bf.setLeftMargin(base)
        if qd:
            bf.setBackground(QColor(mix(t.accent, self.page, 0.88)))
        if kind == "p":
            bf.setBottomMargin(int(em * 0.7))
        elif kind[0] == "h" and kind[1:].isdigit():
            n = int(kind[1:])
            colour = (t.action, t.action, t.accent, t.accent, t.text, t.text_dim)[n - 1]
            cf.setFont(self.font(self.ui, round(self.body_px * HEADING_SCALE[n - 1]), bold=True))
            cf.setForeground(self.ec(colour))
            bf.setTopMargin(int(em * (0.9 if n <= 2 else 0.5)))
            bf.setBottomMargin(int(em * 0.45))
        elif kind == "li":
            text_at = quote + (ld + 1) * ind
            bf.setLeftMargin(text_at)
            bf.setTextIndent(-int(ind * 0.65))
            bf.setTabPositions([QTextOption.Tab(float(text_at), QTextOption.LeftTab)])
            bf.setBottomMargin(int(em * 0.25))
        elif kind in ("code", "codepad"):
            pad = int(em * 0.8)
            bf.setBackground(QColor(self.shade))
            bf.setNonBreakableLines(True)
            bf.setLeftMargin(base + pad)
            cf.setFont(self.font(self.mono, self.body_px - 1 if kind == "code" else max(4, round(self.body_px * 0.4))))
        elif kind == "table":
            bf.setNonBreakableLines(True)
            cf.setFont(self.font(self.mono, self.body_px - 1))
        elif kind == "html":
            cf.setFont(self.font(self.mono, self.body_px - 1))
            cf.setForeground(QColor(t.text_dim))
        elif kind == "gap":
            cf.setFont(self.font(self.ui, max(4, round(self.body_px * 0.4))))
            bf.setBottomMargin(int(em * 0.45))
            bf.setBackground(Qt.transparent)
        elif kind == "hr":
            cf.setFont(self.font(self.ui, max(4, round(self.body_px * 0.4))))
            bf.setProperty(QTextFormat.BlockTrailingHorizontalRulerWidth, 1)
            bf.setBackground(Qt.transparent)
        return bf, cf

    def inline(self, base: QTextCharFormat, tags: tuple, url: str) -> QTextCharFormat:
        t = self.t
        cf = QTextCharFormat(base)
        f = cf.font()
        for tag in tags:
            if tag == R.B:
                f.setBold(True)
            elif tag == R.I:
                f.setItalic(True)
            elif tag == R.BI:
                f.setBold(True)
                f.setItalic(True)
            elif tag == R.S:
                f.setStrikeOut(True)
                cf.setForeground(QColor(t.text_dim))
            elif tag in (R.IMG,):
                f.setItalic(True)
                cf.setForeground(QColor(t.text_dim))
            elif tag == R.HTML:
                f = self.font(self.mono, self.body_px - 1)
                cf.setForeground(QColor(t.text_dim))
            elif tag == R.TASK:
                cf.setForeground(self.ec(t.accent))
            elif tag == R.THEAD:
                f = self.font(self.mono, self.body_px - 1, bold=True)
                cf.setForeground(self.ec(t.action))
            elif tag == R.TBORDER:
                cf.setForeground(QColor(mix(t.text_dim, self.page, 0.35)))
            elif tag == R.CODE:
                f = self.font(self.mono, self.body_px - 1)
                cf.setBackground(QColor(self.shade))
                cf.setForeground(self.ec(t.accent_hover, self.shade))
            elif tag == R.DEAD:
                cf.setForeground(QColor(t.text_dim))
            elif tag == R.LINK:
                cf.setForeground(self.ec(t.action))
                f.setUnderline(True)
            elif tag.startswith(H.SYN_PREFIX):
                colour = self.syn.get(tag[len(H.SYN_PREFIX):])
                if colour:
                    cf.setForeground(QColor(colour))
        cf.setFont(f)
        if url:
            cf.setAnchor(True)
            cf.setAnchorHref(url)
            cf.setToolTip(url)
        return cf


def build_document(segs: list, styles: Styles, doc: QTextDocument | None = None) -> QTextDocument:
    """Seg pieces -> a formatted QTextDocument (read-only page)."""
    doc = doc or QTextDocument()
    doc.clear()
    doc.setUndoRedoEnabled(False)
    doc.setDocumentMargin(styles.em * 1.4)
    cur = QTextCursor(doc)
    cur.beginEditBlock()
    block_set = False
    block_cf = QTextCharFormat()
    for seg in segs:
        if not block_set:
            bf, block_cf = styles.block(seg.block)
            cur.setBlockFormat(bf)
            cur.setBlockCharFormat(block_cf)
            block_set = True
        parts = seg.text.split("\n")
        for i, part in enumerate(parts):
            if i:
                cur.insertBlock()
                block_set = False
                if i < len(parts) - 1 or part:
                    bf, block_cf = styles.block(seg.block)
                    cur.setBlockFormat(bf)
                    cur.setBlockCharFormat(block_cf)
                    block_set = True
            if part:
                cur.insertText(part, styles.inline(block_cf, seg.inline, seg.url))
    cur.endEditBlock()
    return doc


class RenderedView(QTextBrowser):
    """Read-only page. Never fetches anything: every resource request (pictures, style sheets) gets nothing."""
    link_hovered = Signal(str)
    link_opened = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setFrameStyle(0)
        self.anchorClicked.connect(self._clicked)
        self.highlighted.connect(lambda url: self.link_hovered.emit(url.toString() if isinstance(url, QUrl) else str(url)))
        self.setAccessibleName("Rendered page")

    def loadResource(self, kind, name):   # noqa: N802 (Qt name)
        return None

    def restyle(self):
        t = manager().theme
        self.setStyleSheet(f"QTextBrowser {{ background: transparent; border: none; color: {t.text}; }}"
                           "QScrollBar:horizontal { height: 10px; background: transparent; margin: 2px; }"
                           "QScrollBar::handle:horizontal { background: rgba(255,255,255,0.16); border-radius: 3px; }")

    def _clicked(self, url: QUrl):
        if self.textCursor().hasSelection():
            return
        safe = R.safe_url(url.toString())
        if safe:
            self.link_opened.emit(safe)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            win = self.window()
            if hasattr(win, "zoom"):
                win.zoom(1 if e.angleDelta().y() > 0 else -1)
                e.accept()
                return
        super().wheelEvent(e)
