"""Optional: let the player resize, maximize and full-screen the game window (the game itself allows
none of it).

While a session runs and the option is on:
  - the game window gets a resizable border and a maximize button (put back if the game removes them);
  - when the player finishes dragging, the size is fitted to the game's own aspect ratio and the game
    is asked to render at that size, through its own resolution call (the hook calls
    UnityEngine.Screen.SetResolution on the game's main thread), so the picture and the interface
    are drawn at the new size instead of being stretched;
  - maximizing is Windows' own (the button, a double-click on the title bar, Win+Up, a snap to the top
    edge; restoring the same ways): the game renders at the maximized window's size (it's a phone
    game: it lays itself out for wider screens), and back at the restored size;
  - F11, while the game is the window in front, makes it a borderless window over the whole monitor,
    and back. The game stays a window: the engine's own full screen minimizes itself whenever the
    player switches to another window (Alt+Tab), this one stays on screen.
The engine centres its window on the monitor when it changes resolution: the window is kept where
Windows (or the player) put it.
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


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", wt.UINT), ("flags", wt.UINT), ("showCmd", wt.UINT), ("ptMinPosition", wt.POINT),
                ("ptMaxPosition", wt.POINT), ("rcNormalPosition", wt.RECT)]


user32.GetWindowPlacement.argtypes = [wt.HWND, ctypes.POINTER(WINDOWPLACEMENT)]
user32.GetWindowPlacement.restype = wt.BOOL
user32.SetWindowPlacement.argtypes = [wt.HWND, ctypes.POINTER(WINDOWPLACEMENT)]
user32.SetWindowPlacement.restype = wt.BOOL
user32.IsIconic.argtypes = [wt.HWND]
user32.IsIconic.restype = wt.BOOL

GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_THICKFRAME, WS_MAXIMIZEBOX, WS_CAPTION = 0x00040000, 0x00010000, 0x00C00000
WS_SYSMENU, WS_MINIMIZEBOX = 0x00080000, 0x00020000
FRAME = WS_CAPTION | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX   # off in our full screen
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x1, 0x2, 0x4, 0x10, 0x20
SW_RESTORE, SW_SHOWMAXIMIZED = 9, 3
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


def shape(size):
    """The game's aspect ratio, from the size it starts at: its own 16:9 (1280x720, sometimes a pixel
    off), unless that size isn't near it (it reopened at a remembered maximized size): then 16:9."""
    a = size[0] / size[1]
    return a if abs(a / (16 / 9) - 1) < 0.02 else 16 / 9


