"""Syntax colouring: language detection, Pygments token -> colour tags, and a small log-file lexer.

Plain Python (no Tk). The GUI asks this module two things: "which language is this file?" and "which
character ranges should get which colour tag?". The colours come from the active app theme, so syntax
colours follow dark and light themes, and every colour is nudged until it is readable on the page.
"""
from __future__ import annotations

import bisect
import os
import re
from typing import Iterator

from pygments.lexer import RegexLexer
from pygments.lexers import get_all_lexers, get_lexer_by_name, get_lexer_for_filename
from pygments.token import Token
from pygments.util import ClassNotFound

from . import colours as T

AUTO = "Auto-detect"
PLAIN = "Plain text"

# ------------------------------------------------------------------ a small lexer for log files
Log = Token.Log


class LogLexer(RegexLexer):
    """Colours timestamps, severity words, IP addresses, URLs and [bracketed] parts of a log line."""
    name = "Log"
    aliases = ["tvlog"]
    filenames = ["*.log"]
    flags = re.IGNORECASE

    tokens = {
        "root": [
            (r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?", Log.Date),
            (r"\b\d{1,2}:\d{2}:\d{2}(?:[.,]\d+)?\b", Log.Date),
            (r"\b(?:fatal|critical|severe|panic)\b", Log.Fatal),
            (r"\b(?:error|err|fail(?:ed|ure)?|exception|traceback|denied|refused)\b", Log.Error),
            (r"\b(?:warn(?:ing)?)\b", Log.Warn),
            (r"\b(?:info|notice|success)\b", Log.Info),
            (r"\b(?:debug|trace|verbose)\b", Log.Debug),
            (r"https?://[^\s\"'<>)\]]+", Token.Name.Tag),
            (r"\b\d{1,3}(?:\.\d{1,3}){3}\b", Token.Number),
            (r"\[[^\]\n]{0,80}\]", Token.Name.Namespace),
            (r'"[^"\n]{0,300}"', Token.String),
            (r"0x[0-9a-f]+\b", Token.Number),
            (r"[^\s\[\"]+", Token.Text),
            (r"\s+", Token.Text),
            (r".", Token.Text),
        ],
    }


# ------------------------------------------------------------------ languages
# (name shown in the picker, Pygments alias)
CURATED = [
    ("Markdown", "markdown"), ("JSON", "json"), ("YAML", "yaml"), ("Log", "tvlog"), ("TOML", "toml"),
    ("INI", "ini"), ("XML", "xml"), ("HTML", "html"), ("CSS", "css"), ("JavaScript", "javascript"),
    ("TypeScript", "typescript"), ("Python", "python"), ("SQL", "sql"), ("Bash", "bash"),
    ("PowerShell", "powershell"), ("Batch file", "batch"), ("C", "c"), ("C++", "cpp"), ("C#", "csharp"),
    ("Java", "java"), ("Go", "go"), ("Rust", "rust"), ("PHP", "php"), ("Ruby", "ruby"), ("Diff", "diff"),
    ("Dockerfile", "docker"), ("Makefile", "make"),
]
_BY_NAME = {name: alias for name, alias in CURATED}
_all_cache: list | None = None


def _all_names() -> list[tuple[str, str]]:
    global _all_cache
    if _all_cache is None:
        curated_aliases = {a for _, a in CURATED}
        rest = []
        for name, aliases, _fn, _mt in get_all_lexers():
            if not aliases or aliases[0] in curated_aliases or name in _BY_NAME:
                continue
            rest.append((name, aliases[0]))
        rest.sort(key=lambda t: t[0].lower())
        _all_cache = rest
    return _all_cache


def language_choices() -> list[str]:
    """Names for the language picker: Auto, Plain text, the common ones, then every other Pygments language."""
    return [AUTO, PLAIN] + [n for n, _ in CURATED] + [n for n, _ in _all_names()]


def _alias_for(name: str) -> str | None:
    if name in _BY_NAME:
        return _BY_NAME[name]
    for n, a in _all_names():
        if n == name:
            return a
    return None


def lexer_for_language(name: str):
    """Pygments lexer for a picker name, or None for plain text / unknown. Never raises."""
    if not name or name in (PLAIN, AUTO):
        return None
    if name == "Log":
        return LogLexer(stripnl=False, ensurenl=False)
    alias = _alias_for(name)
    if not alias:
        return None
    try:
        return get_lexer_by_name(alias, stripnl=False, ensurenl=False)
    except ClassNotFound:
        return None


def display_name_for_lexer(lexer) -> str:
    if lexer is None:
        return PLAIN
    if isinstance(lexer, LogLexer):
        return "Log"
    alias = lexer.aliases[0] if lexer.aliases else ""
    for n, a in CURATED:
        if a == alias:
            return n
    return lexer.name


_PLAIN_EXT = {".txt", ".text", ".csv", ".tsv", ".rtf", ".nfo", ".readme"}
_EXT_OVERRIDES = {".md": "Markdown", ".markdown": "Markdown", ".mdown": "Markdown", ".mdx": "Markdown", ".log": "Log", ".out": "Log",
                  ".ini": "INI", ".cfg": "INI", ".conf": "INI", ".toml": "TOML", ".jsonl": "JSON", ".ndjson": "JSON",
                  ".yml": "YAML", ".yaml": "YAML", ".json": "JSON", ".ps1": "PowerShell", ".psm1": "PowerShell",
                  ".bat": "Batch file", ".cmd": "Batch file", ".ts": "TypeScript", ".tsx": "TypeScript",
                  ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".jsx": "JavaScript",
                  ".sh": "Bash", ".sql": "SQL", ".patch": "Diff", ".diff": "Diff", ".htm": "HTML", ".svg": "XML", ".csproj": "XML"}
_SHEBANG = re.compile(r"^#!\s*(?:/usr/bin/env\s+)?(\S+)")
_SHEBANG_MAP = {"python": "Python", "python3": "Python", "bash": "Bash", "sh": "Bash", "zsh": "Bash",
                "node": "JavaScript", "ruby": "Ruby", "php": "PHP", "pwsh": "PowerShell"}
_LOG_LINE = re.compile(r"^\s*\[?(?:\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}|\d{2}:\d{2}:\d{2})", re.M)
_LEVEL = re.compile(r"\b(?:ERROR|WARN(?:ING)?|INFO|DEBUG|FATAL|TRACE)\b")


def detect_language(path: str, sample: str = "") -> str:
    """Best guess at the language, as a picker name. Uses the file name first, then the start of the text."""
    base = os.path.basename(path or "")
    ext = os.path.splitext(base)[1].lower()
    low = base.lower()
    if low in ("dockerfile",) or low.startswith("dockerfile."):
        return "Dockerfile"
    if low in ("makefile", "gnumakefile"):
        return "Makefile"
    if ext in _EXT_OVERRIDES:
        return _EXT_OVERRIDES[ext]
    if ext in _PLAIN_EXT:
        return _sniff(sample) or PLAIN
    if base:
        try:
            lex = get_lexer_for_filename(base, stripnl=False, ensurenl=False)
            return display_name_for_lexer(lex)
        except ClassNotFound:
            pass
    return _sniff(sample) or PLAIN


def _sniff(sample: str) -> str:
    head = (sample or "")[:4096]
    s = head.lstrip("\ufeff \t\r\n")
    if not s:
        return ""
    m = _SHEBANG.match(s)
    if m:
        prog = os.path.basename(m.group(1))
        return _SHEBANG_MAP.get(prog.rstrip("0123456789.") or prog, _SHEBANG_MAP.get(prog, ""))
    if s.startswith("<?xml"):
        return "XML"
    if re.match(r"<!doctype html|<html[\s>]", s, re.I):
        return "HTML"
    if s[0] in "{[" and _looks_json(head):
        return "JSON"
    if s.startswith("diff --git") or re.match(r"--- .+\n\+\+\+ ", s):
        return "Diff"
    if len(_LOG_LINE.findall(head)) >= 3 or (len(_LOG_LINE.findall(head)) >= 1 and len(_LEVEL.findall(head)) >= 3):
        return "Log"
    if len(re.findall(r"^#{1,6} \S", head, re.M)) >= 2:
        return "Markdown"
    return ""


def _looks_json(head: str) -> bool:
    s = head.lstrip()
    if s[0] == "{":
        return bool(re.match(r'\{\s*("(?:[^"\\\n]|\\.)*"\s*:|\})', s))
    return bool(re.match(r'\[\s*(\{|"|\d|-|true|false|null|\])', s))


# ------------------------------------------------------------------ token -> tag
# Pygments token type -> our tag name. Resolved by walking up the token's parents, so Keyword.Declaration
# finds Keyword. "" means "leave in the normal text colour".
_GROUPS = [
    (Token.Comment.Preproc, "pre"), (Token.Comment, "com"),
    (Token.Keyword.Type, "type"), (Token.Keyword.Constant, "builtin"), (Token.Keyword, "kw"),
    (Token.Operator.Word, "kw"), (Token.Operator, ""), (Token.Punctuation, ""),
    (Token.Name.Decorator, "deco"), (Token.Name.Function, "func"), (Token.Name.Class, "type"),
    (Token.Name.Namespace, "type"), (Token.Name.Builtin, "builtin"), (Token.Name.Constant, "builtin"),
    (Token.Name.Exception, "type"), (Token.Name.Tag, "tag"), (Token.Name.Attribute, "attr"),
    (Token.Name.Variable, ""), (Token.Name, ""),
    (Token.String.Escape, "esc"), (Token.String.Regex, "esc"), (Token.String.Interpol, "esc"), (Token.String, "str"),
    (Token.Number, "num"), (Token.Literal.Date, "num"), (Token.Literal, "str"),
    (Token.Generic.Heading, "head"), (Token.Generic.Subheading, "head"), (Token.Generic.Strong, "strong"),
    (Token.Generic.Emph, "emph"), (Token.Generic.Inserted, "ins"), (Token.Generic.Deleted, "del"),
    (Token.Generic.Error, "err"), (Token.Generic.Traceback, "err"), (Token.Generic.Output, "out"),
    (Token.Generic.Prompt, "prompt"), (Token.Generic, ""), (Token.Error, "err"),
    (Log.Date, "date"), (Log.Fatal, "fatal"), (Log.Error, "err"), (Log.Warn, "warn"), (Log.Info, "info"),
    (Log.Debug, "out"),
]
_GROUP_MAP = dict(_GROUPS)
_cache: dict = {}
SYN_PREFIX = "syn_"


def tag_for(ttype) -> str:
    """Tag name for a Pygments token type, or '' when it should keep the normal text colour."""
    try:
        return _cache[ttype]
    except KeyError:
        pass
    t, found = ttype, ""
    while t is not None:
        if t in _GROUP_MAP:
            found = _GROUP_MAP[t]
            break
        t = t.parent
    _cache[ttype] = found
    return found


TAG_NAMES = sorted({g for _, g in _GROUPS if g})


def ensure_contrast(color: str, bg: str, minimum: float = 4.5) -> str:
    """Move `color` towards white (dark pages) or black (light pages) until it reads on `bg`."""
    target = "#FFFFFF" if T.is_dark(bg) else "#000000"
    c = color
    for i in range(1, 21):
        if T.contrast(c, bg) >= minimum:
            return c
        c = T.mix(color, target, i * 0.05)
    return c


def syntax_colours(p: dict, bg: str | None = None) -> dict[str, str]:
    """tag name (without prefix) -> hex colour, built from a palette and checked against the page colour.

    `p` has the keys CYAN, TEAL, GOLD, AMBER, COPPER, ICE, TEXT, TEXT_MUTED, ERROR and VOID_PANEL (the page);
    gui/editor.py builds it from the glass theme."""
    bg = bg or p["VOID_PANEL"]
    raw = {
        "kw": p["CYAN"], "type": T.mix(p["CYAN"], p["TEXT"], 0.4), "func": p["GOLD"], "deco": T.mix(p["COPPER"], p["TEXT"], 0.3),
        "builtin": p["AMBER"], "tag": p["TEAL"], "attr": T.mix(p["TEAL"], p["GOLD"], 0.45),
        "str": T.mix(p["GOLD"], p["TEXT"], 0.2), "esc": p["AMBER"], "num": T.mix(p["AMBER"], p["ICE"], 0.35),
        "com": T.mix(p["TEXT_MUTED"], bg, 0.05), "pre": p["COPPER"], "head": p["GOLD"], "strong": p["ICE"],
        "emph": T.mix(p["TEXT"], p["CYAN"], 0.5), "ins": p["TEAL"], "del": p["ERROR"], "err": p["ERROR"],
        "out": p["TEXT_MUTED"], "prompt": p["TEAL"], "date": T.mix(p["CYAN"], p["TEXT_MUTED"], 0.5),
        "fatal": p["ERROR"], "warn": p["AMBER"], "info": p["TEAL"],
    }
    return {k: ensure_contrast(v, bg) for k, v in raw.items()}


# ------------------------------------------------------------------ offsets -> Tk indexes
_ASTRAL = re.compile("[\U00010000-\U0010ffff]")


class LineIndex:
    """Turns a character offset in `text` into Tk's "line.column" index without walking the widget.

    Tk counts characters outside the Basic Multilingual Plane (most emoji) as two columns, so lines that
    contain one are measured that way.
    """

    def __init__(self, text: str):
        starts = [0]
        find = text.find
        pos = find("\n")
        while pos != -1:
            starts.append(pos + 1)
            pos = find("\n", pos + 1)
        self.starts = starts
        self.text = text
        self.astral_lines: set[int] = set()
        if _ASTRAL.search(text):
            for m in _ASTRAL.finditer(text):
                self.astral_lines.add(bisect.bisect_right(starts, m.start()) - 1)

    def at(self, offset: int) -> str:
        line = bisect.bisect_right(self.starts, offset) - 1
        start = self.starts[line]
        col = offset - start
        if line in self.astral_lines:
            col += len(_ASTRAL.findall(self.text, start, offset))
        return f"{line + 1}.{col}"


def iter_tag_ranges(text: str, lexer) -> Iterator[tuple[str, int, int]]:
    """Yield (tag, start offset, end offset) for every coloured piece of `text`. Lazy, so it can be sliced.

    Lexers match whole lines ending in "\n", so the last line (often with no line break, and where you usually
    type) is lexed with one added and every range is clipped back to the real text."""
    if lexer is None or not text:
        return
    n = len(text)
    feed = text if text.endswith("\n") else text + "\n"
    pending_tag, pending_start, pending_end = "", 0, 0
    for start, ttype, value in lexer.get_tokens_unprocessed(feed):
        if start >= n:
            break
        tag = tag_for(ttype)
        end = min(start + len(value), n)
        if tag and pending_tag == tag and pending_end == start:
            pending_end = end
            continue
        if pending_tag:
            yield pending_tag, pending_start, pending_end
        pending_tag, pending_start, pending_end = (tag, start, end) if tag else ("", 0, 0)
    if pending_tag:
        yield pending_tag, pending_start, pending_end
