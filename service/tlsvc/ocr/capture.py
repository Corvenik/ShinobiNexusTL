"""The game window on screen: where it is, whether it is in front, and what it shows.

grab_window() asks the game window for its own picture (PrintWindow), so windows on top of it,
like the translation overlay, are never in it: the overlay stays visible in the player's own
screenshots and recordings. If a game gives a blank picture that way, grab() copies the screen area
instead, and the overlay is then excluded from screen capture (WDA_EXCLUDEFROMCAPTURE) so OCR never
reads its own English. All coordinates are physical pixels (the app is per-monitor DPI aware).
"""
import ctypes
from ctypes import wintypes as wt

import numpy as np

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
_ENUM = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
for name, args, res in (
        ("EnumWindows", [_ENUM, wt.LPARAM], wt.BOOL),
        ("GetWindowThreadProcessId", [wt.HWND, ctypes.POINTER(wt.DWORD)], wt.DWORD),
        ("IsWindowVisible", [wt.HWND], wt.BOOL),
        ("IsIconic", [wt.HWND], wt.BOOL),
        ("IsWindow", [wt.HWND], wt.BOOL),
        ("GetWindow", [wt.HWND, wt.UINT], wt.HWND),
        ("GetClientRect", [wt.HWND, ctypes.POINTER(wt.RECT)], wt.BOOL),
        ("ClientToScreen", [wt.HWND, ctypes.POINTER(wt.POINT)], wt.BOOL),
        ("GetForegroundWindow", [], wt.HWND),
        ("GetAncestor", [wt.HWND, wt.UINT], wt.HWND),
        ("GetDC", [wt.HWND], wt.HDC),
        ("ReleaseDC", [wt.HWND, wt.HDC], ctypes.c_int),
        ("PrintWindow", [wt.HWND, wt.HDC, wt.UINT], wt.BOOL),
        ("EnumChildWindows", [wt.HWND, _ENUM, wt.LPARAM], wt.BOOL),
        ("GetClassNameW", [wt.HWND, wt.LPWSTR, ctypes.c_int], ctypes.c_int),
        ("GetWindowRect", [wt.HWND, ctypes.POINTER(wt.RECT)], wt.BOOL)):
    fn = getattr(user32, name)
    fn.argtypes, fn.restype = args, res
for name, args, res in (
        ("CreateCompatibleDC", [wt.HDC], wt.HDC),
        ("CreateDIBSection", [wt.HDC, ctypes.c_void_p, wt.UINT, ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD], wt.HBITMAP),
        ("SelectObject", [wt.HDC, wt.HGDIOBJ], wt.HGDIOBJ),
        ("BitBlt", [wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HDC, ctypes.c_int, ctypes.c_int, wt.DWORD], wt.BOOL),
        ("DeleteObject", [wt.HGDIOBJ], wt.BOOL),
        ("DeleteDC", [wt.HDC], wt.BOOL)):
    fn = getattr(gdi32, name)
    fn.argtypes, fn.restype = args, res

GW_OWNER, GA_ROOTOWNER = 4, 3
SRCCOPY, CAPTUREBLT = 0x00CC0020, 0x40000000
PW_CLIENTONLY, PW_RENDERFULLCONTENT = 1, 2


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


def window_pid(hwnd) -> int:
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def find_game_window(pid: int):
    """The game's main window: its largest visible top-level window without an owner."""
    best, best_area = None, 0

    def visit(hwnd, _):
        nonlocal best, best_area
        if window_pid(hwnd) == pid and user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, GW_OWNER):
            r = wt.RECT()
            if user32.GetClientRect(hwnd, ctypes.byref(r)):
                area = (r.right - r.left) * (r.bottom - r.top)
                if area > best_area:
                    best, best_area = hwnd, area
        return True

    user32.EnumWindows(_ENUM(visit), 0)
    return best


def client_rect(hwnd):
    """(x, y, width, height) of the client area on screen, or None."""
    if not hwnd or not user32.IsWindow(hwnd) or user32.IsIconic(hwnd):
        return None
    r, origin = wt.RECT(), wt.POINT(0, 0)
    if not (user32.GetClientRect(hwnd, ctypes.byref(r)) and user32.ClientToScreen(hwnd, ctypes.byref(origin))):
        return None
    w, h = r.right - r.left, r.bottom - r.top
    return (origin.x, origin.y, w, h) if w > 40 and h > 40 else None


def browser_rects(hwnd):
    """Screen rectangles (x, y, w, h) of the game's own web browser (news, gacha rates) while it's
    shown: WebView2 puts a window of its own inside the game window. Those pages are translated in
    the page itself, so text in pictures stays out of them."""
    found = []

    def visit(child, _):
        cls = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(child, cls, 64)
        if cls.value.startswith("Chrome_WidgetWin") and user32.IsWindowVisible(child):
            r = wt.RECT()
            if user32.GetWindowRect(child, ctypes.byref(r)) and r.right - r.left > 40 and r.bottom - r.top > 40:
                found.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
        return True

    if hwnd:
        user32.EnumChildWindows(hwnd, _ENUM(visit), 0)
    return found


def game_in_front(pid: int) -> bool:
    """The foreground window is the game or one of its own windows (e.g. a news page)."""
    fg = user32.GetForegroundWindow()
    if not fg:
        return False
    if window_pid(fg) == pid:
        return True
    root = user32.GetAncestor(fg, GA_ROOTOWNER)
    return bool(root) and window_pid(root) == pid


def _capture(w, h, draw) -> np.ndarray:
    """BGRA pixels (HxWx4, uint8) of what draw(memory_dc) paints into a w x h bitmap."""
    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(screen)
    info = _BITMAPINFOHEADER(ctypes.sizeof(_BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = ctypes.c_void_p()
    bmp = gdi32.CreateDIBSection(screen, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
    try:
        if not bmp:
            raise OSError("could not allocate the capture bitmap")
        old = gdi32.SelectObject(mem, bmp)
        ok = draw(mem, screen)
        gdi32.SelectObject(mem, old)
        if not ok:
            raise OSError("capture failed")
        return np.ctypeslib.as_array(ctypes.cast(bits, ctypes.POINTER(ctypes.c_uint8)), shape=(h, w, 4)).copy()
    finally:
        if bmp:
            gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)


def grab(rect) -> np.ndarray:
    """BGRA pixels of a screen rectangle (everything visible there, minus capture-excluded windows)."""
    x, y, w, h = rect
    return _capture(w, h, lambda mem, screen: gdi32.BitBlt(mem, 0, 0, w, h, screen, x, y, SRCCOPY | CAPTUREBLT))


def grab_window(hwnd, rect):
    """BGRA pixels of the window's own client area, or None if it gives a blank picture."""
    _, _, w, h = rect
    try:
        frame = _capture(w, h, lambda mem, screen: user32.PrintWindow(hwnd, mem, PW_CLIENTONLY | PW_RENDERFULLCONTENT))
    except OSError:
        return None
    return frame if frame[::16, ::16, :3].max() > 12 else None
