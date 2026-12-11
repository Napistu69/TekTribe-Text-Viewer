"""TekPad's own settings sections (the Appearance section comes from the glass kit). Changes save at once."""
from __future__ import annotations

from .. import highlight as H  # noqa: F401
from ..settings import MARKDOWN_VIEW_CHOICES, SYNTAX_LIMIT_CHOICES
from .theme import fonts
from .theme.settings_kit import APPEARANCE, Section, SettingRow, combo, section
from .theme.widgets import SegmentedControl, ToggleSwitch, button, label

MD_LABELS = {"rendered": "Rendered page", "syntax": "Syntax colours", "plain": "Plain text", "same": "Same as other files"}
AUTO_TEXT_FONT = "Automatic"           # Cascadia Mono, then Consolas (said in the row's description)


def sections(win) -> list[Section]:
    s = win.settings

    def toggle(attr):
        t = ToggleSwitch(getattr(s, attr))
        t.toggled.connect(lambda on: win.update_setting(**{attr: on}))
        return t

    def general():
        view = SegmentedControl([("syntax", "Syntax colours"), ("plain", "Plain text")], s.default_view)
        view.changed.connect(lambda k: win.update_setting(default_view=k))
        md = combo([MD_LABELS[k] for k in MARKDOWN_VIEW_CHOICES], MARKDOWN_VIEW_CHOICES.index(s.markdown_view), 200)
        md.currentIndexChanged.connect(lambda i: win.update_setting(markdown_view=MARKDOWN_VIEW_CHOICES[i]))
        families = [AUTO_TEXT_FONT] + fonts.installed_families()
        cur = families.index(s.text_font) if s.text_font in families else 0
        tf = combo(families, cur, 240)
        tf.currentIndexChanged.connect(lambda i: win.update_setting(text_font="" if i == 0 else families[i]))
        return section("General", [
            SettingRow("Files open in", "How a file looks when it opens. Each tab can switch afterwards.", view),
            SettingRow("Markdown files open in", "For .md, .markdown and .mdown files.", md),
            SettingRow("Font for the text", "Automatic uses Cascadia Mono, or Consolas. The size follows Appearance → Text size, plus Ctrl + / Ctrl − zoom.", tf),
            SettingRow("Wrap long lines", "Long lines continue on the next row instead of scrolling sideways.",
                       toggle("word_wrap")),
            SettingRow("Line numbers", "Numbers down the left side of the text.", toggle("line_numbers")),
        ])

    def files():
        lim = combo([f"{n} MB" for n in SYNTAX_LIMIT_CHOICES],
                    SYNTAX_LIMIT_CHOICES.index(s.syntax_limit_mb) if s.syntax_limit_mb in SYNTAX_LIMIT_CHOICES else 2, 120)
        lim.currentIndexChanged.connect(lambda i: win.update_setting(syntax_limit_mb=SYNTAX_LIMIT_CHOICES[i]))
        clear = button("Clear the list")
        clear.clicked.connect(win.clear_recent)
        return section("Files", [
            SettingRow("Reopen last time's tabs", "When TekPad starts, the files you had open come back.",
                       toggle("restore_session")),
            SettingRow("Notice when a file changes", "If another program changes an open file, offer to reload it.",
                       toggle("watch_files")),
            SettingRow("Colour files up to", "Bigger files open in plain text so they stay quick.", lim),
            SettingRow("Remember the window size", "Opens where and how big it was last time.", toggle("remember_window")),
            SettingRow("Recent files", "The list under Recent ▾.", clear),
        ])

    def updates_section():
        check = button("Check now")
        check.clicked.connect(lambda: win.check_updates(manual=True))
        win.w_update_status = label(win.update_status, "caption", wrap=True)
        return section("Updates", [
            SettingRow("Check for updates at start-up",
                       "Off by default. When on, TekPad asks GitHub once at start-up if a newer version exists. "
                       "Nothing about you or your files is sent.", toggle("check_updates_on_startup")),
            SettingRow("Check for a newer TekPad now", "", check),
            win.w_update_status,
        ])

    return [Section("general", "General", "sliders", general), Section("files", "Files", "folder", files),
            Section(APPEARANCE, "Appearance", "palette"), Section("updates", "Updates", "retry", updates_section)]
