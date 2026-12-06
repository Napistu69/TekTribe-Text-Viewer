"""One place for HiDPI / 4K scaling.

Everything that has a size in pixels goes through px(). Fonts are in points, so Tk's own scaling is set
to match: px-per-point = 96 * factor / 72. One number (the factor) therefore drives fonts and pixel sizes.

Order of events at startup (see gui.main): make the process DPI aware -> create Tk -> detect -> set factor.
"""
from __future__ import annotations

import os

MIN_FACTOR, MAX_FACTOR = 0.75, 2.0
UI_SCALE_MAX = 200
UI_SCALE_CHOICES = (100, 125, 150, 175, 200)   # percent; 0 means Auto

_factor = 1.0
AWARENESS = "unknown"   # what make_dpi_aware() managed to set; shown in About


def set_factor(f: float) -> None:
    global _factor
    _factor = min(MAX_FACTOR, max(MIN_FACTOR, float(f)))


def factor() -> float:
    return _factor


def px(n: float) -> int:
    """Scale a design pixel size (authored at 100%). Never collapses a non-zero size to 0."""
    if not n:
        return 0
    v = int(round(n * _factor))
    return v if v else (1 if n > 0 else -1)


def hair() -> int:
    """Hairline border width: 1 px at normal sizes, 2 px once the UI is scaled up a lot."""
    return 1 if _factor < 1.6 else 2


def make_dpi_aware() -> str:
    """Per-monitor DPI awareness on Windows. Must run before Tk() exists. Returns what worked."""
    global AWARENESS
    AWARENESS = _make_dpi_aware()
    return AWARENESS


def _make_dpi_aware() -> str:
    if os.name != "nt":
        return "not-windows"
    import ctypes
    try:  # Windows 10 1703+: per-monitor v2 is the crispest
        ctx = ctypes.c_void_p(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctx):
            return "per-monitor-v2"
    except Exception:
        pass
    try:  # Windows 8.1+: 2 = PROCESS_PER_MONITOR_DPI_AWARE (what the spec asks for)
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
            return "per-monitor"
    except Exception:
        pass
    try:  # Vista+ fallback: system DPI aware
        ctypes.windll.user32.SetProcessDPIAware()
        return "system"
    except Exception:
        return "none"


def detect_dpi(root) -> float:
    """The real DPI of the monitor the window is on (not Tk's guess)."""
    if os.name == "nt":
        import ctypes
        user32 = ctypes.windll.user32
        try:
            hwnd = int(root.wm_frame(), 16)
        except Exception:
            hwnd = root.winfo_id()
        try:
            dpi = user32.GetDpiForWindow(hwnd)
            if dpi:
                return float(dpi)
        except Exception:
            pass
        try:
            dpi = user32.GetDpiForSystem()
            if dpi:
                return float(dpi)
        except Exception:
            pass
        try:
            pct = ctypes.windll.shcore.GetScaleFactorForDevice(0)   # 100, 125, 150 ...
            if pct:
                return pct * 96 / 100.0
        except Exception:
            pass
    return float(root.winfo_fpixels("1i"))


def auto_factor(root) -> float:
    """Windows' own scale, with one safeguard: a 3000+ px wide screen left at 100% is almost always a
    4K monitor that is too small to read, so Auto starts at 150% there. Settings -> UI scale overrides."""
    f = detect_dpi(root) / 96.0
    if root.winfo_screenwidth() >= 3000 and f < 1.5:
        f = 1.5
    f = min(f, MAX_FACTOR)      # Auto never exceeds 200%
    return round(f * 20) / 20   # nearest 5%


def resolve(root, percent: int) -> float:
    """percent == 0 -> Auto, else an explicit 100..200 override."""
    return auto_factor(root) if not percent else percent / 100.0


def apply_to_tk(root, f: float) -> None:
    set_factor(f)
    root.tk.call("tk", "scaling", 96.0 * _factor / 72.0)


