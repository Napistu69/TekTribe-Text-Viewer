"""Reading, encodings, binary detection, language detection, colours, settings, updates and the honesty checks.
No display needed."""
from __future__ import annotations

import json
import os
import re
import stat
import sys
import tempfile
import time
import unittest
import urllib.error
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import fixtures  # noqa: E402
from text_viewer import APP_VERSION, URL_GITHUB, URL_OVERSEER, config, highlight, reader, scaling, theme, updates  # noqa: E402
from text_viewer.settings import FONT_SIZE_MAX, FONT_SIZE_MIN, RECENT_MAX, Settings  # noqa: E402


class FilesCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="tv-core-")
        cls.files = fixtures.build(cls.tmp)

    def load(self, name, **kw):
        return reader.load_file(self.files[name], **kw)


class ReadOnlyTests(FilesCase):
    def snapshot(self, path):
        st = os.stat(path)
        with open(path, "rb") as fh:
            return fh.read(), st.st_mtime_ns, st.st_size, stat.S_IMODE(st.st_mode)

    def test_loading_never_changes_a_file(self):
        for name, path in self.files.items():
            before = self.snapshot(path)
            reader.load_file(path)
            reader.load_file(path, force_text=True)
            self.assertEqual(self.snapshot(path), before, name)

    def test_works_on_a_file_marked_read_only(self):
        path = os.path.join(self.tmp, "locked-readonly.txt")
        with open(path, "w") as fh:
            fh.write("hello\n")
        os.chmod(path, stat.S_IREAD)
        try:
            self.assertEqual(reader.load_file(path).text, "hello\n")
        finally:
            os.chmod(path, stat.S_IREAD | stat.S_IWRITE)

    def test_only_read_modes_are_used_for_viewed_files(self):
        """No module opens anything for writing except config.py (its own settings file) and writer.py (Save).
        Since 0.2.0 the app can save, and every write to your files goes through that one small module."""
        write_mode = re.compile(r"""\bopen\s*\([^)]*,\s*(?:mode\s*=\s*)?["'][^"']*[wax+][^"']*["']""")
        for name in sorted(os.listdir(os.path.join(ROOT, "text_viewer"))):
            if not name.endswith(".py") or name in ("config.py", "writer.py"):
                continue
            with open(os.path.join(ROOT, "text_viewer", name), encoding="utf-8") as fh:
                code = fh.read()
            self.assertIsNone(write_mode.search(code), name)
            for banned in ("os.remove", "os.unlink", "os.rename", "shutil.", ".write_text", ".write_bytes", "os.replace",
                           "os.truncate", "os.chmod", "os.utime"):
                self.assertNotIn(banned, code, f"{name} uses {banned}")

    def test_reader_opens_with_rb_only(self):
        with open(os.path.join(ROOT, "text_viewer", "reader.py"), encoding="utf-8") as fh:
            code = fh.read()
        self.assertEqual(re.findall(r"\bopen\(([^)]*)\)", code), ["path, \"rb\""])


