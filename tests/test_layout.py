"""Nothing overlaps, nothing is cut short, and the toolbar's ▾ menu holds exactly what did not fit.

Offscreen. Window sizes are logical pixels: 2560 is a 4K screen at 150%; 2100 stands in for Windows fonts that
run ~13% wider than the box's. The status-bar path is the one control allowed to end in "…" (the whole path is
in its tooltip).
"""
import os

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, QRect  # noqa: E402
from PySide6.QtGui import QFontMetrics  # noqa: E402
from PySide6.QtWidgets import (QApplication, QComboBox, QLabel, QLayout, QPushButton, QStyle,  # noqa: E402
                               QStyleOptionComboBox, QWidget)

from conftest import pump  # noqa: E402

FONT_MAX, SCALE_MAX = 28, 200
BIG = [(2560, 1400), (2100, 1400)]


# ---- helpers ------------------------------------------------------------------------------------
def shown(w: QWidget) -> bool:
    return w.isVisible() and w.width() > 0 and w.height() > 0


def layout_widgets(lay: QLayout) -> list[QWidget]:
    """Every widget a layout places, through nested layouts (they all share one parent widget)."""
    out = []
    for i in range(lay.count()):
        item = lay.itemAt(i)
        if item.widget() is not None:
            out.append(item.widget())
        elif item.layout() is not None:
            out += layout_widgets(item.layout())
    return out


def overlaps(root: QWidget) -> list[str]:
    bad = []
    for w in [root] + root.findChildren(QWidget):
        if not shown(w) or w.layout() is None:
            continue
        kids = [k for k in layout_widgets(w.layout()) if shown(k)]
        for i, a in enumerate(kids):
            for b in kids[i + 1:]:
                if a.geometry().adjusted(0, 0, -1, -1).intersects(b.geometry().adjusted(0, 0, -1, -1)):
                    bad.append(f"{describe(a)} overlaps {describe(b)}")
    return bad


def describe(w: QWidget) -> str:
    t = w.text() if hasattr(w, "text") and callable(w.text) else ""
    return f"{type(w).__name__}({t!r})" if t else (w.accessibleName() or type(w).__name__)


def cut_short(root: QWidget, allowed=()) -> list[str]:
    """Controls whose words do not fit, so they would be clipped or end in '…'."""
    from tekpad.gui.theme.widgets import ElidedLabel, IconTextButton, NavButton, SegmentedControl
    bad = []
    for w in [root] + root.findChildren(QWidget):
        if not shown(w) or w in allowed:
            continue
        if isinstance(w, ElidedLabel):
            if QFontMetrics(w.font()).horizontalAdvance(w._full) > w.width():
                bad.append(f"ElidedLabel {w._full!r}")
        elif isinstance(w, QLabel):
            if w.text() and not w.wordWrap() and w.textFormat() != 1 and "<" not in w.text():
                need = QFontMetrics(w.font()).horizontalAdvance(w.text())
                if need > w.contentsRect().width() + 1:
                    bad.append(f"label {w.text()!r} needs {need}px, has {w.contentsRect().width()}px")
        elif isinstance(w, IconTextButton):
            if w.width() < w.sizeHint().width() - 1:
                bad.append(f"button {w._label!r}")
        elif isinstance(w, QPushButton) and w.text():
            if w.width() < w.sizeHint().width() - 1:
                bad.append(f"button {w.text()!r}")
        elif isinstance(w, SegmentedControl):
            if w._seg_widths(w.width()) != w._natural_widths():
                bad.append(f"segments {[t for _, t in w.items]}")
        elif isinstance(w, NavButton):
            ok = (w.toolTip() == w.text()) if w.icon_only_mode else w.text_room() >= w.label_width()
            if not ok:
                bad.append(f"nav {w.text()!r}")
        elif isinstance(w, QComboBox):
            opt = QStyleOptionComboBox()
            w.initStyleOption(opt)
            field = w.style().subControlRect(QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxEditField, w)
            if QFontMetrics(w.font()).horizontalAdvance(w.currentText()) > field.width() + 1:
                bad.append(f"combo {w.currentText()!r} is cut ({field.width()}px for its text)")
    return bad