def work_area(win=None) -> tuple[int, int, int, int]:
    """Visible desktop (screen minus the taskbar or dock): (x, y, width, height) in pixels.

    On Windows this is the work area of the monitor the window is on (GetMonitorInfo), falling
    back to SystemParametersInfo(SPI_GETWORKAREA). Elsewhere, or if those calls fail, it is the
    full screen of `win`.
    """
    if os.name == "nt":
        area = _windows_work_area(win)
        if area is not None:
            return area
    if win is not None:
        try:
            return (0, 0, int(win.winfo_screenwidth()), int(win.winfo_screenheight()))
        except Exception:
            pass
    return (0, 0, 1920, 1080)


def _windows_work_area(win) -> tuple[int, int, int, int] | None:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32

    class RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                    ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT), ("rcWork", RECT),
                    ("dwFlags", wintypes.DWORD)]

    if win is not None:
        try:
            hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
            hmon = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                r = info.rcWork
                return (r.left, r.top, r.right - r.left, r.bottom - r.top)
        except Exception:
            pass
    try:
        r = RECT()
        if user32.SystemParametersInfoW(48, 0, ctypes.byref(r), 0):  # SPI_GETWORKAREA
            return (r.left, r.top, r.right - r.left, r.bottom - r.top)
    except Exception:
        pass
    return None


