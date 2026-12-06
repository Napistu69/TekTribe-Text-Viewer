"""Markdown -> styled text pieces for the Rendered view.

This module knows nothing about Tk. It turns Markdown into a flow of `Seg` pieces: some text, the paragraph-level
style it sits in, and the small inline styles on top (bold, link, code ...). docview.py puts those pieces into a
read-only Text widget and maps the style names to fonts and colours, so the same pieces re-colour instantly when
the theme or zoom changes.

Safety: nothing here touches the network or the disk. Images become a text placeholder, raw HTML is shown as
literal text (never run), and a link is only clickable when it is an http:// or https:// address.
"""
from __future__ import annotations

import contextlib
import gc
import re
import textwrap
import threading
import unicodedata
from typing import Iterator, NamedTuple

import mistune

from . import highlight as H

MARKDOWN_EXTS = (".md", ".markdown", ".mdown")
PLUGINS = ("table", "strikethrough", "task_lists", "url")
BATCH = 300                      # pieces per batch handed to the text area
CODE_COLOUR_LIMIT = 100_000      # fenced code longer than this is shown without colour (stays quick)
CELL_WIDTH = 44                  # table cells wrap at this many characters
MAX_CHARS = 20 * 1024 * 1024     # files bigger than this are not shown as a page (memory), Plain and Syntax still work
MAX_DEPTH = 40                   # nesting deeper than this is shown flat, not followed
BULLETS = ("•", "◦", "▪")

SAFE_SCHEMES = ("http", "https")
_SAFE_URL = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*)://([^/?#\s]+)")

# inline style names (tags in the widget)
B, I, BI, S = "r_b", "r_i", "r_bi", "r_s"
CODE, LINK, DEAD, IMG, HTML, TASK = "r_c", "r_link", "r_deadlink", "r_img", "r_html", "r_task"
THEAD, TBORDER = "r_thead", "r_tborder"


class Seg(NamedTuple):
    text: str
    block: tuple                 # (kind, quote depth, list depth), e.g. ("h2", 0, 0) or ("li", 0, 1)
    inline: tuple = ()           # inline style names, plus syntax-colour tags inside code
    url: str = ""                # clickable http/https address, or "" when not a live link


def is_markdown_name(path: str) -> bool:
    return (path or "").lower().endswith(MARKDOWN_EXTS)


def safe_url(url: str) -> str:
    """The address when it is a plain http or https link, else ''. Nothing else ever opens."""
    url = (url or "").strip()
    if not url or re.search(r"[\s\x00-\x1f\u2028\u2029]", url):
        return ""
    m = _SAFE_URL.match(url)
    if not m or m.group(1).lower() not in SAFE_SCHEMES or not m.group(2):
        return ""
    return url


_gc_lock = threading.Lock()
_gc_users = 0
_gc_was_on = False


@contextlib.contextmanager
def _gc_paused():
    """Keep Python's cycle collector off while a helper thread parses.

    Parsing makes millions of small objects, which would start a collection *on the helper thread*. If that
    collection frees an old Tk object (a font, a variable, a closed window) from the wrong thread, Tcl aborts the
    whole program ("async handler deleted by the wrong thread"). With the collector paused, it only ever runs on
    the main thread, before and after.
    """
    global _gc_users, _gc_was_on
    with _gc_lock:
        if _gc_users == 0:
            _gc_was_on = gc.isenabled()
            gc.disable()
        _gc_users += 1
    try:
        yield
    finally:
        with _gc_lock:
            _gc_users -= 1
            if _gc_users == 0 and _gc_was_on:
                gc.enable()


def parse(source: str) -> list:
    """Markdown text -> list of tokens (mistune's tree). Pure Python, no network. May raise on absurd input.

    A fresh parser is built each time so two tabs can be read on two helper threads without sharing state.
    """
    with _gc_paused():
        return mistune.create_markdown(renderer=None, plugins=list(PLUGINS))(source)


def display_width(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else (0 if unicodedata.combining(c) else 1) for c in s)


def plain_text(children) -> str:
    """The words inside inline tokens, with all styling dropped (used for table cells and image alt text)."""
    out = []
    for t in children or []:
        k = t.get("type")
        if k in ("text", "codespan", "inline_html"):
            out.append(t.get("raw", ""))
        elif k in ("softbreak", "linebreak"):
            out.append(" ")
        elif k == "image":
            alt = plain_text(t.get("children"))
            out.append(f"[image: {alt}]" if alt else "[image]")
        else:
            out.append(plain_text(t.get("children")))
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _align(text: str, width: int, how) -> str:
    gap = max(0, width - display_width(text))
    if how == "right":
        return " " * gap + text
    if how == "center":
        left = gap // 2
        return " " * left + text + " " * (gap - left)
    return text + " " * gap