def toolbar_problems(win) -> list[str]:
    """Every toolbar button is either wholly visible and uncovered, or listed in the ▾ menu. Never both, never neither."""
    bar = win.page.quickbar
    bad = []
    hidden = set(bar.hidden_actions())
    area = bar.rect()
    vis = [b for b in bar.buttons if shown(b)]
    for b in bar.buttons:
        if shown(b) == (b.action in hidden):
            bad.append(f"{b.action.text()}: shown={shown(b)} in menu={b.action in hidden}")
    for b in vis + ([bar.more] if shown(bar.more) else []):
        if not area.contains(b.geometry()):
            bad.append(f"{describe(b)} sticks out of the bar")
        centre = b.mapTo(win, b.rect().center())
        hit = win.childAt(centre)
        if hit is not b and not b.isAncestorOf(hit):
            bad.append(f"{describe(b)} is covered by {describe(hit) if hit else None}")
    geo = [b.geometry() for b in vis] + ([bar.more.geometry()] if shown(bar.more) else [])
    for i, a in enumerate(geo):
        for c in geo[i + 1:]:
            if a.intersects(c):
                bad.append("two toolbar buttons overlap")
    if hidden:
        if not shown(bar.more):
            bad.append("buttons are hidden but there is no ▾ button")
        keep = [b.action for b in bar.buttons]
        if [keep.index(a) for a in bar.hidden_actions()] != list(range(len(keep) - len(hidden), len(keep))):
            bad.append("the hidden buttons are not the last ones")
    elif shown(bar.more):
        bad.append("▾ shown with nothing in it")
    return bad


def page_rect(page, w: QWidget) -> QRect:
    return QRect(w.mapTo(page, QPoint(0, 0)), w.size())


def scene(win, tmp_path):
    """The busiest editor: long path, a notice, the replace bar open."""
    deep = tmp_path / ("a_really_long_folder_name_" * 6)
    deep.mkdir(parents=True, exist_ok=True)
    p = deep / ("notes_with_a_rather_long_file_name_" * 2 + ".md")
    p.write_text("# Heading\n\nSome text with a [link](https://example.com).\n\n- one\n- two\n", encoding="utf-8")
    win.open_paths([str(p)])
    win.wait_idle()
    d = win.current_doc()
    d.banner("This file changed on disk.", [("Reload", lambda: None)], warn=True, key="disk")
    win.open_replace()
    pump(0.2)
    return d


# ---- the toolbar ▾ overflow ------------------------------------------------------------------------
@pytest.mark.parametrize("width,font,scale", [(900, 14, 150), (1300, 16, 150), (1600, 20, 200),
                                              (2100, FONT_MAX, SCALE_MAX), (2560, FONT_MAX, SCALE_MAX)])
def test_narrow_window_moves_extra_buttons_into_the_more_menu(make_window, tmp_path, width, font, scale):
    """At normal text the whole bar (~600 px) fits even the narrowest window TekPad allows (900 px), so the
    squeeze is made with bigger text, which is where it happens on a real 4K screen."""
    win = make_window(width=width, height=1400 if font == FONT_MAX else 900, font_size=font, ui_scale=scale)
    assert win.width() == width
    win.new_file()
    pump(0.1)
    bar = win.page.quickbar
    assert win.page.scroll.horizontalScrollBar().maximum() == 0
    assert toolbar_problems(win) == []
    assert bar.hidden_actions(), f"at {width}px every button fitted; this width should overflow"
    bar.more.click()
    pump(0.05)
    menu = bar.more.menu
    assert menu is not None and menu.isVisible()
    assert [a for a in menu.actions() if not a.isSeparator()] == bar.hidden_actions()
    menu.close()


def test_more_menu_items_really_work(make_window, tmp_path):
    p = tmp_path / "z.txt"
    p.write_text("zoom", encoding="utf-8")
    win = make_window([p], width=1300, height=900, font_size=16, ui_scale=150)
    bar = win.page.quickbar
    assert win.act["zoom_in"] in bar.hidden_actions()
    start = win.page.editor.font().pixelSize()
    bar.more.click()
    pump(0.05)
    next(a for a in bar.more.menu.actions() if a is win.act["zoom_in"]).trigger()
    assert win.page.editor.font().pixelSize() == start + 1


def test_wide_window_shows_every_button_and_no_more_menu(make_window):
    win = make_window(width=1920, height=1000)
    win.new_file()
    pump(0.1)
    bar = win.page.quickbar
    assert bar.hidden_actions() == [] and not bar.more.isVisible()
    assert len([b for b in bar.buttons if shown(b)]) == 16
    assert toolbar_problems(win) == []


def test_bar_reflows_when_the_window_grows_and_shrinks(make_window):
    win = make_window(width=1920, height=900)
    win.new_file()
    for w in (800, 1920, 1000, 2400):
        win.resize(w, 900)
        pump(0.1)
        assert toolbar_problems(win) == [], w


# ---- the 0.2.0 bug: quick buttons slid under the Line numbers switch ------------------------------------------
@pytest.mark.parametrize("width,font,scale", [(900, 10, 100), (1300, 16, 150), (1400, 10, 100),
                                              (2560, FONT_MAX, SCALE_MAX), (2100, FONT_MAX, SCALE_MAX)])
