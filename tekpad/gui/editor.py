"""The text area: a QPlainTextEdit with a line-number gutter, current-line glow and find highlights, plus the
syntax highlighter that paints Pygments colours computed on a helper thread.

The editor widget is rebuilt whenever the look changes, but each tab's text lives in its own QTextDocument
(owned by the tab's Doc, see document.py), so text, undo history and the unsaved mark survive a rebuild.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QSyntaxHighlighter, QTextCharFormat, QTextFormat
from PySide6.QtWidgets import QPlainTextEdit, QTextEdit, QWidget

from .. import highlight as H
from .theme import fonts
from .theme.colour import mix
from .theme.manager import css_color, manager


# ---------------------------------------------------------------- colours from the glass theme
def page_colour() -> str:
    """Solid colour that stands in for the frosted panel behind the text (used for contrast checks)."""
    t = manager().theme
    return mix(t.panel_tint, t.base, 0.35)


def syntax_palette() -> dict:
    """The glass theme's colours under the names highlight.syntax_colours() expects."""
    t = manager().theme
    return {"CYAN": t.accent, "TEAL": mix(t.action, t.text, 0.35), "GOLD": t.action, "AMBER": t.accent_hover,
            "COPPER": t.accent_press, "ICE": t.text, "TEXT": t.text, "TEXT_MUTED": t.text_dim, "ERROR": t.danger,
            "VOID_PANEL": page_colour()}


def text_px(zoom: int = 0) -> int:
    """Pixel size of the file text: follows the interface font size, plus the zoom steps."""
    return max(6, round(manager().base_px * 0.98) + zoom)


def text_font(family: str = "", zoom: int = 0) -> QFont:
    f = QFont(family or fonts.mono_family())
    f.setPixelSize(text_px(zoom))
    f.setStyleHint(QFont.Monospace)
    return f


# ---------------------------------------------------------------- highlighter
class SyntaxHighlighter(QSyntaxHighlighter):
    """Paints colour ranges that were worked out for the whole text on a helper thread.

    lines[i] is a list of (start, length, tag) for block i, in UTF-16 units (what Qt counts). Between an edit and
    the next result (about 300 ms) a changed line may briefly keep its old colours, then catches up."""

    def __init__(self, document):
        super().__init__(document)
        self.lines: list[list[tuple[int, int, str]]] = []
        self.formats: dict[str, QTextCharFormat] = {}
        self.restyle()

    def restyle(self):
        cols = H.syntax_colours(syntax_palette())
        self.formats = {}
        for tag, hexc in cols.items():
            f = QTextCharFormat()
            f.setForeground(QColor(hexc))
            if tag in ("strong", "head"):
                f.setFontWeight(QFont.Bold)
            if tag == "emph":
                f.setFontItalic(True)
            if tag == "com":
                f.setFontItalic(True)
            self.formats[tag] = f

    def set_lines(self, lines: list):
        """Swap in new colours, repainting only the lines whose colours changed."""
        old = self.lines
        self.lines = lines
        doc = self.document()
        if doc is None:
            return
        n = max(len(old), len(lines))
        changed = [i for i in range(n) if (old[i] if i < len(old) else None) != (lines[i] if i < len(lines) else None)]
        if len(changed) > 3000:
            self.rehighlight()
            return
        for i in changed:
            b = doc.findBlockByNumber(i)
            if b.isValid():
                self.rehighlightBlock(b)

    def highlightBlock(self, text):
        i = self.currentBlock().blockNumber()
        if i >= len(self.lines):
            return
        for start, length, tag in self.lines[i]:
            f = self.formats.get(tag)
            if f is not None:
                self.setFormat(start, length, f)


def lines_from_ranges(text: str, ranges) -> list:
    """(tag, start, end) offsets in `text` (Python characters) -> per-line lists in UTF-16 units."""
    starts = [0]
    pos = text.find("\n")
    while pos != -1:
        starts.append(pos + 1)
        pos = text.find("\n", pos + 1)
    out: list[list] = [[] for _ in starts]
    import bisect

    def u16(line: int, col: int) -> int:
        s = starts[line]
        seg = text[s:s + col]
        return col + sum(1 for ch in seg if ord(ch) > 0xFFFF)

    for tag, a, b in ranges:
        la = bisect.bisect_right(starts, a) - 1
        lb = bisect.bisect_right(starts, max(a, b - 1)) - 1
        for line in range(la, lb + 1):
            s = starts[line]
            e = starts[line + 1] - 1 if line + 1 < len(starts) else len(text)
            c0, c1 = max(a, s) - s, min(b, e) - s
            if c1 > c0:
                x0 = u16(line, c0)
                out[line].append((x0, u16(line, c1) - x0, tag))
    return out


# ---------------------------------------------------------------- the text area
class LineNumberArea(QWidget):
    def __init__(self, editor: "CodeEditor"):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.gutter_width(), 0)

    def paintEvent(self, ev):
        self.editor.paint_gutter(ev)


