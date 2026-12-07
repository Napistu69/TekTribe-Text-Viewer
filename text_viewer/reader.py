"""Read a file. This module only ever opens files for reading ("rb"); saving lives in writer.py.

Everything here is plain Python (no Tk), so it is easy to test:
  * guess the text encoding (UTF-8 with or without BOM, UTF-16, UTF-32, then Windows-1252 / Latin-1)
  * spot binary files (images, programs, archives...) so we can warn instead of showing garbage
  * count the line ending style
  * turn every low-level error into a short, plain-language message (ViewerError)
"""
from __future__ import annotations

import codecs
import os
import re
from dataclasses import dataclass, field

MB = 1024 * 1024
MAX_LOAD_BYTES = 128 * MB          # bigger files are shown up to this point, with a clear notice
SNIFF_BYTES = 8192

# (label shown in the status bar, python codec)
UTF8 = ("UTF-8", "utf-8")
UTF8_BOM = ("UTF-8 with BOM", "utf-8-sig")
UTF16LE = ("UTF-16 LE", "utf-16-le")
UTF16BE = ("UTF-16 BE", "utf-16-be")
UTF32LE = ("UTF-32 LE", "utf-32-le")
UTF32BE = ("UTF-32 BE", "utf-32-be")
CP1252 = ("Windows-1252", "cp1252")
LATIN1 = ("Latin-1", "latin-1")

MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "a PNG image"), (b"\xff\xd8\xff", "a JPEG image"), (b"GIF8", "a GIF image"),
    (b"%PDF-", "a PDF document"), (b"PK\x03\x04", "a ZIP-style archive (zip, docx, xlsx, jar...)"),
    (b"MZ", "a Windows program or library"), (b"\x7fELF", "a program"), (b"\x1f\x8b", "a compressed (gzip) file"),
    (b"7z\xbc\xaf\x27\x1c", "a 7-Zip archive"), (b"Rar!", "a RAR archive"), (b"SQLite format 3\x00", "a SQLite database"),
    (b"RIFF", "a media file (wav, avi, webp...)"), (b"ID3", "an audio file"), (b"OggS", "an audio file"),
    (b"fLaC", "an audio file"), (b"BM", "a bitmap image"),
)


class ViewerError(Exception):
    """A problem the user can understand. str(error) is the sentence to show."""


@dataclass
class LoadedText:
    path: str
    text: str = ""                    # line endings normalised to "\n"
    encoding: str = "UTF-8"
    codec: str = "utf-8"
    newline: str = "LF"               # LF, CRLF, CR, Mixed, or "none" when the file has a single line
    newline_save: str = ""            # the most common ending ("\r\n", "\n", "\r"): what Save writes for Mixed
    size: int = 0                     # bytes on disk
    mtime_ns: int = 0
    lines: int = 0
    truncated: bool = False           # only the first MAX_LOAD_BYTES were read
    binary: bool = False
    binary_kind: str = ""
    notes: list = field(default_factory=list)
    lossy: bool = False               # some bytes could not be read as text (shown as \ufffd); saving would replace them
    editable: bool = True             # False when what is shown is not the whole file as it really is

    @property
    def stamp(self) -> tuple:
        return (self.mtime_ns, self.size)


def _starts(data: bytes, *prefixes: bytes) -> bool:
    return any(data.startswith(p) for p in prefixes)


def detect_bom(data: bytes):
    """-> (encoding, bytes to skip) when the data starts with a byte-order mark, else None."""
    if data.startswith(b"\xff\xfe\x00\x00"):
        return ("UTF-32 LE with BOM", "utf-32-le"), 4
    if data.startswith(b"\x00\x00\xfe\xff"):
        return ("UTF-32 BE with BOM", "utf-32-be"), 4
    if data.startswith(b"\xef\xbb\xbf"):
        return UTF8_BOM, 3
    if data.startswith(b"\xff\xfe"):
        return ("UTF-16 LE with BOM", "utf-16-le"), 2
    if data.startswith(b"\xfe\xff"):
        return ("UTF-16 BE with BOM", "utf-16-be"), 2
    return None