def fit_in(work, frame, aspect):
    """The largest game area of this shape whose window fits the work area, and where that window
    goes (centred): for a game that starts bigger than the screen (it remembers the size it closed
    at, maximized or full screen)."""
    wx, wy, ww, wh = work
    fw, fh = frame
    w = max(MIN_W, min(ww - fw, int((wh - fh) * aspect)))
    h = round(w / aspect)
    if h + fh > wh and w > MIN_W:      # rounding pushed it a pixel over
        w -= 1
        h = round(w / aspect)
    return (w, h), (wx + (ww - w - fw) // 2, wy + max(0, (wh - h - fh) // 2))


def covers(rect, work):
    """Whether a window rect covers the whole work area: how Windows maximizes (the border hangs
    over the edges). The engine's centring of a maximized window doesn't."""
    x, y, w, h = rect
    wx, wy, ww, wh = work
    return x <= wx and y <= wy and x + w >= wx + ww and y + h >= wy + wh


def window_rect(hwnd):
    """(x, y, w, h) of the whole window; None if unknown."""
    r = wt.RECT()
    return _rect(r) if user32.GetWindowRect(hwnd, ctypes.byref(r)) else None


def placement(hwnd):
    """Windows' record of the window: shown normal or maximized, and its normal (restored) rect."""
    wp = WINDOWPLACEMENT()
    wp.length = ctypes.sizeof(WINDOWPLACEMENT)
    return wp if user32.GetWindowPlacement(hwnd, ctypes.byref(wp)) else None


class Resizer:
    def __init__(self, pid, post, emit):
        self.pid, self.post, self.emit = pid, post, emit
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="window-resize", daemon=True)
        self._max = None          # (window rect, size drawn at) while Windows has it maximized
        self._borderless = None   # (style, placement) while in our full screen
        self._place = None        # (size, (x, y), until): where the window goes once the game draws at size

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _resolution(self, size):
        self.post({"type": "resolution", "width": size[0], "height": size[1], "mode": "windowed"})

    def _keep_here(self, hwnd, size):
        """The game is about to redraw at `size`: keep the window where it is (the engine would centre it)."""
        r = window_rect(hwnd)
        if r is not None:
            self._place = (size, r[:2], time.monotonic() + SWITCH + 1.0)

    def _keep_place(self, hwnd, size, now):
        """Undo the engine's centring, once (the hook stops it; this is the fallback). Where the
        window is, is the player's: while the game hasn't drawn at the new size yet, or the mouse
        button is down (they're moving it), the place followed is theirs; only a jump on its own as
        the game redraws is put back."""
        want, (x, y), until = self._place
        r = window_rect(hwnd)
        if now > until or r is None:
            self._place = None
        elif size != want or user32.GetAsyncKeyState(VK_LBUTTON) < 0:
            self._place = (want, r[:2], until)
        elif r[:2] != (x, y):
            user32.SetWindowPos(hwnd, None, x, y, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
            self._place = None

    def _enter_full_screen(self, hwnd, screen):
        """A borderless window over the whole monitor. Not the engine's full screen, which minimizes
        itself when the player switches to another window."""
        wp = placement(hwnd)
        if user32.IsZoomed(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
        self._borderless, self._max, self._place = (style, wp), None, None
        user32.SetWindowLongPtrW(hwnd, GWL_STYLE, style & ~FRAME)
        x, y, w, h = screen
        user32.SetWindowPos(hwnd, None, x, y, w, h, SWP_NOZORDER | SWP_FRAMECHANGED)
        self._resolution((w, h))
        self.emit("log", f"Game full screen ({w}x{h}, borderless: it stays when you switch windows); "
                         f"F11 again for the window")
        return w, h

    def _keep_full_screen(self, hwnd, screen):
        style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
        if style & FRAME or window_rect(hwnd) != tuple(screen):
            user32.SetWindowLongPtrW(hwnd, GWL_STYLE, style & ~FRAME)
            x, y, w, h = screen
            user32.SetWindowPos(hwnd, None, x, y, w, h, SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)

    def _leave_full_screen(self, hwnd, client_rect):
        """Back to the window it was: its border, size and place, maximized or not."""
        style, wp = self._borderless
        self._borderless = None
        user32.SetWindowLongPtrW(hwnd, GWL_STYLE, style)
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
        if wp is not None:
            user32.SetWindowPlacement(hwnd, ctypes.byref(wp))
        rect = client_rect(hwnd)
        size = rect[2:] if rect else None
        if size:
            self._resolution(size)
            if user32.IsZoomed(hwnd):
                self._max = (window_rect(hwnd), size)
            else:
                self._keep_here(hwnd, size)
            self.emit("log", f"Game back in a window ({size[0]}x{size[1]})")
        return size

    def _keep_maximized(self, hwnd, zoomed, size):
        """While Windows has it maximized: kept where Windows put it (the hook stops the engine from
        un-maximizing or moving it; this is the fallback), and followed when Windows itself moves it,
        still maximized, to another monitor (Win+Shift+arrow): drawn at the size it has there.
        None once it isn't maximized (the player restored it), else the size the game draws at."""
        if not zoomed:
            return None
        rect, drawn = self._max
        now_rect = window_rect(hwnd)
        if rect is None or now_rect is None or now_rect == rect:
            return drawn
        mon = monitor(hwnd)
        if mon is not None and covers(now_rect, mon[1]):       # Windows' maximize, on another monitor
            self._max = (now_rect, size)
            if size != drawn:
                self._resolution(size)
                self.emit("log", f"Game window maximized ({size[0]}x{size[1]})")
            return size
        user32.SetWindowPos(hwnd, None, *rect, SWP_NOZORDER | SWP_NOACTIVATE)   # the engine moved it
        return drawn

    def _run(self):
        from .ocr.capture import client_rect, find_game_window
        hwnd, aspect, applied, seen, since, asked_for = None, None, None, None, 0.0, None
        f11_down, hold, told = False, 0.0, None
        while not self._stop.wait(0.05):
            try:
                f11 = user32.GetAsyncKeyState(VK_F11) < 0
                pressed, f11_down = f11 and not f11_down, f11
                if not hwnd or client_rect(hwnd) is None:
                    hwnd = find_game_window(self.pid)
                    if not hwnd:
                        continue
                    if hwnd != told:                      # the hook keeps this window maximized
                        self.post({"type": "window", "hwnd": int(hwnd)})
                        told = hwnd
                if user32.IsIconic(hwnd):                 # minimized: nothing to do until it's back
                    continue
                rect = client_rect(hwnd)
                if rect is None:
                    continue
                size, now = rect[2:], time.monotonic()
                if self._place is not None:
                    self._keep_place(hwnd, size, now)
                mon = monitor(hwnd)
                screen = mon[0] if mon else None
                if pressed and aspect is not None and screen is not None and user32.GetForegroundWindow() == hwnd:
                    if self._borderless is not None:
                        back = self._leave_full_screen(hwnd, client_rect)
                    elif full_screen(hwnd, screen):       # the engine's own full screen (Alt+Enter)
                        back = (screen[2] * 2 // 3, screen[3] * 2 // 3)
                        self._resolution(back)
                    else:
                        back = self._enter_full_screen(hwnd, screen)
                    if back:
                        applied = asked_for = back
                    seen, since, hold = size, now, now + SWITCH
                    continue
                if self._borderless is not None:
                    if screen is not None:
                        self._keep_full_screen(hwnd, screen)
                    seen, since = size, now
                    continue
                zoomed = user32.IsZoomed(hwnd)
                if self._max is not None:
                    drawn = self._keep_maximized(hwnd, zoomed, size)
                    if drawn is not None:
                        applied = asked_for = drawn
                        seen, since = size, now
                        continue
                    self._max = None                      # restored: handled below like a finished resize,
                    seen, since = size, now - SETTLE      # at once (the engine would grow it back meanwhile)
                if now < hold or full_screen(hwnd, screen):   # switching, or the engine's own full screen
                    seen, since = size, now
                    continue
                style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
                if not style & WS_THICKFRAME or not style & WS_MAXIMIZEBOX:   # the game's fixed border
                    make_resizable(hwnd, size)
                    applied = seen = size                 # the game's area is unchanged: not a resize
                    since = now
                    if aspect is None:
                        aspect = shape(size)
                        self.emit("log", f"Game window can be resized and maximized, F11 for full screen "
                                         f"(keeps its {size[0]}x{size[1]} shape when dragged)")
                        r, work = window_rect(hwnd), mon[1] if mon else None
                        if r and work and (r[2] > work[2] or r[3] > work[3]):   # it reopened too big
                            fw, fh = frame_size(hwnd)
                            target, (x, y) = fit_in(work, (fw, fh), aspect)
                            user32.SetWindowPos(hwnd, None, x, y, target[0] + fw, target[1] + fh,
                                                SWP_NOZORDER | SWP_NOACTIVATE)
                            self._place = (target, (x, y), now + SWITCH + 1.0)
                            self._resolution(target)
                            applied = asked_for = target
                            hold = now + SWITCH
                            self.emit("log", f"Game window fitted to the screen ({target[0]}x{target[1]})")
                    continue
                if aspect is None:                        # it was resizable already
                    aspect, applied = shape(size), size
                if zoomed:                                # maximized: the button, a double-click, Win+Up, a snap
                    self._max = (window_rect(hwnd), size)
                    applied = asked_for = size
                    self._resolution(size)
                    self.emit("log", f"Game window maximized ({size[0]}x{size[1]})")
                    seen, since = size, now
                    continue
                if size != seen:
                    seen, since = size, now
                    continue
                if size in (applied, asked_for) or now - since < SETTLE or user32.GetAsyncKeyState(VK_LBUTTON) < 0:
                    continue
                target = fitted(size, applied, aspect)
                asked_for, applied = size, target         # the game resizes its window to this itself
                self._keep_here(hwnd, target)
                self._resolution(target)
            except Exception as e:     # never let window handling disturb the session
                self.emit("log", f"window resize: {type(e).__name__}: {e}")
                self._stop.wait(2.0)