class CodeEditor(QPlainTextEdit):
    """Plain text editor with optional line numbers. Fonts and colours come from a local style sheet because the
    kit's app-wide sheet sets one font size on every widget."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.gutter = LineNumberArea(self)
        self.show_numbers = True
        self.find_selections: list = []
        self.goto_line_hint = -1
        self.setFrameStyle(0)
        self.setTabStopDistance(40)
        self.blockCountChanged.connect(self._update_gutter_width)
        self.updateRequest.connect(self._update_gutter)
        self.cursorPositionChanged.connect(self._paint_selections)
        self.setAccessibleName("Text")

    # ---- look ------------------------------------------------------------------------
    def restyle(self, family: str, zoom: int):
        t = manager().theme
        f = text_font(family, zoom)
        self._font = f
        c = css_color(t.accent, 0.42)
        sel = f"rgba({c.red()},{c.green()},{c.blue()},{c.alphaF():.2f})"
        self.setStyleSheet(
            f'QPlainTextEdit {{ background: transparent; border: none; color: {t.text};'
            f' font-family: "{f.family()}"; font-size: {f.pixelSize()}px;'
            f' selection-background-color: {sel}; selection-color: {t.text}; }}'
            f'QScrollBar:horizontal {{ height: 10px; background: transparent; margin: 2px; }}'
            f'QScrollBar::handle:horizontal {{ background: rgba(255,255,255,0.16); border-radius: 3px; min-width: 36px; }}'
            f'QScrollBar::handle:horizontal:hover {{ background: rgba(255,255,255,0.30); }}')
        self.setFont(f)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
        self._update_gutter_width()
        self._paint_selections()
        self.gutter.update()

    def set_show_numbers(self, on: bool):
        self.show_numbers = on
        self.gutter.setVisible(on)
        self._update_gutter_width()

    def set_wrap(self, on: bool):
        self.setLineWrapMode(QPlainTextEdit.WidgetWidth if on else QPlainTextEdit.NoWrap)

    # ---- gutter ----------------------------------------------------------------------
    def gutter_width(self) -> int:
        if not self.show_numbers:
            return 0
        digits = max(3, len(str(max(1, self.blockCount()))))
        return 14 + self.fontMetrics().horizontalAdvance("9") * digits + 10

    def _update_gutter_width(self, *_):
        self.setViewportMargins(self.gutter_width(), 0, 0, 0)

    def _update_gutter(self, rect, dy):
        if dy:
            self.gutter.scroll(0, dy)
        else:
            self.gutter.update(0, rect.y(), self.gutter.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_gutter_width()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        cr = self.contentsRect()
        self.gutter.setGeometry(QRect(cr.left(), cr.top(), self.gutter_width(), cr.height()))

    def paint_gutter(self, ev):
        t = manager().theme
        p = QPainter(self.gutter)
        p.fillRect(ev.rect(), css_color(t.hover_bg, 0.8))
        p.setPen(css_color(t.border, 1.4))
        p.drawLine(self.gutter.width() - 1, ev.rect().top(), self.gutter.width() - 1, ev.rect().bottom())
        p.setFont(self.font())
        block = self.firstVisibleBlock()
        n = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        cur = self.textCursor().blockNumber()
        fh = self.fontMetrics().height()
        while block.isValid() and top <= ev.rect().bottom():
            if block.isVisible() and bottom >= ev.rect().top():
                p.setPen(QColor(t.accent) if n == cur else css_color(t.text_faint, 1.15))
                p.drawText(QRectF(0, top, self.gutter.width() - 10, fh), Qt.AlignRight | Qt.AlignVCenter, str(n + 1))
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            n += 1
        p.end()

    # ---- highlights ------------------------------------------------------------------
    def set_find_selections(self, sels: list):
        self.find_selections = sels
        self._paint_selections()

    def _paint_selections(self):
        t = manager().theme
        cur = QTextEdit.ExtraSelection()
        cur.format.setBackground(css_color(t.hover_bg, 1.1))
        cur.format.setProperty(QTextFormat.FullWidthSelection, True)
        cur.cursor = self.textCursor()
        cur.cursor.clearSelection()
        self.setExtraSelections([cur] + self.find_selections)
        self.gutter.update()

    # files dropped on the text open as tabs instead of pasting their names
    def canInsertFromMimeData(self, source):
        if source.hasUrls() and any(u.isLocalFile() for u in source.urls()):
            return True
        return super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source):
        if source.hasUrls() and any(u.isLocalFile() for u in source.urls()):
            win = self.window()
            if hasattr(win, "open_paths"):
                win.open_paths([u.toLocalFile() for u in source.urls() if u.isLocalFile()])
            return
        super().insertFromMimeData(source)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            win = self.window()
            if hasattr(win, "zoom"):
                win.zoom(1 if e.angleDelta().y() > 0 else -1)
                e.accept()
                return
        super().wheelEvent(e)
