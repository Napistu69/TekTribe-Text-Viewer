"""Optional Windows 11 Mica backdrop. Off by default; the painted glass is the standard look.

Mica is a Windows 11 system material (build 22000+). On anything else, or if the call fails, supported() is
False / apply() returns False and the window keeps the painted glass. Pure ctypes, no extra dependency."""
from __future__ import annotations

import sys

WIN11_BUILD = 22000
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_SYSTEMBACKDROP_TYPE = 38
DWMSBT_NONE, DWMSBT_MAINWINDOW = 1, 2


def windows_build() -> int:
    if sys.platform != "win32":
        return 0
    try:
        return int(sys.getwindowsversion().build)
    except (AttributeError, ValueError):
        return 0


def supported(build: int | None = None) -> bool:
    return (windows_build() if build is None else build) >= WIN11_BUILD


def apply(hwnd: int, on: bool = True) -> bool:
    """Ask Windows to draw Mica behind the window. Returns True only if Windows accepted it."""
    if not supported() or not hwnd:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        dwm = ctypes.windll.dwmapi

        class MARGINS(ctypes.Structure):
            _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int), ("t", ctypes.c_int), ("b", ctypes.c_int)]

        h = wintypes.HWND(int(hwnd))
        dark = ctypes.c_int(1)
        dwm.DwmSetWindowAttribute(h, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(dark), ctypes.sizeof(dark))
        m = MARGINS(-1, -1, -1, -1) if on else MARGINS(0, 0, 0, 0)
        dwm.DwmExtendFrameIntoClientArea(h, ctypes.byref(m))
        kind = ctypes.c_int(DWMSBT_MAINWINDOW if on else DWMSBT_NONE)
        hr = dwm.DwmSetWindowAttribute(h, DWMWA_SYSTEMBACKDROP_TYPE, ctypes.byref(kind), ctypes.sizeof(kind))
        return hr == 0
    except Exception:  # noqa: BLE001 - any failure means: keep the painted glass
        return False