class EncodingTests(FilesCase):
    def test_utf8_plain(self):
        r = self.load("plain.txt")
        self.assertEqual((r.encoding, r.newline, r.lines), ("UTF-8", "LF", 2))

    def test_utf8_bom_is_removed_and_named(self):
        r = self.load("bom.txt")
        self.assertEqual(r.encoding, "UTF-8 with BOM")
        self.assertTrue(r.text.startswith("Café menu"))

    def test_utf16_with_bom(self):
        r = self.load("utf16.txt")
        self.assertEqual(r.encoding, "UTF-16 LE with BOM")
        self.assertEqual(r.text, "Café menu\nCrème brûlée\n")

    def test_utf16_big_endian(self):
        r = self.load("utf16be.txt")
        self.assertEqual(r.encoding, "UTF-16 BE with BOM")
        self.assertEqual(r.text, "Hello é\n")

    def test_utf16_without_bom(self):
        p = os.path.join(self.tmp, "nobom16.txt")
        with open(p, "wb") as fh:
            fh.write("plain words here\nand a second line\n".encode("utf-16-le"))
        r = reader.load_file(p)
        self.assertEqual(r.encoding, "UTF-16 LE")
        self.assertEqual(r.text, "plain words here\nand a second line\n")

    def test_windows_1252_fallback(self):
        r = self.load("old.txt")
        self.assertEqual(r.encoding, "Windows-1252")
        self.assertEqual(r.text, "Café “quoted” €5\nsecond line\n")

    def test_latin1_when_cp1252_has_holes(self):
        p = os.path.join(self.tmp, "holes.txt")
        with open(p, "wb") as fh:
            fh.write(b"a\x81b\x8dc\n")
        self.assertEqual(reader.load_file(p).encoding, "Latin-1")

    def test_emoji_survive(self):
        self.assertIn("\U0001F331", self.load("emoji.txt").text)

    def test_empty_file(self):
        r = self.load("empty.txt")
        self.assertEqual((r.text, r.lines, r.binary), ("", 0, False))

    def test_line_endings(self):
        self.assertEqual(self.load("crlf.txt").newline, "CRLF")
        self.assertEqual(self.load("crlf.txt").text, "one\ntwo\nthree\n")
        self.assertEqual(self.load("mixed.txt").newline, "Mixed")
        self.assertEqual(self.load("mixed.txt").text, "one\ntwo\nthree\nfour\n")
        self.assertEqual(self.load("plain.txt").newline, "LF")
        p = os.path.join(self.tmp, "cr.txt")
        with open(p, "wb") as fh:
            fh.write(b"a\rb\rc")
        r = reader.load_file(p)
        self.assertEqual((r.newline, r.lines), ("CR", 3))

    def test_line_count_ignores_final_newline(self):
        self.assertEqual(reader.count_lines("a\nb\n"), 2)
        self.assertEqual(reader.count_lines("a\nb"), 2)
        self.assertEqual(reader.count_lines(""), 0)

    def test_truncated_at_the_size_limit_with_a_notice(self):
        p = os.path.join(self.tmp, "long.txt")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("héllo wörld\n" * 5000)
        r = reader.load_file(p, max_bytes=10_001)
        self.assertTrue(r.truncated)
        self.assertTrue(r.notes)
        self.assertNotIn("\ufffd", r.text)             # a cut-off character at the end is not an error
        self.assertLess(len(r.text), 11_000)


class BinaryTests(FilesCase):
    def test_png_is_recognised(self):
        r = self.load("image.png")
        self.assertTrue(r.binary)
        self.assertEqual(r.binary_kind, "a PNG image")
        self.assertEqual(r.text, "")

    def test_random_bytes_are_binary(self):
        self.assertTrue(self.load("noise.bin").binary)

    def test_show_anyway_is_possible_and_marked(self):
        r = self.load("image.png", force_text=True)
        self.assertFalse(r.binary)
        self.assertTrue(r.text)
        self.assertNotIn("\x00", r.text)
        self.assertTrue(r.notes)

    def test_text_files_are_not_binary(self):
        for name in ("garden.py", "notes.md", "garden.json", "run.log", "utf16.txt", "old.txt", "bom.txt"):
            self.assertFalse(self.load(name).binary, name)

    def test_text_starting_with_MZ_is_text(self):
        p = os.path.join(self.tmp, "mz.txt")
        with open(p, "w") as fh:
            fh.write("MZ is a name\n")
        self.assertFalse(reader.load_file(p).binary)