class _Walker:
    def __init__(self):
        self.buf: list[Seg] = []

    # ---------------------------------------------------------------- output plumbing
    def add(self, text, block, inline=(), url=""):
        if text:
            self.buf.append(Seg(text, block, tuple(inline), url))

    def take(self) -> list:
        out, self.buf = self.buf, []
        return out

    def more(self) -> bool:
        return len(self.buf) >= BATCH

    # ---------------------------------------------------------------- inline
    def inline(self, children, block, flags=(), url="", dead=False, depth=0):
        for t in children or []:
            k = t.get("type")
            if k == "text":
                self.add(t.get("raw", ""), block, self._tags(flags, url, dead), url)
            elif k == "codespan":
                self.add(t.get("raw", ""), block, self._tags(flags, url, dead) + (CODE,), url)
            elif k == "softbreak":
                self.add(" ", block, self._tags(flags, url, dead), url)
            elif k == "linebreak":
                self.add("\n", block)
            elif k == "inline_html":
                self.add(t.get("raw", ""), block, (HTML,))
            elif k == "image":
                alt = plain_text(t.get("children"))
                self.add(f"[image: {alt}]" if alt else "[image]", block, self._tags(flags, url, dead) + (IMG,), url)
            elif depth >= MAX_DEPTH:
                self.add(plain_text([t]), block, self._tags(flags, url, dead), url)
            elif k in ("emphasis", "strong", "strikethrough"):
                self.inline(t.get("children"), block, tuple(flags) + (k,), url, dead, depth + 1)
            elif k == "link":
                target = safe_url((t.get("attrs") or {}).get("url", ""))
                self.inline(t.get("children"), block, flags, target, not target, depth + 1)
            elif t.get("children"):
                self.inline(t.get("children"), block, flags, url, dead, depth + 1)
            elif t.get("raw"):
                self.add(t["raw"], block, self._tags(flags, url, dead), url)

    @staticmethod
    def _tags(flags, url, dead) -> tuple:
        out = []
        bold, ital = "strong" in flags, "emphasis" in flags
        if bold and ital:
            out.append(BI)
        elif bold:
            out.append(B)
        elif ital:
            out.append(I)
        if "strikethrough" in flags:
            out.append(S)
        if url:
            out.append(LINK)
        elif dead:
            out.append(DEAD)
        return tuple(out)

    # ---------------------------------------------------------------- blocks
    def blocks(self, tokens, qd=0, ld=0, depth=0) -> Iterator[list]:
        for t in tokens or []:
            yield from self.block(t, qd, ld, depth)
            if self.more():
                yield self.take()

    def block(self, t, qd, ld, depth) -> Iterator[list]:
        k = t.get("type")
        if k == "blank_line":
            return
        if k in ("paragraph", "block_text"):
            b = ("p", qd, ld)
            self.inline(t.get("children"), b)
            self.add("\n", b)
        elif k == "heading":
            level = min(6, max(1, int((t.get("attrs") or {}).get("level", 1))))
            b = (f"h{level}", qd, ld)
            self.inline(t.get("children"), b)
            self.add("\n", b)
        elif k == "thematic_break":
            self.add("\n", ("gap", qd, ld))
            self.add("\n", ("hr", qd, ld))
            self.add("\n", ("gap", qd, ld))
        elif k == "block_code":
            yield from self.code(t, qd, ld)
        elif k == "block_quote":
            if depth >= MAX_DEPTH:
                self.add(plain_text(t.get("children")) + "\n", ("p", qd, ld))
            else:
                yield from self.blocks(t.get("children"), qd + 1, ld, depth + 1)
                if qd == 0:
                    self.add("\n", ("gap", qd, ld))
        elif k == "list":
            yield from self.list_(t, qd, ld, depth)
        elif k == "table":
            yield from self.table(t, qd, ld)
        elif k == "block_html":
            raw = (t.get("raw") or "").rstrip("\n")
            for line in raw.split("\n"):
                self.add(line + "\n", ("html", qd, ld), (HTML,))
            self.add("\n", ("gap", qd, ld))
        elif t.get("children"):
            yield from self.blocks(t.get("children"), qd, ld, depth + 1)
        elif t.get("raw"):
            self.add(t["raw"].rstrip("\n") + "\n", ("p", qd, ld))

    def code(self, t, qd, ld) -> Iterator[list]:
        raw = (t.get("raw") or "").rstrip("\n")
        info = ((t.get("attrs") or {}).get("info") or "").strip()
        word = info.split()[0] if info else ""
        b = ("code", qd, ld)
        pad = ("codepad", qd, ld)
        self.add("\n", pad)
        lexer = None
        if word and len(raw) <= CODE_COLOUR_LIMIT:
            try:
                from pygments.lexers import get_lexer_by_name
                lexer = get_lexer_by_name(word.strip("{}.").lower(), stripnl=False, ensurenl=False)
            except Exception:                         # unknown language name: show it uncoloured
                lexer = None
        if lexer is not None:
            pos = 0
            try:
                for tag, s, e in H.iter_tag_ranges(raw, lexer):
                    if s > pos:
                        self.add(raw[pos:s], b)
                    self.add(raw[s:e], b, (H.SYN_PREFIX + tag,))
                    pos = e
                    if self.more():
                        yield self.take()
            except Exception:                         # a lexer bug must not break the page: show the rest plain
                pass
            self.add(raw[pos:], b)
        else:
            lines = raw.split("\n")
            for i in range(0, len(lines), 200):
                self.add("\n".join(lines[i:i + 200]) + ("\n" if i + 200 < len(lines) else ""), b)
                if self.more():
                    yield self.take()
        self.add("\n", b)
        self.add("\n", pad)
        self.add("\n", ("gap", qd, ld))

    def list_(self, t, qd, ld, depth) -> Iterator[list]:
        attrs = t.get("attrs") or {}
        ordered = bool(attrs.get("ordered"))
        number = attrs.get("start")
        number = number if isinstance(number, int) and number >= 0 else 1
        if depth >= MAX_DEPTH:
            self.add(plain_text([c for it in t.get("children") or [] for c in it.get("children") or []]) + "\n", ("p", qd, ld))
            return
        for item in t.get("children") or []:
            marker = f"{number}." if ordered else BULLETS[ld % len(BULLETS)]
            number += 1
            if item.get("type") == "task_list_item":
                done = bool((item.get("attrs") or {}).get("checked"))
                marker = "☑" if done else "☐"
            first = True
            b = ("li", qd, ld)
            for child in item.get("children") or []:
                ck = child.get("type")
                if first and ck in ("paragraph", "block_text"):
                    self.add(marker, b, (TASK,) if item.get("type") == "task_list_item" else ())
                    self.add("\t", b)
                    self.inline(child.get("children"), b)
                    self.add("\n", b)
                elif first and ck != "blank_line":
                    self.add(marker, b, (TASK,) if item.get("type") == "task_list_item" else ())
                    self.add("\n", b)
                    yield from self.block(child, qd, ld + 1, depth + 1)
                elif ck == "blank_line":
                    continue
                elif ck == "list":
                    yield from self.list_(child, qd, ld + 1, depth + 1)
                else:
                    yield from self.block(child, qd, ld + 1, depth + 1)
                if ck != "blank_line":
                    first = False
                if self.more():
                    yield self.take()
            if first:                                  # an empty item still shows its marker
                self.add(marker, b)
                self.add("\n", b)
        if ld == 0:
            self.add("\n", ("gap", qd, ld))

    def table(self, t, qd, ld) -> Iterator[list]:
        rows, aligns, head_rows = [], [], 0
        for part in t.get("children") or []:
            kind = part.get("type")
            cells_of = [part] if kind == "table_head" else (part.get("children") or [])
            for row in cells_of:
                cells = row.get("children") or []
                if kind == "table_head":
                    head_rows += 1
                rows.append([plain_text(c.get("children")) for c in cells])
                if len(aligns) < len(cells):
                    aligns += [None] * (len(cells) - len(aligns))
                for i, c in enumerate(cells):
                    a = (c.get("attrs") or {}).get("align")
                    if a:
                        aligns[i] = a
        if not rows:
            return
        cols = max(len(r) for r in rows)
        aligns += [None] * (cols - len(aligns))
        wrapped = []
        for r in rows:
            r = r + [""] * (cols - len(r))
            wrapped.append([textwrap.wrap(c, CELL_WIDTH, break_long_words=True) or [""] for c in r])
        widths = [max(display_width(line) for row in wrapped for line in row[i]) for i in range(cols)]
        b = ("table", qd, ld)

        def rule(left, mid, right):
            self.add(left + mid.join("─" * (w + 2) for w in widths) + right + "\n", b, (TBORDER,))

        rule("┌", "┬", "┐")
        for n, row in enumerate(wrapped):
            height = max(len(c) for c in row)
            for ln in range(height):
                self.add("│", b, (TBORDER,))
                for i, cell in enumerate(row):
                    text = cell[ln] if ln < len(cell) else ""
                    self.add(" " + _align(text, widths[i], aligns[i]) + " ", b, (THEAD,) if n < head_rows else ())
                    self.add("│", b, (TBORDER,))
                self.add("\n", b)
            if n == head_rows - 1 and n < len(wrapped) - 1:
                rule("├", "┼", "┤")
            if self.more():
                yield self.take()
        rule("└", "┴", "┘")
        self.add("\n", ("gap", qd, ld))


class Stream:
    """Iterator over batches of Seg for a whole document. `.fraction` says how far along it is (0 to 1)."""

    def __init__(self, tokens: list):
        self._walker = _Walker()
        self._total = max(1, len(tokens))
        self._done = 0
        self._gen = self._run(tokens)

    def _run(self, tokens):
        w = self._walker
        for t in tokens:
            yield from w.block(t, 0, 0, 0)
            self._done += 1
            if w.more():
                yield w.take()
        rest = w.take()
        if rest:
            yield rest

    @property
    def fraction(self) -> float:
        return min(1.0, self._done / self._total)

    def __iter__(self):
        return self

    def __next__(self) -> list:
        return next(self._gen)


def segments(tokens: list) -> Stream:
    """Batches of Seg for the whole document, a few hundred pieces at a time."""
    return Stream(tokens)


def render_text(source: str) -> list:
    """Everything at once (for tests and small jobs): all Seg pieces of `source`."""
    out = []
    for batch in segments(parse(source)):
        out.extend(batch)
    return out
