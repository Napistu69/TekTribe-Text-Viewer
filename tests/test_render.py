"""Markdown -> styled pieces (render.py) and the Markdown settings. No display needed."""
from __future__ import annotations

import gc
import os
import re
import socket
import threading
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

import fixtures  # noqa: E402
import mistune  # noqa: E402
from text_viewer import highlight, render  # noqa: E402
from text_viewer.settings import MARKDOWN_VIEW_CHOICES, Settings  # noqa: E402


def segs(md):
    return render.render_text(md)


def find(md, text):
    """The first piece whose text equals `text`."""
    for s in segs(md):
        if s.text == text:
            return s
    raise AssertionError(f"{text!r} not found in {[s.text for s in segs(md)]}")


class BlockTests(unittest.TestCase):
    def test_six_heading_levels_get_six_block_styles(self):
        md = "\n\n".join(f"{'#' * n} Level {n}" for n in range(1, 7))
        for n in range(1, 7):
            self.assertEqual(find(md, f"Level {n}").block, (f"h{n}", 0, 0))

    def test_underlined_headings_count_too(self):
        self.assertEqual(find("Big\n===\n\nSmall\n-----\n", "Big").block[0], "h1")
        self.assertEqual(find("Big\n===\n\nSmall\n-----\n", "Small").block[0], "h2")

    def test_paragraphs_and_soft_breaks(self):
        pieces = segs("one\ntwo\n\nnext")
        self.assertEqual("".join(s.text for s in pieces), "one two\nnext\n")
        self.assertTrue(all(s.block == ("p", 0, 0) for s in pieces))

    def test_hard_break_makes_a_new_line(self):
        self.assertEqual("".join(s.text for s in segs("one  \ntwo")), "one\ntwo\n")

    def test_bulleted_list_nests_with_a_new_bullet_each_level(self):
        pieces = segs("- top\n  - middle\n    - deep\n- next top\n")
        marks = [(s.text, s.block) for s in pieces if s.text in render.BULLETS]
        self.assertEqual(marks, [("•", ("li", 0, 0)), ("◦", ("li", 0, 1)), ("▪", ("li", 0, 2)), ("•", ("li", 0, 0))])

    def test_numbered_list_keeps_its_start_and_counts_up(self):
        marks = [s.text for s in segs("3. c\n4. d\n5. e\n") if s.text.endswith(".") and s.text[0].isdigit()]
        self.assertEqual(marks, ["3.", "4.", "5."])

    def test_ordered_list_inside_bullets(self):
        pieces = segs("- fruit\n  1. apple\n  2. pear\n")
        self.assertEqual([s.block for s in pieces if s.text in ("1.", "2.")], [("li", 0, 1), ("li", 0, 1)])

    def test_task_list_shows_boxes(self):
        pieces = segs("- [x] done\n- [ ] todo\n")
        self.assertEqual([s.text for s in pieces if s.text in ("☑", "☐")], ["☑", "☐"])
        self.assertTrue(all(render.TASK in s.inline for s in pieces if s.text in ("☑", "☐")))

    def test_paragraph_inside_a_list_item_is_indented_like_the_item(self):
        pieces = segs("- first\n\n  more words\n")
        self.assertEqual(find("- first\n\n  more words\n", "more words").block, ("p", 0, 1))

    def test_block_quote_depth(self):
        self.assertEqual(find("> one\n>\n> > two\n", "one").block, ("p", 1, 0))
        self.assertEqual(find("> one\n>\n> > two\n", "two").block, ("p", 2, 0))

    def test_horizontal_rule(self):
        self.assertIn("hr", [s.block[0] for s in segs("a\n\n---\n\nb")])

    def test_fenced_code_is_a_code_block_and_keeps_its_lines(self):
        pieces = segs("```\nfirst\n  second\n```\n")
        code = "".join(s.text for s in pieces if s.block[0] == "code")
        self.assertEqual(code, "first\n  second\n")

    def test_fenced_code_with_a_language_is_coloured_by_pygments(self):
        pieces = segs('```python\nprint("hi", 3)\n```\n')
        tags = {t for s in pieces if s.block[0] == "code" for t in s.inline}
        self.assertTrue({highlight.SYN_PREFIX + "str", highlight.SYN_PREFIX + "num"} <= tags, tags)

    def test_unknown_language_is_shown_uncoloured_not_dropped(self):
        pieces = segs("```nosuchlang\nx = 1\n```\n")
        self.assertEqual("".join(s.text for s in pieces if s.block[0] == "code"), "x = 1\n")
        self.assertFalse([t for s in pieces for t in s.inline if t.startswith(highlight.SYN_PREFIX)])

    def test_huge_fenced_code_skips_colour_but_shows_everything(self):
        body = "x = 1\n" * (render.CODE_COLOUR_LIMIT // 6 + 100)
        pieces = segs(f"```python\n{body}```\n")
        code = "".join(s.text for s in pieces if s.block[0] == "code")
        self.assertEqual(code, body)
        self.assertFalse([t for s in pieces for t in s.inline if t.startswith(highlight.SYN_PREFIX)])

    def test_indented_code_block(self):
        pieces = segs("text\n\n    indented code\n")
        self.assertIn("indented code\n", "".join(s.text for s in pieces if s.block[0] == "code"))


class InlineTests(unittest.TestCase):
    def test_bold_italic_both_code_and_strike(self):
        md = "**b** *i* ***both*** `c` ~~gone~~"
        self.assertEqual(find(md, "b").inline, (render.B,))
        self.assertEqual(find(md, "i").inline, (render.I,))
        self.assertEqual(find(md, "both").inline, (render.BI,))
        self.assertEqual(find(md, "c").inline, (render.CODE,))
        self.assertEqual(find(md, "gone").inline, (render.S,))

    def test_bold_inside_a_heading_keeps_the_heading_block(self):
        self.assertEqual(find("## A **bold** word", "bold").block, ("h2", 0, 0))

    def test_code_inside_bold_and_link_keeps_both(self):
        s = find("[**`x`**](https://e.example)", "x")
        self.assertIn(render.CODE, s.inline)
        self.assertIn(render.LINK, s.inline)
        self.assertEqual(s.url, "https://e.example")

    def test_plain_text_pieces_carry_no_inline_style(self):
        self.assertEqual(find("hello", "hello").inline, ())


class LinkAndImageSafetyTests(unittest.TestCase):
    def test_only_http_and_https_are_ever_live(self):
        live = ["http://a.example", "https://a.example/p?q=1#z", "HTTPS://A.EXAMPLE"]
        dead = ["javascript:alert(1)", "file:///c:/x", "mailto:a@b.c", "ftp://a.example", "data:text/html,x",
                "//a.example", "docs/a.md", "#top", "https://", "http:///x", "http://a b", "vbscript:x", "ms-settings:x",
                "\\\\server\\share", ""]
        for u in live:
            self.assertEqual(render.safe_url(u), u)
        for u in dead:
            self.assertEqual(render.safe_url(u), "", u)

    def test_a_dead_link_shows_its_words_but_cannot_be_clicked(self):
        for target in ("javascript:alert(1)", "file:///c:/Windows", "docs/other.md", "mailto:a@b.c"):
            s = find(f"[click me]({target})", "click me")
            self.assertEqual(s.url, "", target)
            self.assertIn(render.DEAD, s.inline)
            self.assertNotIn(render.LINK, s.inline)

    def test_a_good_link_is_live(self):
        s = find("[home](https://example.invalid/x)", "home")
        self.assertEqual((s.url, render.LINK in s.inline), ("https://example.invalid/x", True))

    def test_bare_addresses_and_angle_links_become_links(self):
        urls = {s.url for s in segs("see https://bare.example/x and <https://angle.example/y>") if s.url}
        self.assertEqual(urls, {"https://bare.example/x", "https://angle.example/y"})

    def test_images_are_only_a_text_placeholder(self):
        s = find("![a red barn](https://img.example/barn.png)", "[image: a red barn]")
        self.assertIn(render.IMG, s.inline)
        self.assertEqual(s.url, "")

    def test_image_without_alt_text_still_gets_a_placeholder(self):
        self.assertIn("[image]", [s.text for s in segs("![](x.png)")])

    def test_a_badge_image_inside_a_link_is_a_clickable_placeholder(self):
        s = find("[![build](https://img.example/b.svg)](https://ci.example/run)", "[image: build]")
        self.assertEqual(s.url, "https://ci.example/run")

    def test_html_blocks_are_shown_as_literal_text_not_run(self):
        md = "<script>alert(1)</script>\n\n<div onclick='x()'>hello</div>\n"
        pieces = segs(md)
        html = "".join(s.text for s in pieces if s.block[0] == "html")
        self.assertIn("<script>alert(1)</script>", html)
        self.assertIn("<div onclick='x()'>hello</div>", html)
        self.assertTrue(all(render.HTML in s.inline for s in pieces if s.block[0] == "html" and s.text.strip()))

    def test_inline_html_is_literal_too(self):
        s = find("a <b>x</b> b", "<b>")
        self.assertIn(render.HTML, s.inline)

    def test_rendering_never_touches_the_network_or_the_disk(self):
        def boom(*a, **k):
            raise AssertionError("network call during rendering")
        with mock.patch.object(socket.socket, "connect", boom), mock.patch("socket.create_connection", boom), \
                mock.patch("socket.getaddrinfo", boom), mock.patch("builtins.open", boom):
            pieces = segs(fixtures.RICH_MD + "\n![x](https://img.example/a.png)\n[l](https://l.example)\n")
        self.assertTrue(pieces)

    def test_render_module_has_no_network_imports(self):
        with open(os.path.join(ROOT, "text_viewer", "render.py"), encoding="utf-8") as fh:
            code = fh.read()
        self.assertIsNone(re.search(r"^\s*(import|from)\s+(urllib|socket|http|requests|webbrowser|ssl)\b", code, re.M))


class TableTests(unittest.TestCase):
    MD = "| Name | Qty |\n|:-----|----:|\n| apple | 3 |\n| fig | 12 |\n"

    def lines(self, md=None):
        text = "".join(s.text for s in segs(md or self.MD) if s.block[0] == "table")
        return text.rstrip("\n").split("\n")

    def test_grid_has_borders_header_rule_and_every_row(self):
        lines = self.lines()
        self.assertEqual(len(lines), 6)
        self.assertTrue(lines[0].startswith("┌") and lines[0].endswith("┐"))
        self.assertTrue(lines[2].startswith("├") and lines[2].endswith("┤"))
        self.assertTrue(lines[-1].startswith("└") and lines[-1].endswith("┘"))
        self.assertIn("apple", lines[3])
        self.assertIn("fig", lines[4])

    def test_every_line_is_the_same_width_so_columns_line_up(self):
        lines = self.lines()
        self.assertEqual({render.display_width(l) for l in lines}, {render.display_width(lines[0])})

    def test_alignment_left_and_right(self):
        lines = self.lines()
        cells = [c.strip("│ ") for c in lines[4].split("│")[1:-1]]
        self.assertTrue(lines[4].split("│")[1].startswith(" fig"))               # left
        self.assertTrue(lines[4].split("│")[2].endswith("12 "))                  # right
        self.assertEqual(cells, ["fig", "12"])

    def test_centre_alignment(self):
        lines = self.lines("| a |\n|:-:|\n| xxxxx |\n| y |\n")
        self.assertIn("│   y   │", lines)
        self.assertIn("│ xxxxx │", lines)

    def test_header_cells_are_marked_and_borders_are_marked(self):
        pieces = [s for s in segs(self.MD) if s.block[0] == "table"]
        self.assertIn(render.THEAD, {t for s in pieces if "Name" in s.text for t in s.inline})
        self.assertNotIn(render.THEAD, {t for s in pieces if "apple" in s.text for t in s.inline})
        self.assertIn(render.TBORDER, {t for s in pieces if s.text == "│" for t in s.inline})

    def test_long_cells_wrap_inside_the_cell(self):
        long = "word " * 30
        lines = self.lines(f"| a |\n|---|\n| {long} |\n")
        self.assertGreater(len(lines), 5)
        self.assertLessEqual(max(render.display_width(l) for l in lines), render.CELL_WIDTH + 4)

    def test_ragged_rows_and_missing_cells_do_not_crash(self):
        lines = self.lines("| a | b | c |\n|---|---|---|\n| 1 |\n| 1 | 2 | 3 | 4 |\n")
        self.assertTrue(lines)

    def test_wide_characters_count_as_two_columns(self):
        lines = self.lines("| 名前 |\n|---|\n| abcd |\n")
        self.assertEqual(len({render.display_width(l) for l in lines}), 1)

    def test_formatting_inside_cells_is_flattened_to_words(self):
        text = "".join(s.text for s in segs("| a |\n|---|\n| **bold** `code` [l](https://x.y) |\n") if s.block[0] == "table")
        self.assertIn("bold code l", text)


class RobustnessTests(unittest.TestCase):
    def test_empty_and_blank_documents(self):
        self.assertEqual(segs(""), [])
        self.assertEqual(segs("\n\n  \n"), [])

    def test_very_deep_nesting_does_not_crash(self):
        for md in ("> " * 120 + "deep", "".join("  " * i + "- x\n" for i in range(120)), "[" * 500 + "x" + "]" * 500):
            self.assertTrue(isinstance(segs(md), list))

    def test_odd_input_never_raises(self):
        for md in ("\x00\x01 weird", "| a |\n|", "```", "~~~~\nx", "[a]: b\n\n[a]", "<!-- c -->", "* * *", "\ufeff# bom",
                   "😀 **😀** `😀`", "a\r\nb\rc"):
            self.assertTrue(isinstance(segs(md), list), repr(md))

    def test_pieces_arrive_in_batches_so_big_pages_fill_slowly(self):
        batches = list(render.segments(render.parse("- item\n" * 5000)))
        self.assertGreater(len(batches), 3)
        self.assertTrue(all(len(b) <= render.BATCH + 80 for b in batches))

    def test_progress_runs_from_zero_to_one(self):
        stream = render.segments(render.parse("# a\n\nb\n\n" * 50))
        self.assertEqual(stream.fraction, 0.0)
        for _ in stream:
            pass
        self.assertEqual(stream.fraction, 1.0)

    def test_rendering_does_not_lose_words(self):
        words = re.findall(r"[A-Za-z]{4,}", "".join(s.text for s in segs(fixtures.RICH_MD)))
        for w in ("Garden", "Planner", "kitchen", "garden", "Quick", "start", "herbs", "tomatoes", "Water", "morning",
                  "beds", "planned", "Sort", "seeds", "Label", "pots", "project", "page", "sketch", "HTML"):
            self.assertIn(w, words)


class ParseThreadSafetyTests(unittest.TestCase):
    def test_the_garbage_collector_is_off_only_while_a_parse_runs(self):
        seen = []
        real = mistune.create_markdown

        def spy(*a, **k):
            seen.append(gc.isenabled())
            return real(*a, **k)

        was = gc.isenabled()
        gc.enable()
        try:
            with mock.patch.object(mistune, "create_markdown", spy):
                render.parse("# hi")
            self.assertEqual(seen, [False])
            self.assertTrue(gc.isenabled())
        finally:
            if not was:
                gc.disable()

    def test_two_parses_at_once_leave_the_collector_as_they_found_it(self):
        was = gc.isenabled()
        gc.enable()
        try:
            out = []
            threads = [threading.Thread(target=lambda: out.append(len(render.parse("- a\n- b\n" * 3000)))) for _ in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(out, [1] * 4)
            self.assertTrue(gc.isenabled())
        finally:
            if not was:
                gc.disable()

    def test_a_parse_that_fails_still_turns_the_collector_back_on(self):
        gc.enable()
        with mock.patch.object(mistune, "create_markdown", side_effect=RecursionError):
            with self.assertRaises(RecursionError):
                render.parse("x")
        self.assertTrue(gc.isenabled())


class MarkdownNameTests(unittest.TestCase):
    def test_markdown_extensions(self):
        for name in ("a.md", "A.MD", "x.markdown", "x.mdown", r"C:\docs\README.Md"):
            self.assertTrue(render.is_markdown_name(name), name)
        for name in ("a.txt", "notes", "a.md.txt", "a.mdx", "a.rst", "garden.py", ""):
            self.assertFalse(render.is_markdown_name(name), name)

    def test_mdown_is_coloured_as_markdown_in_the_source_view_too(self):
        self.assertEqual(highlight.detect_language("x.mdown", ""), "Markdown")


class MarkdownSettingsTests(unittest.TestCase):
    def test_default_is_rendered(self):
        self.assertEqual(Settings().markdown_view, "rendered")
        self.assertEqual(MARKDOWN_VIEW_CHOICES, ("rendered", "syntax", "plain", "same"))

    def test_bad_values_fall_back_and_good_ones_survive_a_round_trip(self):
        for bad in ("pretty", 3, None, True, ["rendered"]):
            self.assertEqual(Settings.from_dict({"markdown_view": bad}).markdown_view, "rendered")
        for good in MARKDOWN_VIEW_CHOICES:
            s = Settings()
            s.markdown_view = good
            self.assertEqual(Settings.from_dict(s.to_dict()).markdown_view, good)

    def test_old_settings_files_without_the_option_still_load(self):
        self.assertEqual(Settings.from_dict({"theme": "forest"}).markdown_view, "rendered")


if __name__ == "__main__":
    unittest.main()
