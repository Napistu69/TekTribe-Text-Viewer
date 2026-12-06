"""TekTribe colour themes.

Source: FND-004 Color Doctrine v1.4 (Oracle: TekTribe_Foundations/TekTribe Color Doctrine - Spectral
Perception & The Frequency of Spirit.md). The doctrine names colour families, not hex codes, so every
value here is derived from them: Natural greens (emerald / forest), the Overseer Tek tier (cyan, teal,
soft ice-blue) and the warm tier (gold, amber, copper).

Excluded by doctrine (Synthetic tier): magenta, ultraviolet purple, chrome, electric ice-blue, glitch.
No preset uses them, and the Settings window warns when a custom colour lands in that band.

The module-level names (VOID, TEAL, ...) always hold the *active* palette; call apply() to switch.
"""
from __future__ import annotations

import colorsys
import re

HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

TOKENS = ("VOID", "VOID_PANEL", "VOID_RAISED", "VOID_LINE", "VOID_HOVER", "ROW_ALT",
          "TEAL", "TEAL_DIM", "CYAN", "ICE", "GOLD", "GOLD_HOVER", "AMBER", "AMBER_HOVER", "COPPER",
          "TEXT", "TEXT_MUTED", "TEXT_ON_GOLD", "TEXT_ON_AMBER", "DISABLED_FG", "ERROR",
          "PILL_OK_BG", "PILL_WARN_BG", "PILL_WARN_FG")

PRESETS: dict[str, dict] = {
    "emerald": dict(
        label="Emerald forest (default)", dark=True,
        VOID="#05120D", VOID_PANEL="#0A1D15", VOID_RAISED="#10281E", VOID_LINE="#1E4233", VOID_HOVER="#163528",
        ROW_ALT="#0D2219", TEAL="#1FB88A", TEAL_DIM="#11664C", CYAN="#3CE0B8", ICE="#C8F5E6",
        GOLD="#D9A441", GOLD_HOVER="#E8B85A", AMBER="#E08A2E", AMBER_HOVER="#EE9C45", COPPER="#B8733A",
        TEXT="#E8F2ED", TEXT_MUTED="#8AA89B", TEXT_ON_GOLD="#140E04", TEXT_ON_AMBER="#140E04",
        DISABLED_FG="#476256", ERROR="#D2603A",
        PILL_OK_BG="#0B271C", PILL_WARN_BG="#2A1A0A", PILL_WARN_FG="#F3C58C"),
    "forest": dict(
        label="Forest (moss and bark)", dark=True,
        VOID="#0F140C", VOID_PANEL="#161D11", VOID_RAISED="#1F2918", VOID_LINE="#394A2C", VOID_HOVER="#2A361F",
        ROW_ALT="#1A2214", TEAL="#86B96D", TEAL_DIM="#3F5E2E", CYAN="#ABD98F", ICE="#E4F3D8",
        GOLD="#D9A441", GOLD_HOVER="#E8B85A", AMBER="#E08A2E", AMBER_HOVER="#EE9C45", COPPER="#B8733A",
        TEXT="#EAF0E1", TEXT_MUTED="#A0B38E", TEXT_ON_GOLD="#140E04", TEXT_ON_AMBER="#140E04",
        DISABLED_FG="#5A6B4E", ERROR="#D2603A",
        PILL_OK_BG="#1C2B14", PILL_WARN_BG="#2A1A0A", PILL_WARN_FG="#F3C58C"),
    "void": dict(
        label="Void (original dark teal)", dark=True,
        VOID="#07090C", VOID_PANEL="#0E1318", VOID_RAISED="#151C23", VOID_LINE="#22303A", VOID_HOVER="#1B2630",
        ROW_ALT="#121920", TEAL="#1FB5A8", TEAL_DIM="#12665F", CYAN="#3FD8E6", ICE="#BFEFF2",
        GOLD="#D9A441", GOLD_HOVER="#E8B85A", AMBER="#E08A2E", AMBER_HOVER="#EE9C45", COPPER="#B8733A",
        TEXT="#E6ECEF", TEXT_MUTED="#8A9AA5", TEXT_ON_GOLD="#140E04", TEXT_ON_AMBER="#140E04",
        DISABLED_FG="#4A5862", ERROR="#D2603A",
        PILL_OK_BG="#0C2523", PILL_WARN_BG="#2A1A0A", PILL_WARN_FG="#F3C58C"),
    "contrast": dict(
        label="High contrast", dark=True,
        VOID="#000000", VOID_PANEL="#0A0A0A", VOID_RAISED="#161616", VOID_LINE="#9A9A9A", VOID_HOVER="#2C2C2C",
        ROW_ALT="#101010", TEAL="#00E5B0", TEAL_DIM="#00664D", CYAN="#5CFFD8", ICE="#FFFFFF",
        GOLD="#FFD23F", GOLD_HOVER="#FFE27A", AMBER="#FF9F1C", AMBER_HOVER="#FFB44D", COPPER="#E0924F",
        TEXT="#FFFFFF", TEXT_MUTED="#D4D4D4", TEXT_ON_GOLD="#000000", TEXT_ON_AMBER="#000000",
        DISABLED_FG="#8C8C8C", ERROR="#FF8A63",
        PILL_OK_BG="#00261C", PILL_WARN_BG="#331D00", PILL_WARN_FG="#FFDDA6"),
    "light": dict(
        label="Light (sage)", dark=False,
        VOID="#EEF3F0", VOID_PANEL="#FFFFFF", VOID_RAISED="#E7EFEA", VOID_LINE="#B4C7BD", VOID_HOVER="#D8E6DF",
        ROW_ALT="#F4F8F6", TEAL="#0B7A5B", TEAL_DIM="#BDE5D6", CYAN="#0A6A50", ICE="#0A3D2E",
        GOLD="#C98A1B", GOLD_HOVER="#DBA032", AMBER="#B25B0C", AMBER_HOVER="#C46B18", COPPER="#8F5424",
        TEXT="#12261E", TEXT_MUTED="#4A6558", TEXT_ON_GOLD="#1E1300", TEXT_ON_AMBER="#FFFFFF",
        DISABLED_FG="#8FA59A", ERROR="#B03A1A",
        PILL_OK_BG="#D3EEE2", PILL_WARN_BG="#FBE5C8", PILL_WARN_FG="#6E3704"),
}
DEFAULT_THEME = "emerald"