class FriendlyErrorTests(FilesCase):
    def test_missing_file(self):
        with self.assertRaises(reader.ViewerError) as cm:
            reader.load_file(os.path.join(self.tmp, "nope.txt"))
        self.assertIn("can't find", str(cm.exception))
        self.assertIn("nope.txt", str(cm.exception))

    def test_folder(self):
        with self.assertRaises(reader.ViewerError) as cm:
            reader.load_file(self.tmp)
        self.assertIn("folder", str(cm.exception))

    def test_permission_denied(self):
        err = PermissionError(13, "Permission denied")
        with mock.patch("builtins.open", side_effect=err):
            with self.assertRaises(reader.ViewerError) as cm:
                reader.load_file(self.files["plain.txt"])
        self.assertIn("permission", str(cm.exception))

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "needs a Unix user that is not root")
    def test_real_permission_denied(self):
        p = os.path.join(self.tmp, "secret.txt")
        with open(p, "w") as fh:
            fh.write("x")
        os.chmod(p, 0)
        try:
            with self.assertRaises(reader.ViewerError) as cm:
                reader.load_file(p)
            self.assertIn("permission", str(cm.exception))
        finally:
            os.chmod(p, stat.S_IREAD | stat.S_IWRITE)

    def test_file_in_use_by_another_program(self):
        err = PermissionError(13, "The process cannot access the file because it is being used by another process")
        err.winerror = 32
        with mock.patch("builtins.open", side_effect=err):
            with self.assertRaises(reader.ViewerError) as cm:
                reader.load_file(self.files["plain.txt"])
        self.assertIn("Another program is using", str(cm.exception))

    def test_other_errors_never_show_a_traceback(self):
        with mock.patch("builtins.open", side_effect=OSError(5, "Input/output error")):
            with self.assertRaises(reader.ViewerError) as cm:
                reader.load_file(self.files["plain.txt"])
        self.assertIn("Input/output error", str(cm.exception))


class LanguageTests(FilesCase):
    def test_by_extension(self):
        for name, lang in [("garden.py", "Python"), ("notes.md", "Markdown"), ("garden.json", "JSON"),
                           ("plan.yaml", "YAML"), ("run.log", "Log"), ("x.rs", "Rust"), ("x.cs", "C#"), ("x.go", "Go"),
                           ("x.ps1", "PowerShell"), ("x.bat", "Batch file"), ("Dockerfile", "Dockerfile"),
                           ("x.html", "HTML"), ("x.css", "CSS"), ("x.sql", "SQL"), ("x.ini", "INI")]:
            self.assertEqual(highlight.detect_language(name), lang, name)

    def test_plain_text_stays_plain(self):
        self.assertEqual(highlight.detect_language("plain.txt", "Just some words.\n"), highlight.PLAIN)
        self.assertEqual(highlight.detect_language("beds.csv", "a,b\n1,2\n"), highlight.PLAIN)

    def test_by_content_when_the_name_says_nothing(self):
        self.assertEqual(highlight.detect_language("data", fixtures.JSON), "JSON")
        self.assertEqual(highlight.detect_language("run", "#!/usr/bin/env python3\nprint(1)\n"), "Python")
        self.assertEqual(highlight.detect_language("page", "<!DOCTYPE html><html></html>"), "HTML")
        self.assertEqual(highlight.detect_language("feed", '<?xml version="1.0"?><a/>'), "XML")
        self.assertEqual(highlight.detect_language("out", fixtures.LOG), "Log")
        self.assertEqual(highlight.detect_language("readme", "# One\ntext\n## Two\nmore\n"), "Markdown")
        self.assertEqual(highlight.detect_language("mystery", "nothing special here"), highlight.PLAIN)

    def test_txt_with_log_lines_is_still_a_log(self):
        self.assertEqual(highlight.detect_language("out.txt", fixtures.LOG), "Log")

    def test_picker_lists_auto_plain_then_common_languages_then_all(self):
        names = highlight.language_choices()
        self.assertEqual(names[:3], [highlight.AUTO, highlight.PLAIN, "Markdown"])
        self.assertIn("Python", names)
        self.assertGreater(len(names), 100)
        for name in names[2:60]:
            highlight.lexer_for_language(name)       # never raises

    def test_unknown_language_name_gives_no_lexer(self):
        self.assertIsNone(highlight.lexer_for_language("Klingon"))
        self.assertIsNone(highlight.lexer_for_language(highlight.PLAIN))