def test_line_numbers_switch_never_overlaps_the_toolbar(make_window, tmp_path, width, font, scale):
    win = make_window(width=width, height=1400 if font == FONT_MAX else 800, font_size=font, ui_scale=scale)
    scene(win, tmp_path)
    page = win.page
    lines = page_rect(page, page.lines)
    bar = page_rect(page, page.toolbar_panel)
    assert lines.top() >= bar.bottom(), "Line numbers must sit on its own row under the toolbar"
    for b in page.quickbar.buttons + [page.quickbar.more]:
        if shown(b):
            assert not page_rect(page, b).intersects(lines), f"{describe(b)} is under Line numbers at {width}px"
    for other in (page.view_switch, page.lang, page.wrap):
        assert not page_rect(page, other).intersects(lines)
    page.scroll.ensureWidgetVisible(page.lines)          # at big text the page scrolls down to it
    pump(0.05)
    hit = win.childAt(page.lines.switch.mapTo(win, page.lines.switch.rect().center()))
    assert hit is page.lines.switch or page.lines.switch.isAncestorOf(hit)
    page.lines.switch.click()
    assert win.settings.line_numbers is False


# ---- large text: 28 pt at 200% -------------------------------------------------------------------------
@pytest.mark.parametrize("width,height", BIG)
@pytest.mark.parametrize("view", ["rendered", "syntax"])
def test_editor_at_large_text_neither_overlaps_nor_cuts(make_window, tmp_path, width, height, view):
    win = make_window(width=width, height=height, font_size=FONT_MAX, ui_scale=SCALE_MAX)
    scene(win, tmp_path)
    win.set_view(view)
    win.wait_idle()
    pump(0.2)
    page = win.page
    assert page.findbar.isVisible() and page.banner.isVisible()
    assert page.scroll.horizontalScrollBar().maximum() == 0, "the editor page is wider than the window"
    assert overlaps(page) == []
    assert cut_short(page, allowed={page.status.path}) == []
    assert cut_short(win.titlebar) == []
    assert toolbar_problems(win) == []
    assert page.status.path.toolTip() == win.current_doc().path        # the one allowed '…' keeps the whole path


@pytest.mark.parametrize("width,height", BIG)
def test_go_to_bar_and_empty_page_at_large_text(make_window, tmp_path, width, height):
    win = make_window(width=width, height=height, font_size=FONT_MAX, ui_scale=SCALE_MAX)
    page = win.page
    assert overlaps(page) == [] and cut_short(page, allowed={page.status.path}) == []
    scene(win, tmp_path)
    win.open_goto()
    pump(0.1)
    assert overlaps(page) == [] and cut_short(page, allowed={page.status.path}) == []


@pytest.mark.parametrize("width,height,font,scale", [(w, h, FONT_MAX, SCALE_MAX) for w, h in BIG] + [(1600, 1000, 10, 100)])
def test_settings_pages_at_large_text(make_window, width, height, font, scale):
    win = make_window(width=width, height=height, font_size=font, ui_scale=scale)
    for key in ("general", "files", "appearance", "updates"):
        win.open_settings(key)
        pump(0.15)
        panel = win.settings_panel
        sa = panel.pages[key]
        assert sa.horizontalScrollBar().maximum() == 0, f"settings page {key} is wider than the window"
        assert overlaps(sa.widget()) == [], key
        assert cut_short(sa.widget()) == [], key
        navs = [b for b in panel.nav_buttons.values()]
        assert cut_short(navs[0].parentWidget()) == [], key


@pytest.mark.parametrize("width,height", BIG)
def test_about_page_at_large_text(make_window, width, height):
    win = make_window(width=width, height=height, font_size=FONT_MAX, ui_scale=SCALE_MAX)
    win.navigate("about")
    pump(0.15)
    about = win.pages["about"]
    assert about.scroll.horizontalScrollBar().maximum() == 0
    assert overlaps(about) == [] and cut_short(about) == []


def test_language_word_is_centred_on_its_picker(make_window):
    win = make_window(width=1600, height=1000)
    win.new_file()
    pump(0.1)
    page = win.page
    a = page_rect(page, page.lang_label).center().y()
    b = page_rect(page, page.lang).center().y()
    assert abs(a - b) <= 2


def test_the_tests_measure_real_fonts(app):
    """The layout tests are only meaningful if text is measured with a real font (see conftest.py)."""
    from PySide6.QtGui import QFontDatabase, QFontInfo
    assert QFontDatabase.families(), "no fonts found: the layout tests would measure a fallback font"
    from tekpad.gui.theme.manager import manager
    assert QFontInfo(manager().ui_font(1.0, 400)).family() in QFontDatabase.families()