def _toplevel_hwnd(win):
    """The decorated top-level HWND for a Tk window, or None when not on Windows."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = int(win.winfo_id())
        root = user32.GetAncestor(hwnd, 2)  # GA_ROOT
        return root or user32.GetParent(hwnd) or hwnd
    except Exception:
        return None


def frame_rect(win) -> tuple[int, int, int, int]:
    """Visible outer frame (title bar and borders included) in screen pixels: (left, top, right, bottom).

    On Windows this is the DWM extended frame of the top-level HWND (the visible chrome, not the
    invisible resize margins). Elsewhere, and as a check, it is inferred from the client origin
    (winfo_rootx/rooty) and the geometry origin (winfo_x/winfo_y).
    """
    win.update_idletasks()
    try:
        cx, cy = int(win.winfo_rootx()), int(win.winfo_rooty())
        cw, ch = max(1, int(win.winfo_width())), max(1, int(win.winfo_height()))
    except Exception:
        return (0, 0, 0, 0)
    try:
        gx, gy = int(win.winfo_x()), int(win.winfo_y())
    except Exception:
        gx, gy = cx, cy

    native = None
    try:
        mapped = bool(win.winfo_ismapped())
    except Exception:
        mapped = False
    if mapped:
        native = _windows_visible_frame(win)
    # Geometry origin sits at or above/left of the client when it describes the frame.
    fx, fy = min(cx, gx), min(cy, gy)
    left = max(0, cx - fx)
    top = max(0, cy - fy)
    right = left
    bottom = left
    inferred = (fx, fy, cx + cw + right, cy + ch + bottom)
    if native is None:
        return inferred
    nx1, ny1, nx2, ny2 = native
    # Never under-count: take the union so a missed caption or border still eats into the budget.
    return (min(nx1, inferred[0]), min(ny1, inferred[1]), max(nx2, inferred[2]), max(ny2, inferred[3]))


def _windows_visible_frame(win) -> tuple[int, int, int, int] | None:
    hwnd = _toplevel_hwnd(win)
    if not hwnd:
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class RECT(ctypes.Structure):
            _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                        ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

        r = RECT()
        # DWMWA_EXTENDED_FRAME_BOUNDS = 9: the visible frame, excluding the invisible resize border.
        try:
            if ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)) == 0:
                if r.right > r.left and r.bottom > r.top:
                    return (int(r.left), int(r.top), int(r.right), int(r.bottom))
        except Exception:
            pass
        if ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return (int(r.left), int(r.top), int(r.right), int(r.bottom))
    except Exception:
        return None
    return None


def _typical_decoration() -> tuple[int, int]:
    """Reserve a caption and border when the window is not yet mapped (decoration would measure 0)."""
    if os.name == "nt":
        try:
            import ctypes
            user32 = ctypes.windll.user32
            # SM_CXSIZEFRAME=32, SM_CYSIZEFRAME=33, SM_CYCAPTION=4, SM_CXPADDEDBORDER=92
            pad = 0
            try:
                pad = user32.GetSystemMetrics(92)
            except Exception:
                pad = 0
            frame_x = (user32.GetSystemMetrics(32) or user32.GetSystemMetrics(5)) + pad
            frame_y = (user32.GetSystemMetrics(33) or user32.GetSystemMetrics(6)) + pad
            caption = user32.GetSystemMetrics(4)
            return (max(0, frame_x * 2), max(0, caption + frame_y * 2))
        except Exception:
            return (16, 40)
    return (0, 0)


def decoration(win) -> tuple[int, int]:
    """(extra width, extra height) added by the window frame and title bar around the client."""
    # An unmapped (withdrawn) HWND on Windows often reports a stale or nonsense DWM frame
    # that is much larger than the real caption; using it would clamp the window to 80px.
    try:
        if not win.winfo_ismapped():
            return _typical_decoration()
    except Exception:
        return _typical_decoration() if os.name == "nt" else (0, 0)
    win.update_idletasks()
    try:
        cw, ch = max(1, int(win.winfo_width())), max(1, int(win.winfo_height()))
    except Exception:
        return _typical_decoration() if os.name == "nt" else (0, 0)
    fx, fy, fr, fb = frame_rect(win)
    dw, dh = max(0, (fr - fx) - cw), max(0, (fb - fy) - ch)
    if (dw, dh) == (0, 0):
        return _typical_decoration() if os.name == "nt" else (0, 0)
    return (dw, dh)


def _drop_minsize(win, w: int, h: int) -> None:
    """Lower minsize so Tk will honour a shrink into the work area."""
    try:
        cur_w, cur_h = win.minsize()
        win.minsize(min(cur_w or w, w), min(cur_h or h, h))
    except Exception:
        try:
            win.minsize(w, h)
        except Exception:
            pass


def clamp_window(win, width=None, height=None, x=None, y=None, grow: bool = True,
                 min_width: int = 0, min_height: int = 0) -> tuple[int, int, int, int]:
    """Fit a toplevel into the work area. The full outer frame stays on-screen and reachable.

    Client width/height are shrunk so that title bar and borders also fit. If grow is False the
    window is never made larger than it already is, except to honour min_width/min_height (enough
    room for a pinned footer). It never exceeds the work area. Several measure-and-correct passes
    run so a guessed decoration or a first-map WM adjust is absorbed.
    """
    win.update_idletasks()
    wx, wy, ww, wh = work_area(win)

    def _size(cur, req, given):
        if given is not None:
            return given
        return cur if cur > 1 else req

    client_w = _size(win.winfo_width(), win.winfo_reqwidth(), width)
    client_h = _size(win.winfo_height(), win.winfo_reqheight(), height)
    if not grow and win.winfo_width() > 1 and win.winfo_height() > 1:
        client_w = min(client_w, win.winfo_width())
        client_h = min(client_h, win.winfo_height())
    client_w = max(80, int(client_w), int(min_width or 0))
    client_h = max(80, int(client_h), int(min_height or 0))

    # Preferred frame position (screen coords). Default: keep the current frame, or the given x/y
    # treated as a frame top-left when the caller passes one.
    fx, fy, fr, fb = frame_rect(win)
    if x is not None:
        fx = int(x)
    if y is not None:
        fy = int(y)

    last = None
    for _ in range(5):
        deco_w, deco_h = decoration(win)
        max_w, max_h = max(80, ww - deco_w), max(80, wh - deco_h)
        w = min(max(80, client_w), max_w)
        h = min(max(80, client_h), max_h)
        # Frame size we expect for this client
        frame_w, frame_h = w + deco_w, h + deco_h
        if frame_w > ww:
            w = max(80, w - (frame_w - ww))
            frame_w = w + deco_w
        if frame_h > wh:
            h = max(80, h - (frame_h - wh))
            frame_h = h + deco_h
        # Position the frame inside the work area.
        px_ = min(max(wx, fx), wx + ww - frame_w)
        py_ = min(max(wy, fy), wy + wh - frame_h)
        # Convert frame origin to a Tk geometry origin: +x+y is the current winfo_x/y, which may
        # be the frame or the client. Offset by (geometry origin - measured frame origin).
        try:
            gx, gy = int(win.winfo_x()), int(win.winfo_y())
        except Exception:
            gx, gy = fx, fy
        cur_fx, cur_fy, _, _ = frame_rect(win)
        geo_x = px_ + (gx - cur_fx)
        geo_y = py_ + (gy - cur_fy)
        _drop_minsize(win, max(w, int(min_width or 0), 80), max(h, int(min_height or 0), 80))
        try:
            win.maxsize(max_w, max_h)
        except Exception:
            pass
        win.geometry(f"{w}x{h}+{geo_x}+{geo_y}")
        win._tektribe_desired = (w, h, geo_x, geo_y)
        win._tektribe_min = (int(min_width or 0), int(min_height or 0))
        win.update_idletasks()
        mfx, mfy, mfr, mfb = frame_rect(win)
        last = (win.winfo_width(), win.winfo_height(), win.winfo_rootx(), win.winfo_rooty())
        # Tight to the work area, no slack in the clamp itself (the test allows 2 px of rounding).
        if mfx >= wx and mfy >= wy and mfr <= wx + ww and mfb <= wy + wh:
            return last
        # Next pass uses the real measured overflow.
        if mfx < wx:
            fx = mfx + (wx - mfx)
        else:
            fx = mfx
        if mfy < wy:
            fy = mfy + (wy - mfy)
        else:
            fy = mfy
        if mfr > wx + ww:
            client_w = max(80, win.winfo_width() - (mfr - (wx + ww)))
        else:
            client_w = win.winfo_width()
        if mfb > wy + wh:
            client_h = max(80, win.winfo_height() - (mfb - (wy + wh)))
        else:
            client_h = win.winfo_height()
    return last or (win.winfo_width(), win.winfo_height(), win.winfo_rootx(), win.winfo_rooty())


def fit_window(win, parent=None, grow: bool = True) -> tuple[int, int, int, int]:
    """Size a dialog to its content, clamp it to the work area, and centre it over parent if given."""
    win.update_idletasks()
    w, h = win.winfo_reqwidth(), win.winfo_reqheight()
    wx, wy, ww, wh = work_area(win)
    deco_w, deco_h = decoration(win)
    w, h = min(w, max(80, ww - deco_w)), min(h, max(80, wh - deco_h))
    if parent is not None:
        try:
            x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
            y = parent.winfo_rooty() + (parent.winfo_height() - h) // 3
        except Exception:
            x, y = wx + (ww - w) // 2, wy + (wh - h) // 3
    else:
        x, y = wx + (ww - w) // 2, wy + (wh - h) // 3
    return clamp_window(win, width=w, height=h, x=x, y=y, grow=grow)


def clamp_when_mapped(win) -> None:
    """Re-clamp once the window is shown, then again on idle, so the real title bar is counted."""

    def _run(_from_idle=False):
        if _from_idle:
            if getattr(win, "_tektribe_clamped_idle", False):
                return
            win._tektribe_clamped_idle = True
        else:
            if getattr(win, "_tektribe_clamped_on_map", False):
                return
            win._tektribe_clamped_on_map = True
        try:
            if not win.winfo_exists():
                return
            min_w, min_h = getattr(win, "_tektribe_min", (0, 0))
            desired = getattr(win, "_tektribe_desired", None)
            # A withdrawn window often keeps the 200x200 Tk default; re-apply the size we asked for.
            if desired and not getattr(win, "_tektribe_applied_desired", False):
                win._tektribe_applied_desired = True
                dw, dh, dx, dy = desired
                clamp_window(win, width=dw, height=dh, x=dx, y=dy, grow=True,
                             min_width=min_w, min_height=min_h)
            else:
                clamp_window(win, grow=False, min_width=min_w, min_height=min_h)
        except Exception:
            return

    def _on_map(event):
        if event.widget is not win:
            return
        _run(False)
        try:
            win.after_idle(lambda: _run(True))
        except Exception:
            pass

    win.bind("<Map>", _on_map, add="+")