OVERRIDE_KEYS = ("text", "accent", "bg", "action")   # what the Settings window lets you override


# ---------------------------------------------------------------- colour maths
def _rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _hex(rgb) -> str:
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(round(c)))) for c in rgb)


def mix(a: str, b: str, t: float) -> str:
    """t=0 -> a, t=1 -> b."""
    ra, rb = _rgb(a), _rgb(b)
    return _hex([ra[i] + (rb[i] - ra[i]) * t for i in range(3)])


def luminance(h: str) -> float:
    def ch(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(c) for c in _rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def is_dark(h: str) -> bool:
    return luminance(h) < 0.25


def best_on(bg: str) -> str:
    """Near-black or near-white, whichever reads better on bg."""
    return "#140E04" if contrast("#140E04", bg) >= contrast("#FFFFFF", bg) else "#FFFFFF"


def doctrine_warning(h: str) -> str | None:
    """Color Doctrine: Synthetic tier = magenta / UV purple / chrome. Returns a note for a colour in that band."""
    if not HEX_RE.match(h or ""):
        return None
    r, g, b = (c / 255 for c in _rgb(h))
    hue, light, sat = colorsys.rgb_to_hls(r, g, b)
    hue *= 360
    if sat > 0.25 and 0.12 < light < 0.9 and 265 <= hue <= 345:
        return "This colour sits in the magenta / ultraviolet band the Color Doctrine reserves for the Synthetic tier."
    return None


# ---------------------------------------------------------------- building a palette
def clean_hex(value) -> str:
    value = (value or "").strip()
    if re.match(r"^[0-9a-fA-F]{6}$", value):
        value = "#" + value
    return value.upper() if HEX_RE.match(value) else ""


def build_palette(theme: str = DEFAULT_THEME, overrides: dict | None = None) -> dict:
    """Preset tokens plus optional custom text / accent / bg / action colours. Pure function."""
    p = dict(PRESETS.get(theme, PRESETS[DEFAULT_THEME]))
    ov = {k: clean_hex((overrides or {}).get(k, "")) for k in OVERRIDE_KEYS}
    dark = p["dark"]

    if ov["bg"]:
        b = ov["bg"]
        dark = is_dark(b)
        if dark:
            p.update(VOID=b, VOID_PANEL=mix(b, "#FFFFFF", .04), VOID_RAISED=mix(b, "#FFFFFF", .08),
                     VOID_LINE=mix(b, "#FFFFFF", .18), VOID_HOVER=mix(b, "#FFFFFF", .12), ROW_ALT=mix(b, "#FFFFFF", .06),
                     DISABLED_FG=mix(b, "#FFFFFF", .32))
        else:
            p.update(VOID=b, VOID_PANEL=mix(b, "#FFFFFF", .6), VOID_RAISED=mix(b, "#000000", .04),
                     VOID_LINE=mix(b, "#000000", .16), VOID_HOVER=mix(b, "#000000", .08), ROW_ALT=mix(b, "#FFFFFF", .4),
                     DISABLED_FG=mix(b, "#000000", .4))
        # keep text readable on the new background unless the user also chose a text colour
        if not ov["text"] and contrast(p["TEXT"], b) < 7:
            p["TEXT"] = "#E8F2ED" if dark else "#12261E"
            p["TEXT_MUTED"] = mix(p["TEXT"], b, .38)
    if ov["text"]:
        t = ov["text"]
        p.update(TEXT=t, TEXT_MUTED=mix(t, p["VOID"], .36), ICE=t)
    if ov["accent"]:
        a = ov["accent"]
        p.update(TEAL=a, CYAN=mix(a, "#FFFFFF", .25) if dark else mix(a, "#000000", .2),
                 TEAL_DIM=mix(a, p["VOID"], .62) if dark else mix(a, "#FFFFFF", .75),
                 PILL_OK_BG=mix(a, p["VOID"], .85))
        if contrast(p["ICE"], p["TEAL_DIM"]) < 4.5:
            p["ICE"] = best_on(p["TEAL_DIM"])
    if ov["action"]:
        g = ov["action"]
        p.update(GOLD=g, GOLD_HOVER=mix(g, "#FFFFFF", .15), TEXT_ON_GOLD=best_on(g))
    p["dark"] = dark
    return p


def contrast_issues(p: dict) -> list[str]:
    """Human-readable readability problems for a palette (used by Settings and tests)."""
    checks = [("Text on background", p["TEXT"], p["VOID"], 4.5), ("Text on panels", p["TEXT"], p["VOID_PANEL"], 4.5),
              ("Muted text on panels", p["TEXT_MUTED"], p["VOID_PANEL"], 3.5),
              ("Selection text", p["ICE"], p["TEAL_DIM"], 4.5), ("Button text", p["TEXT_ON_GOLD"], p["GOLD"], 4.5)]
    return [f"{name}: contrast {contrast(fg, bg):.1f}:1 (wanted {need}:1)" for name, fg, bg, need in checks
            if contrast(fg, bg) < need]


# ---------------------------------------------------------------- active palette (module globals)
_active: dict = {}


def apply(theme: str = DEFAULT_THEME, overrides: dict | None = None) -> dict:
    """Make a palette the active one. Widgets read T.VOID etc. when they are built, so rebuild the UI after."""
    pal = build_palette(theme, overrides)
    _active.clear()
    _active.update(pal)
    g = globals()
    for k in TOKENS:
        g[k] = pal[k]
    g["OK"], g["WARN"] = pal["TEAL"], pal["AMBER"]
    g["PALETTE"] = dict(pal)
    return pal


def active() -> dict:
    return dict(_active)


apply(DEFAULT_THEME)
