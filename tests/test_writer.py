"""Saving: bytes go back exactly as they came (encoding, BOM, line endings), safely, with plain-language errors.
No display needed."""
from __future__ import annotations

import os
import shutil
import stat
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import fixtures  # noqa: E402
from text_viewer import reader, writer  # noqa: E402


def saved_bytes(info: reader.LoadedText, text: str) -> bytes:
    """What Save writes for `text` (line breaks as \\n) in a file that was read as `info`."""
    return writer.encode_text(text, info.encoding, info.codec, writer.newline_for(info.newline, info.newline_save))


class RoundTripTests(unittest.TestCase):
    """Open, change nothing, save: the bytes on disk must not change at all."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="tv-writer-")
        cls.files = fixtures.build(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def raw(self, name):
        with open(self.files[name], "rb") as fh:
            return fh.read()

    def test_every_text_sample_saves_back_byte_for_byte(self):
        for name in ("plain.txt", "bom.txt", "utf16.txt", "utf16be.txt", "old.txt", "crlf.txt", "empty.txt",
                     "emoji.txt", "garden.py", "notes.md", "garden.json", "run.log"):
            info = reader.load_file(self.files[name])
            self.assertTrue(info.editable, name)
            self.assertEqual(saved_bytes(info, info.text), self.raw(name), name)

    def test_bom_is_kept_only_when_the_file_had_one(self):
        bom = reader.load_file(self.files["bom.txt"])
        self.assertTrue(saved_bytes(bom, "hi\n").startswith(b"\xef\xbb\xbf"))
        plain = reader.load_file(self.files["plain.txt"])
        self.assertEqual(saved_bytes(plain, "hi\n"), b"hi\n")
        u16 = reader.load_file(self.files["utf16.txt"])
        self.assertEqual(saved_bytes(u16, "é\n")[:2], b"\xff\xfe")
        u16be = reader.load_file(self.files["utf16be.txt"])
        self.assertEqual(saved_bytes(u16be, "é"), b"\xfe\xff\x00\xe9")

    def test_line_endings_are_kept(self):
        crlf = reader.load_file(self.files["crlf.txt"])
        self.assertEqual(saved_bytes(crlf, "a\nb\n"), b"a\r\nb\r\n")
        lf = reader.load_file(self.files["plain.txt"])
        self.assertEqual(saved_bytes(lf, "a\nb\n"), b"a\nb\n")

    def test_mixed_line_endings_are_saved_with_the_most_common_one(self):
        info = reader.load_file(self.files["mixed.txt"])        # one\r\n two\n three\r four\n: LF wins
        self.assertEqual(info.newline, "Mixed")
        self.assertEqual(saved_bytes(info, info.text), b"one\ntwo\nthree\nfour\n")

    def test_a_new_file_gets_utf8_without_bom_and_the_platform_line_ending(self):
        info = reader.LoadedText(path="", newline="none")
        with mock.patch.object(writer.sys, "platform", "win32"):
            self.assertEqual(saved_bytes(info, "a\nb"), b"a\r\nb")
        with mock.patch.object(writer.sys, "platform", "linux"):
            self.assertEqual(saved_bytes(info, "a\nb"), b"a\nb")
        self.assertEqual(saved_bytes(info, "é"), "é".encode("utf-8"))

    def test_windows_1252_keeps_its_encoding(self):
        info = reader.load_file(self.files["old.txt"])
        self.assertEqual(info.encoding, "Windows-1252")
        self.assertEqual(saved_bytes(info, "€5\n"), b"\x805\r\n")

    def test_characters_the_encoding_cannot_hold_are_reported_plainly(self):
        info = reader.load_file(self.files["old.txt"])
        with self.assertRaises(writer.CannotEncode) as cm:
            saved_bytes(info, "plant \U0001F331\n")
        self.assertEqual(cm.exception.char, "\U0001F331")
        self.assertIn("Windows-1252", str(cm.exception))
        self.assertNotIn("Traceback", str(cm.exception))

    def test_dominant_newline(self):
        self.assertEqual(writer.dominant_newline("a\r\nb\r\nc\n"), "\r\n")
        self.assertEqual(writer.dominant_newline("a\rb\rc\n"), "\r")
        self.assertEqual(writer.dominant_newline("abc"), "")

    def test_unreadable_bytes_are_flagged_so_save_can_warn(self):
        path = os.path.join(self.tmp, "broken-utf8.txt")
        with open(path, "wb") as fh:
            fh.write(b"good \xe2\x82 bad\n" + "é".encode() * 10)
        info = reader.load_file(path)
        self.assertFalse(info.lossy)                # this one falls back to Windows-1252 / Latin-1: nothing lost
        with open(path, "wb") as fh:
            fh.write("Hello é\n".encode("utf-16"))
        self.assertFalse(reader.load_file(path).lossy)
        with open(path, "wb") as fh:
            fh.write(b"\xef\xbb\xbfgood \xff bad\n")               # says UTF-8 (BOM) but holds a byte that isn't
        info = reader.load_file(path)
        self.assertTrue(info.lossy)
        self.assertIn("\ufffd", info.text)

    def test_a_cut_off_big_file_and_binary_shown_as_text_are_not_editable(self):
        info = reader.load_file(self.files["garden.py"], max_bytes=50)
        self.assertTrue(info.truncated)
        self.assertFalse(info.editable)
        forced = reader.load_file(self.files["noise.bin"], force_text=True)
        self.assertFalse(forced.editable)


class WriteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="tv-write-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_writes_exact_bytes_and_leaves_no_temporary_file(self):
        path = os.path.join(self.tmp, "a.txt")
        stamp = writer.save_bytes(path, b"one\r\ntwo")
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"one\r\ntwo")
        self.assertEqual(stamp, (os.stat(path).st_mtime_ns, 8))
        self.assertEqual(os.listdir(self.tmp), ["a.txt"])

    def test_replaces_an_existing_file_and_keeps_its_permissions(self):
        path = os.path.join(self.tmp, "a.sh")
        with open(path, "wb") as fh:
            fh.write(b"old")
        os.chmod(path, 0o750)
        writer.save_bytes(path, b"new")
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"new")
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o750)

    def test_a_read_only_file_is_refused_not_replaced(self):
        path = os.path.join(self.tmp, "locked.txt")
        with open(path, "wb") as fh:
            fh.write(b"keep me")
        os.chmod(path, stat.S_IREAD)
        try:
            with self.assertRaises(writer.SaveError) as cm:
                writer.save_bytes(path, b"changed")
            self.assertIn("read-only", str(cm.exception))
            self.assertIn("Save As", str(cm.exception))
            with open(path, "rb") as fh:
                self.assertEqual(fh.read(), b"keep me")
            self.assertEqual(os.listdir(self.tmp), ["locked.txt"])
        finally:
            os.chmod(path, stat.S_IREAD | stat.S_IWRITE)

    def test_a_failed_write_leaves_the_old_file_and_no_temporary_file(self):
        path = os.path.join(self.tmp, "a.txt")
        with open(path, "wb") as fh:
            fh.write(b"old")
        with mock.patch.object(writer.os, "replace", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(writer.SaveError) as cm:
                writer.save_bytes(path, b"new")
        self.assertIn("disk is full", str(cm.exception))
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"old")
        self.assertEqual(os.listdir(self.tmp), ["a.txt"])

    def test_missing_folder_and_folder_names_get_plain_messages(self):
        with self.assertRaises(writer.SaveError) as cm:
            writer.save_bytes(os.path.join(self.tmp, "gone", "a.txt"), b"x")
        self.assertIn("folder is not there", str(cm.exception))
        with self.assertRaises(writer.SaveError) as cm:
            writer.save_bytes(self.tmp, b"x")
        self.assertIn("is a folder", str(cm.exception))

    def test_saving_through_a_link_writes_the_real_file(self):
        if not hasattr(os, "symlink"):
            self.skipTest("no symlinks")
        real = os.path.join(self.tmp, "real.txt")
        link = os.path.join(self.tmp, "link.txt")
        with open(real, "wb") as fh:
            fh.write(b"old")
        try:
            os.symlink(real, link)
        except OSError:
            self.skipTest("symlinks not allowed here")
        writer.save_bytes(link, b"new")
        self.assertTrue(os.path.islink(link))
        with open(real, "rb") as fh:
            self.assertEqual(fh.read(), b"new")


if __name__ == "__main__":
    unittest.main()
