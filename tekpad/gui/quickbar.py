"""The quick-action toolbar under the menus (New, Open, Save ... Zoom out), Notepad++ style.

Buttons sit in groups with thin dividers between them. When the window is too narrow for all of them, the ones
that do not fit leave the bar and appear, in the same order and groups, in a "▾" menu at the end of the bar.
Nothing is ever squeezed, overlapped or hidden behind another control: the bar places every button itself and
only ever shows whole buttons. (0.2.0 bug: on a narrow window the old quick buttons slid under the Line numbers
box. Line numbers and the view switcher now live on their own row; see EditorPage.)
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QAction, QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QMenu, QWidget

from .theme.manager import css_color, manager
from .tool_icons import draw_tool_icon, tool_icon


def _k() -> float:
    return manager().base_px / 14


@dataclass
class Tool:
    action: QAction
    icon: str


class ToolButton(QAbstractButton):
    """A square icon button that runs one QAction. Never takes keyboard focus, so the text keeps it."""

    def __init__(self, action: QAction | None, icon: str, parent=None):
        super().__init__(parent)
        self.action, self.icon_name = action, icon
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)
        if action is not None:
            self.setAccessibleName(action.text().replace("&", ""))
            self.clicked.connect(action.trigger)
            action.changed.connect(self._sync)
            self._sync()

    def _sync(self):
        a = self.action
        tip = a.toolTip() or a.text().replace("&", "")
        sc = a.shortcut().toString(a.shortcut().SequenceFormat.NativeText)
        self.setToolTip(f"{tip} ({sc})" if sc and sc not in tip else tip)
        self.setEnabled(a.isEnabled())

    @staticmethod
    def side() -> int:
        return round(32 * _k())

    def sizeHint(self) -> QSize:
        s = self.side()
        return QSize(s, s)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, ev):
        t = manager().theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        rad = 8 * min(_k(), 2.0)
        if self.isEnabled() and (self.isDown() or self.isChecked()):
            p.setBrush(css_color(t.select_bg, 1.2))
            p.setPen(QPen(css_color(t.border_hot), 1))
            p.drawRoundedRect(r, rad, rad)
        elif self.isEnabled() and self.underMouse():
            p.setBrush(css_color(t.hover_bg, 1.4))
            p.setPen(QPen(css_color(t.border), 1))
            p.drawRoundedRect(r, rad, rad)
        col = QColor(t.text) if self.isEnabled() else css_color(t.text_faint)
        isz = self.width() * 0.62
        draw_tool_icon(p, self.icon_name, QRectF((self.width() - isz) / 2, (self.height() - isz) / 2, isz, isz), col,
                       1.6)
        p.end()


class Divider(QWidget):
    """Thin vertical line between groups."""

    @staticmethod
    def span() -> int:
        return round(13 * _k())

    def sizeHint(self) -> QSize:
        return QSize(self.span(), ToolButton.side())

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setPen(QPen(css_color(manager().theme.border_hot, 0.55), 1))
        x = self.width() // 2
        inset = round(self.height() * 0.2)
        p.drawLine(x, inset, x, self.height() - inset)
        p.end()


class MoreButton(ToolButton):
    """The "▾" at the end of the bar. Opens a menu with every action that did not fit."""

    def __init__(self, bar: "QuickBar"):
        super().__init__(None, "more", bar)
        self.bar = bar
        self.setToolTip("More actions")
        self.setAccessibleName("More actions ▾")
        self.clicked.connect(self.show_menu)
        self.menu: QMenu | None = None

    def show_menu(self):
        self.menu = self.bar.overflow_menu(self)
        self.menu.popup(self.mapToGlobal(self.rect().bottomLeft()))


class QuickBar(QWidget):
    """groups: [[Tool, Tool], [Tool], ...]. The bar's height is one button; its width is whatever it is given."""

    def __init__(self, groups: list[list[Tool]], parent=None):
        super().__init__(parent)
        self.groups = groups
        self.buttons: list[ToolButton] = []
        self.group_of: dict[ToolButton, int] = {}
        self.items: list[QWidget] = []           # buttons and dividers, in order
        text = QColor(manager().theme.text)
        for gi, group in enumerate(groups):
            if gi:
                d = Divider(self)
                self.items.append(d)
            for tool in group:
                if tool.action.icon().isNull():
                    tool.action.setIcon(tool_icon(tool.icon, text))
                b = ToolButton(tool.action, tool.icon, self)
                self.buttons.append(b)
                self.group_of[b] = gi
                self.items.append(b)
        self.more = MoreButton(self)
        self._hidden: list[ToolButton] = []
        self.setAccessibleName("Quick actions")

    # ---- sizes ---------------------------------------------------------------------
    @staticmethod
    def spacing() -> int:
        return max(1, round(2 * _k()))

    @staticmethod
    def margin() -> int:
        return round(6 * _k())

    def _w(self, w: QWidget) -> int:
        return Divider.span() if isinstance(w, Divider) else ToolButton.side()

    def full_width(self) -> int:
        sp = self.spacing()
        return 2 * self.margin() + sum(self._w(w) for w in self.items) + sp * (len(self.items) - 1)

    def sizeHint(self) -> QSize:
        return QSize(self.full_width(), ToolButton.side() + 2 * round(3 * _k()))

    def minimumSizeHint(self) -> QSize:
        return QSize(2 * self.margin() + ToolButton.side(), self.sizeHint().height())

    # ---- placing -------------------------------------------------------------------
    def plan(self, width: int) -> list[QWidget]:
        """Which items are shown at this width (in order). The rest go to the ▾ menu."""
        if width >= self.full_width():
            return list(self.items)
        sp, m = self.spacing(), self.margin()
        limit = width - 2 * m - ToolButton.side() - sp      # room left once the ▾ button is in place
        shown, x = [], 0
        for w in self.items:
            need = x + self._w(w)
            if need > limit:
                break
            shown.append(w)
            x = need + sp
        while shown and isinstance(shown[-1], Divider):
            shown.pop()
        return shown

    def _relayout(self):
        shown = self.plan(self.width())
        visible = set(shown)
        sp, m = self.spacing(), self.margin()
        side = ToolButton.side()
        y = (self.height() - side) // 2
        x = m
        for w in self.items:
            if w in visible:
                w.setGeometry(x, y, self._w(w), side)
                w.show()
                x += self._w(w) + sp
            else:
                w.hide()
        self._hidden = [b for b in self.buttons if b not in visible]
        if self._hidden:
            self.more.setGeometry(x, y, side, side)
            self.more.show()
            self.more.raise_()
        else:
            self.more.hide()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout()

    def showEvent(self, e):
        super().showEvent(e)
        self._relayout()

    # ---- the ▾ menu ------------------------------------------------------------------
    def hidden_actions(self) -> list[QAction]:
        return [b.action for b in self._hidden]

    def visible_actions(self) -> list[QAction]:
        return [b.action for b in self.buttons if b not in self._hidden and b.isVisible()]

    def overflow_menu(self, parent=None) -> QMenu:
        menu = QMenu(parent or self)
        last = None
        for b in self._hidden:
            g = self.group_of[b]
            if last is not None and g != last:
                menu.addSeparator()
            menu.addAction(b.action)
            last = g
        return menu

    def button_for(self, action: QAction) -> ToolButton:
        return next(b for b in self.buttons if b.action is action)