class ColouringTests(unittest.TestCase):
    def ranges(self, text, lang):
        return [(tag, text[s:e]) for tag, s, e in highlight.iter_tag_ranges(text, highlight.lexer_for_language(lang))]

    def test_python(self):
        got = self.ranges("def f(x):\n    return 'a' + str(1)  # hi\n", "Python")
        self.assertIn(("kw", "def"), got)
        self.assertIn(("func", "f"), got)
        self.assertIn(("str", "'a'"), got)
        self.assertIn(("num", "1"), got)
        self.assertIn(("com", "# hi"), got)

    def test_json_keys_and_values(self):
        got = self.ranges('{"a": [1, true, null]}', "JSON")
        self.assertIn(("tag", '"a"'), got)
        self.assertIn(("num", "1"), got)

    def test_markdown_heading(self):
        got = self.ranges("# Title\n\nsome **bold** words\n", "Markdown")
        self.assertTrue(any(tag == "head" for tag, _ in got))

    def test_the_last_line_is_coloured_even_without_a_final_line_break(self):
        # Lexers expect each line to end in "\n". The last line of a file (where you usually type) often has none.
        text = "# Title\n\n## Typed last"
        got = self.ranges(text, "Markdown")
        self.assertIn(("head", "## Typed last"), got)
        for tag, s, e in highlight.iter_tag_ranges(text, highlight.lexer_for_language("Markdown")):
            self.assertLessEqual(e, len(text))
        self.assertIn(("com", "# note"), self.ranges("x = 1  # note", "Python"))

    def test_log_lines(self):
        got = self.ranges("2026-03-01 08:00:01 ERROR [db] failed from 10.0.0.7\n", "Log")
        self.assertIn(("date", "2026-03-01 08:00:01"), got)
        self.assertIn(("err", "ERROR"), got)
        self.assertIn(("num", "10.0.0.7"), got)

    def test_plain_text_has_no_ranges(self):
        self.assertEqual(self.ranges("hello", highlight.PLAIN), [])

    def test_ranges_cover_exactly_the_text_they_name(self):
        text = fixtures.PY
        for tag, s, e in highlight.iter_tag_ranges(text, highlight.lexer_for_language("Python")):
            self.assertLess(s, e)
            self.assertLessEqual(e, len(text))
            self.assertTrue(tag in highlight.TAG_NAMES)

    def test_line_index_maps_offsets_including_emoji(self):
        li = highlight.LineIndex("ab\n\U0001F600cd\nxyz")
        self.assertEqual(li.at(0), "1.0")
        self.assertEqual(li.at(2), "1.2")
        self.assertEqual(li.at(3), "2.0")
        self.assertEqual(li.at(5), "2.3")        # Tk counts the emoji as two columns
        self.assertEqual(li.at(8), "3.1")

    def test_every_theme_gives_readable_syntax_colours(self):
        for key in theme.PRESETS:
            pal = theme.build_palette(key)
            for tag, colour in highlight.syntax_colours(pal).items():
                self.assertGreaterEqual(theme.contrast(colour, pal["VOID_PANEL"]), 4.5, f"{key}:{tag}")

    def test_syntax_colours_avoid_the_forbidden_band(self):
        for key in theme.PRESETS:
            pal = theme.build_palette(key)
            for tag, colour in highlight.syntax_colours(pal).items():
                self.assertIsNone(theme.doctrine_warning(colour), f"{key}:{tag} {colour}")

    def test_colours_follow_dark_and_light(self):
        dark = highlight.syntax_colours(theme.build_palette("emerald"))
        light = highlight.syntax_colours(theme.build_palette("light"))
        self.assertNotEqual(dark["kw"], light["kw"])
        self.assertTrue(theme.is_dark(theme.build_palette("emerald")["VOID_PANEL"]))
        self.assertFalse(theme.is_dark(theme.build_palette("light")["VOID_PANEL"]))

    def test_a_broken_lexer_input_never_raises(self):
        text = "\x00\x01\ud800 weird" + "{" * 5000
        for lang in ("Python", "JSON", "Log", "Markdown"):
            list(highlight.iter_tag_ranges(text, highlight.lexer_for_language(lang)))


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="tv-settings-")
        self.cfg = os.path.join(self.dir, "config.json")
        self.env = mock.patch.dict(os.environ, {"TEKTRIBE_TEXT_VIEWER_CONFIG": self.cfg})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_defaults(self):
        s = Settings()
        self.assertFalse(s.check_updates_on_startup)          # offline unless asked
        self.assertEqual(s.default_view, "syntax")
        self.assertTrue(s.restore_session and s.line_numbers and s.watch_files)
        self.assertFalse(s.word_wrap)

    def test_roundtrip(self):
        s = Settings()
        s.theme, s.font_size, s.text_zoom, s.default_view, s.word_wrap = "light", 14, 3, "plain", True
        s.session_tabs, s.session_active, s.syntax_limit_mb = ["/a.txt", "/b.txt"], "/b.txt", 10
        s.remember_file("/a.txt")
        s.save()
        got = Settings.load()
        self.assertEqual((got.theme, got.font_size, got.text_zoom, got.default_view, got.word_wrap),
                         ("light", 14, 3, "plain", True))
        self.assertEqual((got.session_tabs, got.session_active, got.syntax_limit_mb, got.recent_files),
                         (["/a.txt", "/b.txt"], "/b.txt", 10, ["/a.txt"]))

    def test_tolerant_loader(self):
        got = Settings.from_dict({"font_size": 999, "theme": "nope", "default_view": "x", "syntax_limit_mb": 7,
                                  "text_zoom": -99, "recent_files": "no", "session_tabs": [1, "", "/a", "/A"],
                                  "word_wrap": "yes", "window_geometry": "garbage"})
        self.assertEqual(got.font_size, FONT_SIZE_MAX)
        self.assertEqual(got.theme, theme.DEFAULT_THEME)
        self.assertEqual(got.default_view, "syntax")
        self.assertEqual(got.syntax_limit_mb, 5)
        self.assertLess(got.text_zoom, 0)
        self.assertEqual(got.recent_files, [])
        self.assertEqual(got.session_tabs, ["/a"])
        self.assertFalse(got.word_wrap)
        self.assertEqual(got.window_geometry, "")
        self.assertEqual(Settings.from_dict(None).font_size, Settings().font_size)
        self.assertGreaterEqual(Settings.from_dict({"font_size": 1}).font_size, FONT_SIZE_MIN)

    def test_broken_config_file_is_ignored(self):
        with open(self.cfg, "w") as fh:
            fh.write("{not json")
        self.assertEqual(Settings.load().theme, theme.DEFAULT_THEME)

    def test_recent_files_newest_first_no_duplicates_and_capped(self):
        s = Settings()
        for i in range(RECENT_MAX + 5):
            s.remember_file(f"/f{i}.txt")
        s.remember_file("/F3.txt")
        self.assertEqual(len(s.recent_files), RECENT_MAX)
        self.assertEqual(s.recent_files[0], "/F3.txt")
        self.assertEqual(sum(p.casefold() == "/f3.txt" for p in s.recent_files), 1)
        s.forget_file("/f3.txt")
        self.assertNotIn("/F3.txt", s.recent_files)

    def test_config_never_lives_beside_the_app(self):
        with mock.patch.dict(os.environ, {"APPDATA": "C:\\Users\\x\\AppData\\Roaming"}):
            os.environ.pop("TEKTRIBE_TEXT_VIEWER_CONFIG")
            p = config.config_path()
        self.assertTrue(p.endswith(os.path.join("TekTribe", "TextViewer", "config.json")), p)
        self.assertFalse(p.startswith(config.app_dir()))

    def test_scale_labels(self):
        self.assertEqual(Settings.scale_label(0), "Auto")
        self.assertEqual(Settings.parse_scale("150%"), 150)
        self.assertEqual(Settings.parse_scale("Auto"), 0)


