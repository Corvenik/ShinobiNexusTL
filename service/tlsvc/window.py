"""Optional: let the player resize, maximize and full-screen the game window (the game itself allows
none of it).

While a session runs and the option is on:
  - the game window gets a resizable border and a maximize button (put back if the game removes them);
  - when the player finishes dragging, the size is fitted to the game's own aspect ratio and the game
    is asked to render at that size, through its own resolution call (the hook calls
    UnityEngine.Screen.SetResolution on the game's main thread), so the picture and the interface
    are drawn at the new size instead of being stretched;
  - maximizing (the button, or a double-click on the title bar) makes the window the largest size of
    that shape that fits the screen, centered; maximizing again puts back the size and place it had;
  - F11, while the game is the window in front, switches to the game engine's own borderless full
    screen (FullScreenMode.FullScreenWindow) at the monitor's resolution, and back to the window.
With the option off, nothing here runs and the window behaves as the game made it.
"""
import ctypes
import threading
import time
from ctypes import wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.SetWindowPos.restype = wt.BOOL
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetDpiForWindow.argtypes = [wt.HWND]
user32.GetDpiForWindow.restype = wt.UINT
user32.AdjustWindowRectExForDpi.argtypes = [ctypes.POINTER(wt.RECT), wt.DWORD, wt.BOOL, wt.DWORD, wt.UINT]
user32.AdjustWindowRectExForDpi.restype = wt.BOOL
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.GetWindowRect.restype = wt.BOOL
user32.IsZoomed.argtypes = [wt.HWND]
user32.IsZoomed.restype = wt.BOOL
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.ShowWindow.restype = wt.BOOL
user32.GetForegroundWindow.restype = wt.HWND
user32.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
user32.MonitorFromWindow.restype = wt.HMONITOR


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


user32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.POINTER(MONITORINFO)]
user32.GetMonitorInfoW.restype = wt.BOOL

GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_THICKFRAME, WS_MAXIMIZEBOX, WS_CAPTION = 0x00040000, 0x00010000, 0x00C00000
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x1, 0x2, 0x4, 0x10, 0x20
SW_RESTORE = 9
MONITOR_DEFAULTTONEAREST = 2
VK_LBUTTON, VK_F11 = 0x01, 0x7A
MIN_W = 640
SETTLE = 0.35      # seconds the size must stay the same (mouse released) before it's applied
SWITCH = 1.5       # seconds to leave the window alone while the game switches size or mode


def _rect(r):
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def frame_size(hwnd):
    """(width, height) the border and title bar add around the game's area."""
    style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE) & 0xFFFFFFFF
    exstyle = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF
    r = wt.RECT(0, 0, 0, 0)
    if user32.AdjustWindowRectExForDpi(ctypes.byref(r), style, False, exstyle, user32.GetDpiForWindow(hwnd) or 96):
        return r.right - r.left, r.bottom - r.top
    return 0, 0


def make_resizable(hwnd, client):
    """Add the resizable border and the maximize button, growing the window by that border so the
    game's own area keeps exactly its size (the game doesn't re-render for a frame change)."""
    style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE) | WS_THICKFRAME | WS_MAXIMIZEBOX
    user32.SetWindowLongPtrW(hwnd, GWL_STYLE, style)
    fw, fh = frame_size(hwnd)
    if fw or fh:
        user32.SetWindowPos(hwnd, None, 0, 0, client[0] + fw, client[1] + fh,
                            SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
    else:
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE |
                            SWP_FRAMECHANGED)


def monitor(hwnd):
    """(whole screen, work area) of the monitor the window is on, each (x, y, w, h); None if unknown."""
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    hmon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    if not hmon or not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        return None
    return _rect(mi.rcMonitor), _rect(mi.rcWork)


def full_screen(hwnd, screen):
    """Whether the window is a borderless window covering the whole monitor (the engine's full screen)."""
    r = wt.RECT()
    if screen is None or not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return False
    x, y, w, h = _rect(r)
    sx, sy, sw, sh = screen
    return not user32.GetWindowLongPtrW(hwnd, GWL_STYLE) & WS_CAPTION and \
        x <= sx and y <= sy and x + w >= sx + sw and y + h >= sy + sh


def fitted(size, before, aspect):
    """The client size for a window dragged from `before` to `size`, keeping the aspect ratio:
    the side the player changed most decides."""
    w, h = size
    if before is not None and abs(h - before[1]) > abs(w - before[0]):
        w = round(h * aspect)
    w = max(MIN_W, w)
    return w, round(w / aspect)


