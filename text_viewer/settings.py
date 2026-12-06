"""User settings, stored under the "settings" key of config.json (see config.py)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from . import config
from . import theme
from .scaling import UI_SCALE_CHOICES, UI_SCALE_MAX

FONT_SIZE_MIN, FONT_SIZE_MAX, FONT_SIZE_DEFAULT = 7, 28, 10
RECENT_MAX = 12
SESSION_MAX = 40
ZOOM_MIN, ZOOM_MAX = -6, 30
SYNTAX_LIMIT_CHOICES = (1, 2, 5, 10, 20, 50)   # MB; bigger files open in plain view unless you ask for colour
VIEW_CHOICES = ("syntax", "plain")
MARKDOWN_VIEW_CHOICES = ("rendered", "syntax", "plain", "same")   # how .md files open ("same" = like every other file)


@dataclass
class Settings:
    # appearance
    font_family: str = ""            # interface font; "" = automatic (Segoe UI on Windows)
    font_size: int = FONT_SIZE_DEFAULT
    text_font: str = ""              # font for file text; "" = automatic monospace (Cascadia Mono / Consolas)
    text_zoom: int = 0               # Ctrl +/- steps, added to font_size for the file text
    ui_scale: int = 0                # 0 = Auto, else 100..200 (percent)
    theme: str = theme.DEFAULT_THEME
    custom_text: str = ""
    custom_accent: str = ""
    custom_bg: str = ""
    custom_action: str = ""
    # behaviour
    default_view: str = "syntax"     # how a file opens: "syntax" or "plain" (each tab can be switched afterwards)
    markdown_view: str = "rendered"  # how .md / .markdown / .mdown files open: rendered, syntax, plain or same
    word_wrap: bool = False
    line_numbers: bool = True
    restore_session: bool = True     # reopen last time's tabs on start
    watch_files: bool = True         # offer a reload when an open file changes on disk
    syntax_limit_mb: int = 5
    last_folder: str = ""            # folder of the last Open dialog
    recent_files: list = field(default_factory=list)   # up to RECENT_MAX paths, newest first
    session_tabs: list = field(default_factory=list)   # paths open when the app last closed
    session_active: str = ""
    remember_window: bool = True
    window_geometry: str = ""        # "WxH+X+Y", written on close when remember_window is on
    window_zoomed: bool = False
    check_updates_on_startup: bool = False   # off by default: the app is offline unless you ask

    # ------------------------------------------------------------ helpers
    def overrides(self) -> dict:
        return {"text": self.custom_text, "accent": self.custom_accent, "bg": self.custom_bg, "action": self.custom_action}

    def apply_theme(self) -> dict:
        return theme.apply(self.theme, self.overrides())

    def to_dict(self) -> dict:
        return asdict(self)

    def copy(self) -> "Settings":
        return Settings.from_dict(self.to_dict())

    @classmethod
    def from_dict(cls, raw: dict | None) -> "Settings":
        """Tolerant loader: wrong types or out-of-range values fall back to the default for that field."""
        d = cls()
        raw = raw if isinstance(raw, dict) else {}

        def text(key):
            v = raw.get(key)
            return v.strip() if isinstance(v, str) else getattr(d, key)

        def flag(key):
            v = raw.get(key)
            return v if isinstance(v, bool) else getattr(d, key)

        d.font_family = text("font_family")
        size = raw.get("font_size")
        if isinstance(size, (int, float)) and not isinstance(size, bool):
            d.font_size = int(min(FONT_SIZE_MAX, max(FONT_SIZE_MIN, round(size))))
        scale = raw.get("ui_scale")
        if isinstance(scale, (int, float)) and not isinstance(scale, bool):
            d.ui_scale = 0 if scale == 0 else int(min(UI_SCALE_MAX, max(100, round(scale))))
        t = raw.get("theme")
        d.theme = t if t in theme.PRESETS else theme.DEFAULT_THEME
        for key in ("custom_text", "custom_accent", "custom_bg", "custom_action"):
            setattr(d, key, theme.clean_hex(raw.get(key, "")))
        d.text_font = text("text_font")
        z = raw.get("text_zoom")
        if isinstance(z, (int, float)) and not isinstance(z, bool):
            d.text_zoom = int(min(ZOOM_MAX, max(ZOOM_MIN, round(z))))
        v = raw.get("default_view")
        d.default_view = v if v in VIEW_CHOICES else d.default_view
        mv = raw.get("markdown_view")
        d.markdown_view = mv if mv in MARKDOWN_VIEW_CHOICES else d.markdown_view
        lim = raw.get("syntax_limit_mb")
        d.syntax_limit_mb = lim if isinstance(lim, int) and not isinstance(lim, bool) and lim in SYNTAX_LIMIT_CHOICES else d.syntax_limit_mb
        d.last_folder = text("last_folder")
        d.recent_files = _clean_paths(raw.get("recent_files"), RECENT_MAX)
        d.session_tabs = _clean_paths(raw.get("session_tabs"), SESSION_MAX)
        d.session_active = text("session_active")
        for key in ("word_wrap", "line_numbers", "restore_session", "watch_files",
                    "remember_window", "window_zoomed", "check_updates_on_startup"):
            setattr(d, key, flag(key))
        geo = raw.get("window_geometry")
        d.window_geometry = geo if isinstance(geo, str) and _valid_geometry(geo) else ""
        return d

    @classmethod
    def load(cls) -> "Settings":
        return cls.from_dict(config.load().get("settings"))

    def save(self) -> None:
        config.update(settings=self.to_dict())

    def remember_file(self, path: str) -> None:
        """Put `path` at the front of the recent list (no duplicates, at most RECENT_MAX)."""
        path = (path or "").strip()
        if not path:
            return
        key = path.casefold()
        rest = [p for p in self.recent_files if p.casefold() != key]
        self.recent_files = [path] + rest[:RECENT_MAX - 1]

    def forget_file(self, path: str) -> None:
        self.recent_files = [p for p in self.recent_files if p.casefold() != (path or "").casefold()]

    @staticmethod
    def scale_label(percent: int) -> str:
        return "Auto" if not percent else f"{percent}%"

    @staticmethod
    def scale_choices() -> list[str]:
        return ["Auto"] + [f"{p}%" for p in UI_SCALE_CHOICES]

    @staticmethod
    def parse_scale(label: str) -> int:
        label = (label or "").strip().rstrip("%")
        if not label.isdigit():
            return 0
        n = int(label)
        if n <= 0:
            return 0
        return int(min(UI_SCALE_MAX, max(100, n)))


def _clean_paths(raw, limit: int) -> list:
    out, seen = [], set()
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, str) and item.strip():
            pth = item.strip()
            key = pth.casefold()
            if key not in seen:
                seen.add(key)
                out.append(pth)
            if len(out) >= limit:
                break
    return out


def _valid_geometry(geo: str) -> bool:
    import re
    return bool(re.match(r"^\d{3,5}x\d{3,5}[+-]-?\d{1,5}[+-]-?\d{1,5}$", geo))