class ThemeAndScalingTests(unittest.TestCase):
    def tearDown(self):
        scaling.set_factor(1.0)

    def test_every_preset_is_readable(self):
        for key in theme.PRESETS:
            self.assertEqual(theme.contrast_issues(theme.build_palette(key)), [], key)

    def test_px_follows_factor(self):
        scaling.set_factor(2.0)
        self.assertEqual(scaling.px(10), 20)
        self.assertEqual(scaling.px(0.2), 1)
        scaling.set_factor(99)
        self.assertEqual(scaling.factor(), 2.0)


class UpdateTests(unittest.TestCase):
    def test_versions(self):
        self.assertTrue(updates.is_newer("v0.2.0", "0.1.0"))
        self.assertFalse(updates.is_newer("v0.1.0", "0.1.0"))
        self.assertFalse(updates.is_newer("garbage", "0.1.0"))

    def _fake(self, payload=None, error=None):
        class Resp:
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def read(s, n=-1): return json.dumps(payload).encode()

        def opener(req, timeout=0):
            if error:
                raise error
            return Resp()
        return mock.patch("urllib.request.urlopen", opener)

    def test_newer_latest_and_errors(self):
        with self._fake({"tag_name": "v9.0.0", "html_url": URL_GITHUB + "/releases/tag/v9.0.0"}):
            self.assertTrue(updates.check_latest().update_available)
        with self._fake({"tag_name": "v9.0.0", "html_url": "https://evil.example/x"}):
            self.assertTrue(updates.check_latest().url.startswith(URL_GITHUB))
        with self._fake({"tag_name": "v" + APP_VERSION}):
            self.assertEqual(updates.check_latest().status, updates.LATEST)
        with self._fake(error=urllib.error.URLError("offline")):
            self.assertEqual(updates.check_latest().status, updates.ERROR)
        with self._fake(error=urllib.error.HTTPError("u", 404, "nf", {}, None)):
            self.assertEqual(updates.check_latest().status, updates.NO_RELEASES)


