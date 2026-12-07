"""Save text back to a file. The only place in the app that writes a file you opened or created.

Plain Python (no Tk), so it is easy to test:
  * turn the editor's text (line breaks as "\\n") back into the file's own bytes: same encoding, same line-ending
    style, and a byte-order mark only when the file had one
  * write through a temporary file in the same folder, then swap it into place, so a crash or a full disk
    half-way through never leaves a half-written file
  * turn every low-level error into a short, plain-language message (SaveError)
"""
from __future__ import annotations

import codecs
import os
import shutil
import sys
import tempfile

from .reader import UTF8, dominant_newline  # noqa: F401  (re-exported for callers)

NEWLINES = {"LF": "\n", "CRLF": "\r\n", "CR": "\r"}


class SaveError(Exception):
    """A problem the user can understand. str(error) is the sentence to show."""


class CannotEncode(SaveError):
    """The text holds characters the file's encoding has no room for (e.g. an emoji in a Windows-1252 file)."""

    def __init__(self, message: str, char: str):
        super().__init__(message)
        self.char = char


def default_newline() -> str:
    """Line ending for a brand-new file, or one that had no line break yet: Windows style on Windows."""
    return "\r\n" if sys.platform.startswith("win") else "\n"


def newline_for(style: str, dominant: str = "") -> str:
    """The line ending to save with. Mixed files get their most common one; files without one get the default."""
    if style in NEWLINES:
        return NEWLINES[style]
    return dominant or default_newline()


def newline_label(nl: str) -> str:
    return {v: k for k, v in NEWLINES.items()}.get(nl, "LF")


def _bom_for(label: str, codec: str) -> bytes:
    if "with BOM" not in label or codec == "utf-8-sig":       # utf-8-sig writes its own BOM
        return b""
    return {"utf-16-le": codecs.BOM_UTF16_LE, "utf-16-be": codecs.BOM_UTF16_BE,
            "utf-32-le": codecs.BOM_UTF32_LE, "utf-32-be": codecs.BOM_UTF32_BE}.get(codec, b"")


def encode_text(text: str, label: str = UTF8[0], codec: str = UTF8[1], newline: str = "\n") -> bytes:
    """The bytes to write for `text` (line breaks as "\\n"). Raises CannotEncode when a character does not fit."""
    if newline != "\n":
        text = text.replace("\n", newline)
    codec = codec or UTF8[1]
    try:
        body = text.encode(codec, errors="strict")
    except UnicodeEncodeError as exc:
        ch = exc.object[exc.start:exc.end][:1]
        raise CannotEncode(f"This file is saved as {label}, which has no room for some characters you typed "
                           f"(for example “{ch}”).", ch) from None
    except LookupError:
        raise SaveError(f"I don't know how to write the “{label}” encoding.") from None
    return _bom_for(label, codec) + body


def friendly_write_error(path: str, exc: OSError) -> SaveError:
    name = os.path.basename(path) or path
    winerr = getattr(exc, "winerror", None)
    if isinstance(exc, PermissionError):
        if winerr in (32, 33):
            return SaveError(f"Another program is using “{name}” and Windows won't let me save over it right now. "
                             "Close it there and try again, or use Save As.")
        return SaveError(f"Windows says you don't have permission to save “{name}” in that folder. "
                         "Use Save As to keep a copy somewhere else, such as Documents.")
    if isinstance(exc, (FileNotFoundError, NotADirectoryError)):
        return SaveError(f"I can't save “{name}”: its folder is not there any more. Use Save As to pick another place.")
    if isinstance(exc, IsADirectoryError):
        return SaveError(f"“{name}” is a folder. Pick a file name instead.")
    if getattr(exc, "errno", None) == 28 or winerr == 112:
        return SaveError(f"The disk is full, so “{name}” was not saved. Your file on disk was left as it was.")
    detail = exc.strerror or str(exc)
    return SaveError(f"I couldn't save “{name}”: {detail}. Your file on disk was left as it was.")


def save_bytes(path: str, data: bytes) -> tuple[int, int]:
    """Write `data` to `path` safely. -> (mtime_ns, size) of the saved file.

    A file marked read-only is refused (not silently replaced); use Save As for a copy.
    """
    target = os.path.realpath(os.path.abspath(path))       # save through a shortcut-style link, not over it
    name = os.path.basename(target)
    if os.path.isdir(target):
        raise SaveError(f"“{name}” is a folder. Pick a file name instead.")
    exists = os.path.exists(target)
    if exists and not os.access(target, os.W_OK):
        raise SaveError(f"“{name}” is marked read-only, so it was not changed. Use Save As to keep your edits "
                        "under another name.")
    folder = os.path.dirname(target) or "."
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix="." + name + ".", suffix=".saving", dir=folder)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            if exists:
                shutil.copymode(target, tmp)
            else:                                          # a new file gets the usual permissions, not private ones
                mask = os.umask(0)
                os.umask(mask)
                os.chmod(tmp, 0o666 & ~mask)
        except OSError:
            pass
        os.replace(tmp, target)
        tmp = None
        st = os.stat(target)
        return st.st_mtime_ns, st.st_size
    except OSError as exc:
        raise friendly_write_error(target, exc) from None
    finally:
        if tmp is not None:
            try:
                os.remove(tmp)
            except OSError:
                pass