def largest(space, aspect):
    """The largest client size of this shape that fits in `space` (width, height)."""
    w = max(MIN_W, min(space[0], int(space[1] * aspect)))
    h = round(w / aspect)
    if h > space[1] and w > MIN_W:      # rounding pushed it a pixel over
        w = max(MIN_W, w - 1)
        h = round(w / aspect)
    return w, h


class Resizer:
    def __init__(self, pid, post, emit):
        self.pid, self.post, self.emit = pid, post, emit
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="window-resize", daemon=True)
        self._windowed = None     # the window's game-area size before full screen
        self._unmax = None        # (size, (x, y)) before maximizing

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _resolution(self, size, mode="windowed"):
        self.post({"type": "resolution", "width": size[0], "height": size[1], "mode": mode})

    def _toggle_full_screen(self, hwnd, size, screen):
        if full_screen(hwnd, screen):
            back = self._windowed or (screen[2] * 2 // 3, screen[3] * 2 // 3)
            self._resolution(back)
            self.emit("log", f"Game back in a window ({back[0]}x{back[1]})")
            return back
        self._windowed = size
        self._resolution(screen[2:], "fullscreen")
        self.emit("log", f"Game full screen ({screen[2]}x{screen[3]}); F11 again for the window")
        return None

    def _maximize(self, hwnd, applied, aspect):
        """The game-area size after a maximize click: the largest of the game's shape on this screen,
        or, if it's that size already, the size it had before. The window is placed for it here."""
        user32.ShowWindow(hwnd, SW_RESTORE)            # the game can't draw a maximized window: undo it
        mon = monitor(hwnd)
        r = wt.RECT()
        if mon is None or not user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return None
        fw, fh = frame_size(hwnd)
        work = mon[1]
        best = largest((work[2] - fw, work[3] - fh), aspect)
        if self._unmax is not None and abs(applied[0] - best[0]) <= 2:
            target, (x, y) = self._unmax
            self._unmax = None
        else:
            target = best
            self._unmax = (applied, (r.left, r.top))
            x = work[0] + (work[2] - target[0] - fw) // 2
            y = work[1] + (work[3] - target[1] - fh) // 2
        user32.SetWindowPos(hwnd, None, x, y, target[0] + fw, target[1] + fh, SWP_NOZORDER | SWP_NOACTIVATE)
        return target

    def _run(self):
        from .ocr.capture import client_rect, find_game_window
        hwnd, aspect, applied, seen, since, asked_for = None, None, None, None, 0.0, None
        f11_down, hold = False, 0.0
        while not self._stop.wait(0.05):
            try:
                f11 = user32.GetAsyncKeyState(VK_F11) < 0
                pressed, f11_down = f11 and not f11_down, f11
                if not hwnd or client_rect(hwnd) is None:
                    hwnd = find_game_window(self.pid)
                    if not hwnd:
                        continue
                rect = client_rect(hwnd)
                if rect is None:
                    continue
                size, now = rect[2:], time.monotonic()
                mon = monitor(hwnd)
                screen = mon[0] if mon else None
                if pressed and aspect is not None and screen is not None and user32.GetForegroundWindow() == hwnd:
                    back = self._toggle_full_screen(hwnd, size, screen)
                    if back is not None:
                        applied = asked_for = back
                    hold = now + SWITCH
                    continue
                if now < hold or full_screen(hwnd, screen):   # switching, or the engine's own full screen
                    seen, since = size, now
                    continue
                style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
                if not style & WS_THICKFRAME or not style & WS_MAXIMIZEBOX:   # the game's fixed border
                    make_resizable(hwnd, size)
                    if aspect is None:
                        aspect = size[0] / size[1]
                        self.emit("log", f"Game window can be resized and maximized, F11 for full screen "
                                         f"(keeps its {size[0]}x{size[1]} shape)")
                    applied = seen = size                 # the game's area is unchanged: not a resize
                    since = now
                    continue
                if aspect is None:                        # it was resizable already
                    aspect, applied = size[0] / size[1], size
                if user32.IsZoomed(hwnd):
                    target = self._maximize(hwnd, applied, aspect)
                    if target is not None:
                        applied = asked_for = target
                        self._resolution(target)
                    hold = now + SWITCH
                    continue
                if size != seen:
                    seen, since = size, now
                    continue
                if size in (applied, asked_for) or now - since < SETTLE or user32.GetAsyncKeyState(VK_LBUTTON) < 0:
                    continue
                target = fitted(size, applied, aspect)
                asked_for, applied = size, target         # the game resizes its window to this itself
                self._resolution(target)
            except Exception as e:     # never let window handling disturb the session
                self.emit("log", f"window resize: {type(e).__name__}: {e}")
                self._stop.wait(2.0)
