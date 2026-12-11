"""TekPad's toolbar icons: line drawings made with QPainter on a 24x24 grid (same style as the glass kit's
icons.py), so they stay sharp at any scale, follow the theme colour and need no image files or icon licence.
Drawn for TekPad, MIT like the rest of the app."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def _line(p, x1, y1, x2, y2):
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))


def _poly(p, pts, close=False):
    path = QPainterPath(QPointF(*pts[0]))
    for pt in pts[1:]:
        path.lineTo(QPointF(*pt))
    if close:
        path.closeSubpath()
    p.drawPath(path)


def _page(p, x=5.0, y=3.0, w=14.0, h=18.0, fold=4.5):
    _poly(p, [(x, y), (x + w - fold, y), (x + w, y + fold), (x + w, y + h), (x, y + h)], close=True)
    _poly(p, [(x + w - fold, y), (x + w - fold, y + fold), (x + w, y + fold)])


def _new(p):
    _page(p, 4.5, 3, 13, 18)
    _line(p, 17.5, 14, 17.5, 21.5)
    _line(p, 13.75, 17.75, 21.25, 17.75)


def _open(p):
    _poly(p, [(3, 19), (3, 5.5), (9, 5.5), (11, 7.5), (19, 7.5), (19, 10)])
    _poly(p, [(3, 19), (6.2, 10.5), (21.5, 10.5), (18.3, 19)], close=True)


def _floppy(p, x=4.0, y=4.0, s=16.0):
    k = s / 16.0
    _poly(p, [(x, y), (x + 12.5 * k, y), (x + s, y + 3.5 * k), (x + s, y + s), (x, y + s)], close=True)
    p.drawRect(QRectF(x + 3.5 * k, y, 7.5 * k, 4.6 * k))
    p.drawRect(QRectF(x + 3 * k, y + 9 * k, 10 * k, 7 * k))


def _save(p):
    _floppy(p)


def _save_all(p):
    _poly(p, [(7, 3), (19, 3), (21.5, 5.5), (21.5, 17)])
    _floppy(p, 2.5, 6.5, 14.5)


def _close(p):
    _page(p, 3.5, 3, 13, 18)
    _line(p, 15, 14, 21, 20)
    _line(p, 21, 14, 15, 20)


def _close_all(p):
    _poly(p, [(7, 5.5), (7, 2.5), (17, 2.5), (19.5, 5)])
    _page(p, 3.5, 5.5, 12.5, 16)
    _line(p, 15, 14, 21, 20)
    _line(p, 21, 14, 15, 20)


def _print(p):
    _poly(p, [(7, 9), (7, 3.5), (17, 3.5), (17, 9)])
    p.drawRoundedRect(QRectF(3, 9, 18, 8), 1.5, 1.5)
    p.drawRect(QRectF(7, 14, 10, 6.5))
    p.drawEllipse(QPointF(17.6, 11.8), 0.5, 0.5)


def _cut(p):
    p.drawEllipse(QPointF(7, 17.5), 3, 3)
    p.drawEllipse(QPointF(17, 17.5), 3, 3)
    _line(p, 9.1, 15.3, 17.5, 3.5)
    _line(p, 14.9, 15.3, 6.5, 3.5)


def _copy(p):
    p.drawRoundedRect(QRectF(8.5, 8, 12, 13.5), 1.5, 1.5)
    _poly(p, [(15.5, 8), (15.5, 3), (3.5, 3), (3.5, 16.5), (8.5, 16.5)])


def _paste(p):
    _poly(p, [(8.5, 4.5), (5, 4.5), (5, 21), (19, 21), (19, 4.5), (15.5, 4.5)])
    p.drawRoundedRect(QRectF(8.5, 2.5, 7, 4), 1, 1)
    _line(p, 8.5, 11.5, 15.5, 11.5)
    _line(p, 8.5, 15.5, 13.5, 15.5)


def _undo(p):
    path = QPainterPath(QPointF(5, 9.5))
    path.lineTo(QPointF(14, 9.5))
    path.cubicTo(QPointF(21.5, 9.5), QPointF(21.5, 19.5), QPointF(14, 19.5))
    path.lineTo(QPointF(9, 19.5))
    p.drawPath(path)
    _poly(p, [(9, 5.5), (5, 9.5), (9, 13.5)])


def _redo(p):
    path = QPainterPath(QPointF(19, 9.5))
    path.lineTo(QPointF(10, 9.5))
    path.cubicTo(QPointF(2.5, 9.5), QPointF(2.5, 19.5), QPointF(10, 19.5))
    path.lineTo(QPointF(15, 19.5))
    p.drawPath(path)
    _poly(p, [(15, 5.5), (19, 9.5), (15, 13.5)])


def _lens(p, cx=10.0, cy=10.0, r=6.0):
    p.drawEllipse(QPointF(cx, cy), r, r)
    d = r / math.sqrt(2)
    _line(p, cx + d, cy + d, 20.5, 20.5)


def _find(p):
    _lens(p)


def _replace(p):
    _lens(p, 9, 9, 5.5)
    _poly(p, [(14, 15.5), (21, 15.5)])
    _poly(p, [(18.5, 13), (21, 15.5), (18.5, 18)])
    _poly(p, [(21, 20.5), (14, 20.5)])
    _poly(p, [(16.5, 18), (14, 20.5), (16.5, 23)])


def _zoom_in(p):
    _lens(p)
    _line(p, 7, 10, 13, 10)
    _line(p, 10, 7, 10, 13)


def _zoom_out(p):
    _lens(p)
    _line(p, 7, 10, 13, 10)


def _more(p):
    p.save()
    p.setBrush(p.pen().color())
    _poly(p, [(7, 9.5), (17, 9.5), (12, 15.5)], close=True)
    p.restore()


ICONS = {
    "new": _new, "open": _open, "save": _save, "save_all": _save_all, "close": _close, "close_all": _close_all,
    "print": _print, "cut": _cut, "copy": _copy, "paste": _paste, "undo": _undo, "redo": _redo,
    "find": _find, "replace": _replace, "zoom_in": _zoom_in, "zoom_out": _zoom_out, "more": _more,
}


def draw_tool_icon(p: QPainter, name: str, rect: QRectF, color: QColor, weight: float = 1.6) -> None:
    fn = ICONS[name]
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    s = min(rect.width(), rect.height()) / 24.0
    p.translate(rect.center().x() - 12 * s, rect.center().y() - 12 * s)
    p.scale(s, s)
    p.setPen(QPen(color, weight, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    fn(p)
    p.restore()


def tool_icon(name: str, color: QColor | str, size: int = 18, dpr: float = 2.0) -> QIcon:
    """A QIcon of a toolbar icon (used for the same action inside menus)."""
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    draw_tool_icon(p, name, QRectF(0, 0, size, size), QColor(color))
    p.end()
    return QIcon(pm)
