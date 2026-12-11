"""One open tab: its file, its text (a QTextDocument that outlives any widget), colours and preview.

Reading the file, working out syntax colours and reading Markdown all run on helper threads; their results come
back to the window thread through Qt signals, so the window never freezes on a big file.
"""
from __future__ import annotations

import os
import threading

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QPlainTextDocumentLayout

from .. import highlight as H
from .. import reader, render, writer
from ..reader import LoadedText, ViewerError
from .editor import SyntaxHighlighter, lines_from_ranges

LOADING, READY, ERROR, BINARY = "loading", "ready", "error", "binary"
PLAIN, SYNTAX, RENDERED = "plain", "syntax", "rendered"
MB = 1024 * 1024
EDIT_DELAY_MS = 300        # colours and the preview catch up this long after you stop typing


def path_key(path: str) -> str:
    """Same file, same key (Windows paths are not case-sensitive)."""
    return os.path.normcase(os.path.abspath(path)) if path else ""


class Doc(QObject):
    changed = Signal()                     # title, unsaved mark, status or banners changed
    loaded = Signal()                      # the file has been read (or failed)
    rendered_ready = Signal()
    _load_done = Signal(object, object, int)
    _hl_done = Signal(object, int)
    _render_done = Signal(object, int)

    def __init__(self, win, path: str | None = None, untitled: str = "", view: str = SYNTAX):
        super().__init__(win)
        self.win = win
        self.path = os.path.abspath(path) if path else ""
        self.key = path_key(self.path)
        self.untitled = untitled
        self.info: LoadedText | None = None
        self.state = LOADING if self.path else READY
        self.error_text = ""
        self.view = view
        self.language = ""                   # "" = what detect_language found
        self.detected = H.PLAIN
        self.banners: dict[str, tuple] = {}  # key -> (text, [(label, callback)], warn)
        self.stamp = None
        self._changed_stamp = None
        self._missing_noted = False
        self.force_text = False
        self.big_plain = False
        self.cursor_pos = 0
        self.scroll = (0, 0)
        self.r_scroll = 0
        self.edit_rev = 0
        self.closed = False

        self.qdoc = QTextDocument(self)
        self.qdoc.setDocumentLayout(QPlainTextDocumentLayout(self.qdoc))
        self.qdoc.modificationChanged.connect(lambda _m: self.changed.emit())
        self.qdoc.contentsChanged.connect(self._on_edit)
        self.highlighter = SyntaxHighlighter(self)
        self.rendered_doc: QTextDocument | None = None
        self.segs: list | None = None
        self.rendered_stale = True

        self._gen = 0
        self._hl_timer = QTimer(self, singleShot=True, interval=EDIT_DELAY_MS, timeout=self.start_highlight)
        self._render_timer = QTimer(self, singleShot=True, interval=EDIT_DELAY_MS, timeout=self.start_render)
        self._hl_running = self._hl_again = False
        self._render_running = self._render_again = False
        self._load_done.connect(self._finish_load)
        self._hl_done.connect(self._finish_highlight)
        self._render_done.connect(self._finish_render)
        if not self.path:
            self.info = LoadedText(path="", newline="none")

    # ---- facts -----------------------------------------------------------------------
    def title(self) -> str:
        return (os.path.basename(self.path) or self.path) if self.path else self.untitled

    @property
    def dirty(self) -> bool:
        return self.qdoc.isModified()

    def is_blank(self) -> bool:
        return not self.path and not self.dirty and self.qdoc.isEmpty()

    def editable(self) -> bool:
        return self.state == READY and self.info is not None and self.info.editable and not self.info.binary

    def edit_block_reason(self) -> str:
        if self.state == LOADING:
            return "The file is still loading."
        if self.state in (ERROR, BINARY) or self.info is None:
            return "This file can't be edited here."
        if self.info.truncated:
            return "Only part of this big file is shown, so it can't be edited or saved (that would cut it short)."
        if not self.info.editable:
            return "This is not a text file; it is shown as text only to look at, so it can't be edited or saved."
        return ""

    def effective_language(self) -> str:
        return self.language or self.detected

    def can_render(self) -> bool:
        return (render.is_markdown_name(self.path) or self.effective_language() == "Markdown") and \
            self.state == READY and self.qdoc.characterCount() <= render.MAX_CHARS

    def text(self) -> str:
        """The whole text exactly as it will be saved (line breaks as \\n; non-breaking spaces kept)."""
        return self.qdoc.toRawText().replace("\u2029", "\n")

    def line_count(self) -> int:
        """Lines as Notepad counts them: a final line break does not start another line."""
        if self.qdoc.isEmpty():
            return 0
        n = self.qdoc.blockCount()
        return n - 1 if n > 1 and self.qdoc.lastBlock().length() == 1 else n

    def busy(self) -> bool:
        return (self.state == LOADING or self._hl_running or self._hl_timer.isActive()
                or self._render_running or self._render_timer.isActive())

    # ---- banners -----------------------------------------------------------------------
    def banner(self, text: str, buttons=(), warn: bool = False, key: str = "note"):
        self.banners[key] = (text, list(buttons), warn)
        self.changed.emit()

    def clear_banner(self, key: str | None = None):
        if key is None:
            self.banners.clear()
        else:
            self.banners.pop(key, None)
        self.changed.emit()

    # ---- loading ---------------------------------------------------------------------
    def load(self, force_text: bool = False):
        self.force_text = force_text
        self.state = LOADING
        self._gen += 1
        gen, path = self._gen, self.path
        self.clear_banner()

        def work():
            info, err = None, None
            try:
                info = reader.load_file(path, reader.MAX_LOAD_BYTES, force_text=force_text)
            except ViewerError as exc:
                err = str(exc)
            except Exception as exc:  # noqa: BLE001  never let a helper thread die silently
                err = f"Something unexpected went wrong while reading the file ({exc.__class__.__name__})."
            if not self.closed:
                self._load_done.emit(info, err, gen)

        threading.Thread(target=work, daemon=True).start()
        self.changed.emit()

    def _finish_load(self, info, err, gen):
        if gen != self._gen or self.closed:
            return
        if err:
            self.state, self.error_text, self.info = ERROR, err, None
            self.qdoc.setPlainText("")
            self.qdoc.setModified(False)
            self.banner(err, warn=True, key="error")
        else:
            self.info = info
            self.stamp = info.stamp
            self._changed_stamp = None
            self._missing_noted = False
            if info.binary:
                self.state = BINARY
                self.qdoc.setPlainText("")
                self.banner(f"This looks like {info.binary_kind}, not text.", [("Show it as text anyway",
                            lambda: self.load(force_text=True))], warn=True, key="binary")
            else:
                self.detected = H.detect_language(self.path, info.text[:4096])
                self.qdoc.setPlainText(info.text)       # also starts a fresh Undo history
                info.text = ""                         # the text now lives in the document; no second copy
                self.state = READY
                for note in info.notes:
                    self.banner(note, warn=True, key="note")
            self.qdoc.setModified(False)
            self._settle_view()
        self.loaded.emit()
        self.changed.emit()

    def _settle_view(self):
        """After a load: fall back to Plain for files too big to colour, and to Syntax when Rendered can't apply."""
        if self.state != READY:
            return
        chars = self.qdoc.characterCount()
        if self.view == RENDERED and not self.can_render():
            if chars > render.MAX_CHARS:
                self.banner(f"This file is too big to show as a page (over {render.MAX_CHARS // MB} MB), so it opened "
                            "in plain view.", warn=True, key="render")
            self.view = SYNTAX
        limit = self.win.settings.syntax_limit_mb * MB
        self.big_plain = chars > limit
        if self.big_plain and self.view in (SYNTAX, RENDERED) and not self.force_text:
            buttons = [("Colour it anyway", lambda: self.win.set_view(SYNTAX, self, force=True))]
            if self.can_render():
                buttons.append(("Render it anyway", lambda: self.win.set_view(RENDERED, self, force=True)))
            self.banner(f"Big file ({chars / MB:.0f} MB): opened in plain view so it stays quick. "
                        "Click Syntax to colour it anyway (this can take a while).", buttons, key="big")
            self.view = PLAIN
        self.apply_view()

    def reload(self):
        if self.path:
            self.load(force_text=self.force_text)

    # ---- views -----------------------------------------------------------------------
    def apply_view(self):
        """Attach or detach the colours for the current view."""
        if self.view == SYNTAX and self.state == READY:
            if self.highlighter.document() is not self.qdoc:
                self.highlighter.restyle()
                self.highlighter.setDocument(self.qdoc)
            self.start_highlight()
        else:
            if self.highlighter.document() is not None:
                self.highlighter.setDocument(None)
        if self.view == RENDERED and self.rendered_stale:
            self.start_render()

    def set_language(self, name: str):
        self.language = "" if name in ("", H.AUTO) else name
        self.highlighter.lines = []
        self.rendered_stale = True
        if self.view == SYNTAX:
            self.highlighter.rehighlight()
            self.start_highlight()
        self.changed.emit()

    # ---- editing ---------------------------------------------------------------------
    def _on_edit(self):
        if self.state != READY:
            return
        self.edit_rev += 1
        self.rendered_stale = True
        if self.view == SYNTAX:
            self._hl_timer.start()
        elif self.view == RENDERED:
            self._render_timer.start()

    # ---- syntax colours (helper thread) ------------------------------------------------
    def start_highlight(self):
        self._hl_timer.stop()
        if self.view != SYNTAX or self.state != READY:
            return
        if self._hl_running:
            self._hl_again = True
            return
        self._hl_running = True
        text, rev = self.text(), self.edit_rev
        lexer = H.lexer_for_language(self.effective_language())

        def work():
            lines = None
            try:
                lines = lines_from_ranges(text, H.iter_tag_ranges(text, lexer)) if lexer is not None else []
            except Exception:  # noqa: BLE001  a lexer bug must never take the editor down: just no colours
                lines = []
            if not self.closed:
                self._hl_done.emit(lines, rev)

        threading.Thread(target=work, daemon=True).start()

    def _finish_highlight(self, lines, rev):
        self._hl_running = False
        if self.closed:
            return
        if rev == self.edit_rev and self.view == SYNTAX:
            self.highlighter.set_lines(lines)
        elif self.view == SYNTAX and not self._hl_timer.isActive():
            self._hl_timer.start()
        if self._hl_again:
            self._hl_again = False
            self._hl_timer.start()

    def restyle(self):
        """Theme changed: new colours for syntax and the page."""
        self.highlighter.restyle()
        if self.highlighter.document() is not None:
            self.highlighter.rehighlight()
        if self.segs is not None:
            self.build_rendered()

    # ---- Rendered view (helper thread reads the Markdown) ----------------------------------
    def start_render(self):
        self._render_timer.stop()
        if self.state != READY:
            return
        if self._render_running:
            self._render_again = True
            return
        self._render_running = True
        text, rev = self.text(), self.edit_rev

        def work():
            try:
                segs = render.render_text(text)
            except Exception as exc:  # noqa: BLE001  odd Markdown must not crash the app
                segs = [render.Seg(f"This file could not be shown as a page ({exc.__class__.__name__}). "
                                   "Plain and Syntax still work.\n", ("p", 0, 0))]
            if not self.closed:
                self._render_done.emit(segs, rev)

        threading.Thread(target=work, daemon=True).start()

    def _finish_render(self, segs, rev):
        self._render_running = False
        if self.closed:
            return
        self.segs = segs
        self.rendered_stale = rev != self.edit_rev
        self.build_rendered()
        if self._render_again or (self.rendered_stale and self.view == RENDERED):
            self._render_again = False
            self._render_timer.start()

    def build_rendered(self):
        from .rendered import Styles, build_document
        if self.rendered_doc is None:
            self.rendered_doc = QTextDocument(self)
        build_document(self.segs or [], Styles(self.win.settings.text_font, self.win.settings.text_zoom),
                       self.rendered_doc)
        self.rendered_ready.emit()

    # ---- saving ----------------------------------------------------------------------
    def save_to(self, path: str, encoding: tuple | None = None):
        """Write the text to `path`, keeping the file's encoding (BOM only if it had one) and line endings.
        Raises writer.SaveError / CannotEncode with a sentence for the user."""
        info = self.info
        label, codec = encoding or (info.encoding, info.codec)
        nl = writer.newline_for(info.newline, info.newline_save)
        text = self.text()
        data = writer.encode_text(text, label, codec, nl)
        stamp = writer.save_bytes(path, data)
        new_path = os.path.abspath(path)
        renamed = path_key(new_path) != self.key
        self.path, self.key = new_path, path_key(new_path)
        info.path = new_path
        info.encoding, info.codec = label, codec
        info.mtime_ns, info.size = stamp
        info.lossy = False
        if "\n" in text:
            info.newline = writer.newline_label(nl) if info.newline in ("none", "") else info.newline
            info.newline_save = nl
        info.lines = reader.count_lines(text)
        self.stamp = stamp
        self._changed_stamp = None
        self._missing_noted = False
        self.clear_banner("disk")
        self.qdoc.setModified(False)
        if renamed:                                         # Save as: a new name can mean a new language
            self.detected = H.detect_language(self.path, text[:4096])
            if self.view == RENDERED and not self.can_render():
                self.view = SYNTAX
            self.highlighter.lines = []
            self.apply_view()
        self.changed.emit()

    # ---- watching the file on disk -----------------------------------------------------
    def check_disk(self):
        """Called every couple of seconds. Shows a notice (never a pop-up) when the file changed or went away."""
        if self.closed or not self.path or self.state not in (READY, BINARY) or self.stamp is None:
            return
        try:
            st = os.stat(self.path)
        except OSError:
            if not self._missing_noted:
                self._missing_noted = True
                self.banner("This file was moved or deleted. What you see here is the last copy that was read.",
                            warn=True, key="disk")
            return
        self._missing_noted = False
        now = (st.st_mtime_ns, st.st_size)
        if now != self.stamp and now != self._changed_stamp:
            self._changed_stamp = now
            self.banner("This file changed on disk.", [("Reload", lambda: self.win.reload_doc(self))], warn=True,
                        key="disk")

    def close(self):
        self.closed = True
        self._hl_timer.stop()
        self._render_timer.stop()
        self.highlighter.setDocument(None)

    def status(self) -> dict:
        i = self.info
        ready = self.state == READY
        return {
            "path": self.path or f"{self.untitled}  ·  not saved yet",
            "size": i.size if i else 0,
            "lines": self.line_count() if ready else 0,
            "dirty": self.dirty,
            "encoding": i.encoding if i and not i.binary else "",
            "newline": i.newline if i and not i.binary else "",
            "language": self.effective_language() if ready else "",
            "state": self.state,
            "view": self.view,
        }