def looks_utf16_without_bom(sample: bytes):
    """Windows tools sometimes write UTF-16 with no BOM: plain text then has a zero byte every other byte."""
    if len(sample) < 4:
        return None
    sample = sample[: len(sample) // 2 * 2]
    even = sample[0::2].count(0)
    odd = sample[1::2].count(0)
    half = len(sample) // 2
    if odd >= half * 0.3 and even <= half * 0.02:
        return UTF16LE
    if even >= half * 0.3 and odd <= half * 0.02:
        return UTF16BE
    return None


def binary_kind(sample: bytes) -> str:
    """'' for text; otherwise a plain description of what the file seems to be."""
    has_nul = b"\x00" in sample
    for magic, what in MAGIC:
        if sample.startswith(magic):
            if len(magic) <= 4 and not has_nul:      # short signatures such as "MZ" or "ID3" can start a text file
                continue
            return what
    if not sample:
        return ""
    if has_nul:
        return "a binary file"
    ctrl = sum(1 for b in sample if b < 9 or (13 < b < 32 and b != 27))
    if ctrl / len(sample) > 0.30:
        return "a binary file"
    return ""


def detect_encoding(data: bytes, partial: bool = False):
    """-> (encoding tuple, bytes to skip, text kind) for the whole of `data`.

    `partial` means data was cut off at a size limit, so an unfinished character at the very end is normal.
    """
    bom = detect_bom(data)
    if bom:
        return bom[0], bom[1]
    sample = data[:SNIFF_BYTES]
    guess = looks_utf16_without_bom(sample)
    if guess:
        return guess, 0
    try:
        dec = codecs.getincrementaldecoder("utf-8")(errors="strict")
        dec.decode(data, final=not partial)
        return UTF8, 0
    except UnicodeDecodeError:
        pass
    try:
        data.decode("cp1252")
        return CP1252, 0
    except UnicodeDecodeError:
        return LATIN1, 0


def decode(data: bytes, enc, skip: int, partial: bool = False) -> str:
    dec = codecs.getincrementaldecoder(enc[1])(errors="replace")
    return dec.decode(data[skip:], final=not partial)


_CRLF = re.compile(r"\r\n")


def line_ending_style(text: str):
    """-> (style label, text with every ending turned into \\n)."""
    crlf = text.count("\r\n")
    lone_cr = text.count("\r") - crlf
    lone_lf = text.count("\n") - crlf
    kinds = [k for k, n in (("CRLF", crlf), ("LF", lone_lf), ("CR", lone_cr)) if n > 0]
    if not kinds:
        style = "none"
    elif len(kinds) == 1:
        style = kinds[0]
    else:
        style = "Mixed"
    if crlf or lone_cr:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    return style, text


def dominant_newline(text: str) -> str:
    """The most common line ending in raw text, as the characters themselves ('' when there is none)."""
    crlf = text.count("\r\n")
    cr = text.count("\r") - crlf
    lf = text.count("\n") - crlf
    best = max((crlf, "\r\n"), (lf, "\n"), (cr, "\r"))
    return best[1] if best[0] else ""


def count_lines(text: str) -> int:
    if not text:
        return 0
    return text.count("\n") + (0 if text.endswith("\n") else 1)


def friendly_os_error(path: str, exc: OSError) -> ViewerError:
    name = os.path.basename(path) or path
    winerr = getattr(exc, "winerror", None)
    if isinstance(exc, FileNotFoundError):
        return ViewerError(f"I can't find \"{name}\". It may have been moved, renamed or deleted.")
    if isinstance(exc, IsADirectoryError):
        return ViewerError(f"\"{name}\" is a folder, not a file. Open a file inside it instead.")
    if isinstance(exc, PermissionError):
        if winerr in (32, 33):
            return ViewerError(f"Another program is using \"{name}\" and Windows won't let me read it right now. "
                               "Close it there, or try again in a moment.")
        if os.path.isdir(path):
            return ViewerError(f"\"{name}\" is a folder, not a file. Open a file inside it instead.")
        return ViewerError(f"Windows says you don't have permission to read \"{name}\".")
    if isinstance(exc, NotADirectoryError):
        return ViewerError(f"I can't find \"{name}\": part of its path is not a folder.")
    if isinstance(exc, OSError) and winerr in (53, 55, 67):
        return ViewerError(f"I can't reach \"{name}\". If it is on a network drive, check the connection.")
    detail = exc.strerror or str(exc)
    return ViewerError(f"I couldn't read \"{name}\": {detail}")


def read_bytes(path: str, limit: int = MAX_LOAD_BYTES):
    """Read up to `limit` bytes (read-only). -> (data, size on disk, mtime_ns)."""
    try:
        with open(path, "rb") as fh:          # "rb" only: nothing in this app opens a viewed file for writing
            st = os.fstat(fh.fileno())
            if os.path.isdir(path):
                raise IsADirectoryError(21, "Is a directory", path)
            data = fh.read(limit)
            return data, st.st_size, st.st_mtime_ns
    except OSError as exc:
        raise friendly_os_error(path, exc) from None


def load_file(path: str, max_bytes: int = MAX_LOAD_BYTES, force_text: bool = False) -> LoadedText:
    """Read `path` for viewing. Raises ViewerError with a friendly message when it can't be read.

    Binary files come back with binary=True and no text, unless force_text is set (then they are shown
    as Windows-1252 text with control characters replaced by a dot).
    """
    data, size, mtime_ns = read_bytes(path, max_bytes)
    out = LoadedText(path=path, size=size, mtime_ns=mtime_ns)
    partial = size > len(data)
    out.truncated = partial
    out.editable = not partial
    if partial:
        out.notes.append(f"Only the first {len(data) // MB} MB of this {size // MB} MB file is shown.")
    if not data:
        out.encoding, out.codec = UTF8
        out.newline = "none"
        return out

    is_unicode_text = bool(detect_bom(data) or looks_utf16_without_bom(data[:SNIFF_BYTES]))
    kind = "" if is_unicode_text else binary_kind(data[:SNIFF_BYTES])
    if kind and not force_text:
        out.binary, out.binary_kind = True, kind
        out.encoding, out.codec = "binary", ""
        out.newline = "none"
        return out

    if kind:                                   # forced: show it as Windows-1252, controls as "·"
        enc, skip = CP1252, 0
        text = data.decode("cp1252", errors="replace")
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "\u00b7", text)
        out.notes.append(f"This is {kind}; shown as text anyway, so most of it will look like noise.")
        out.editable = False
    else:
        enc, skip = detect_encoding(data, partial)
        text = decode(data, enc, skip, partial)
    out.encoding, out.codec = enc
    if "\ufffd" in text and not kind:
        try:
            data[skip:].decode(enc[1], errors="strict")
        except UnicodeDecodeError:
            out.lossy = True
    out.newline_save = dominant_newline(text)
    out.newline, text = line_ending_style(text)
    out.text = text
    out.lines = count_lines(text)
    if "\ufffd" in text and enc in (UTF8, UTF8_BOM):
        out.notes.append("Some bytes were not valid text and are shown as \ufffd.")
    return out