class HonestyTests(unittest.TestCase):
    """The promises in the README, enforced."""

    def source(self, name):
        with open(os.path.join(ROOT, "text_viewer", name), encoding="utf-8") as fh:
            return fh.read()

    def test_only_updates_py_touches_the_network(self):
        net = re.compile(r"\b(urllib|socket|http\.client|requests|httpx|ftplib|smtplib|telnetlib)\b")
        for name in sorted(os.listdir(os.path.join(ROOT, "text_viewer"))):
            if name.endswith(".py") and name != "updates.py":
                code = "\n".join(l for l in self.source(name).splitlines() if not l.strip().startswith(("#", '"""')))
                self.assertIsNone(net.search(code), name)

    def test_no_telemetry_words(self):
        for name in sorted(os.listdir(os.path.join(ROOT, "text_viewer"))):
            if name.endswith(".py"):
                low = self.source(name).lower()
                for bad in ("analytics", "telemetry", "sentry", "mixpanel"):
                    if bad in low:
                        # the only allowed mention is a promise not to
                        self.assertTrue(all("no telemetry" in l or "never" in l for l in low.splitlines() if bad in l), name)

    def test_project_links(self):
        self.assertEqual(URL_GITHUB, "https://github.com/Napistu69/TekTribe-Text-Viewer")
        self.assertEqual(URL_OVERSEER, "https://overseer.ae")

    def test_version_is_in_one_place_and_everywhere(self):
        self.assertRegex(APP_VERSION, r"^\d+\.\d+\.\d+$")
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import version_info
        self.assertIn(f"FileVersion', '{APP_VERSION}'", version_info.render())
        with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as fh:
            self.assertRegex(fh.read(), rf"## \[{re.escape(APP_VERSION)}\]")
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            self.assertIn(APP_VERSION, fh.read())

    def test_windows_build_copies_the_docs_the_tests_need(self):
        with open(os.path.join(ROOT, "build_windows.ps1"), encoding="utf-8") as fh:
            script = fh.read()
        for name in ("LICENSE", "NOTICE", "CHANGELOG.md", "README.md", "build_windows.ps1", "app.py", "text_viewer",
                     "assets", "tests", "tools", ".github"):
            self.assertIn('"' + name + '"', script, name)
        self.assertIn("C:\\TekTribe", script)               # the refusal to build inside protected folders

    def test_release_workflow_never_replaces_release_files_or_notes(self):
        """A tag must only build and test. Uploading or rewriting a GitHub release (and its notes)
        from Actions was the Oracle Viewer lesson: the PC-tested exe and the handwritten notes
        must not be overwritten."""
        forbidden = (
            "action-gh-release",
            "upload-release-asset",
            "softprops/action-gh-release",
            "ncipollo/release-action",
            "gh release",
            "contents: write",
            "clobber",
        )
        wf = os.path.join(ROOT, ".github", "workflows")
        for name in os.listdir(wf):
            with open(os.path.join(wf, name), encoding="utf-8") as fh:
                raw = fh.read()
            # Comment-only lines may name the forbidden tools as "do not use these".
            text = "\n".join(ln for ln in raw.splitlines() if not ln.lstrip().startswith("#"))
            low = text.lower()
            for needle in forbidden:
                self.assertNotIn(needle.lower(), low, f"{name} mentions {needle}")
            self.assertIn("contents: read", raw.lower(), name)

    def test_diagnose_proves_the_markdown_renderer_is_present(self):
        """The packaged exe is checked with --diagnose; it must show the Markdown parser really ran."""
        import contextlib, importlib.util, io, json
        spec = importlib.util.spec_from_file_location("tv_app", os.path.join(ROOT, "app.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            mod.diagnose()
        kinds = json.loads(buf.getvalue())["markdown_render_check"]
        self.assertIn("h1", kinds)
        self.assertIn("li", kinds)
        self.assertIn("code", kinds)

    def test_licence_is_mit_with_tektribe_copyright(self):
        with open(os.path.join(ROOT, "LICENSE"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertTrue(text.startswith("MIT License"))
        self.assertIn("Copyright (c) 2026 TekTribe / Napištu", text)

    def test_icons_exist_and_are_real(self):
        for rel in ("assets/icon.svg", "assets/icon.png", "assets/icon.ico", "assets/png/icon-512.png"):
            self.assertGreater(os.path.getsize(os.path.join(ROOT, rel)), 500, rel)
        with open(os.path.join(ROOT, "assets", "icon.ico"), "rb") as fh:
            head = fh.read(6)
        self.assertEqual(head[:4], b"\x00\x00\x01\x00")
        self.assertGreaterEqual(int.from_bytes(head[4:6], "little"), 6)

    def test_notice_names_every_bundled_package_and_the_readme_points_to_it(self):
        with open(os.path.join(ROOT, "NOTICE"), encoding="utf-8") as fh:
            notice = fh.read()
        for word in ("mistune", "BSD 3-Clause", "Pygments", "BSD 2-Clause", "tkinterdnd2", "Pillow", "Redistribution and use"):
            self.assertIn(word, notice)
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as fh:
            readme = fh.read()
        for word in ("mistune", "BSD 3-Clause", "NOTICE", "Rendered view"):
            self.assertIn(word, readme)
        with open(os.path.join(ROOT, "tektribe_text_viewer.spec"), encoding="utf-8") as fh:
            spec = fh.read()
        self.assertIn('collect_submodules("mistune")', spec)            # plug-ins are loaded by name, so PyInstaller needs the list
        self.assertIn("NOTICE", spec)

    def test_requirements_are_open_source_and_pinned(self):
        with open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8") as fh:
            lines = [l.strip() for l in fh if l.strip() and not l.startswith("#")]
        self.assertEqual(sorted(l.split("==")[0] for l in lines), ["Pillow", "Pygments", "mistune", "tkinterdnd2"])
        self.assertTrue(all("==" in l for l in lines))


if __name__ == "__main__":
    unittest.main()
