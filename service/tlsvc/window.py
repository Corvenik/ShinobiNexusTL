"""Optional: let the player resize the game window (the game itself doesn't allow it).

While a session runs and the option is on:
  - the game window gets a resizable border (put back if the game removes it);
  - when the player finishes dragging, the size is fitted to the game's own aspect ratio and the game
    is asked to render at that size, through its own resolution call (the hook calls
    UnityEngine.Screen.SetResolution on the game's main thread), so the picture and the interface
    are drawn at the new size instead of being stretched.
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

GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_THICKFRAME = 0x00040000
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x1, 0x2, 0x4, 0x10, 0x20
VK_LBUTTON = 0x01
MIN_W = 640
SETTLE = 0.35      # seconds the size must stay the same (mouse released) before it's applied


def make_resizable(hwnd, client):
    """Add the resizable border, growing the window by that border so the game's own area keeps
    exactly its size (the game doesn't re-render for a frame change)."""
    style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE) | WS_THICKFRAME
    exstyle = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongPtrW(hwnd, GWL_STYLE, style)
    r = wt.RECT(0, 0, client[0], client[1])
    if user32.AdjustWindowRectExForDpi(ctypes.byref(r), style & 0xFFFFFFFF, False, exstyle & 0xFFFFFFFF,
                                       user32.GetDpiForWindow(hwnd) or 96):
        user32.SetWindowPos(hwnd, None, 0, 0, r.right - r.left, r.bottom - r.top,
                            SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
    else:
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE |
                            SWP_FRAMECHANGED)


def fitted(size, before, aspect):
    """The client size for a window dragged from `before` to `size`, keeping the aspect ratio:
    the side the player changed most decides."""
    w, h = size
    if before is not None and abs(h - before[1]) > abs(w - before[0]):
        w = round(h * aspect)
    w = max(MIN_W, w)
    return w, round(w / aspect)


class Resizer:
    def __init__(self, pid, post, emit):
        self.pid, self.post, self.emit = pid, post, emit
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="window-resize", daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _run(self):
        from .ocr.capture import client_rect, find_game_window
        hwnd, aspect, applied, seen, since, asked_for = None, None, None, None, 0.0, None
        while not self._stop.wait(0.2):
            try:
                if not hwnd or client_rect(hwnd) is None:
                    hwnd = find_game_window(self.pid)
                    if not hwnd:
                        continue
                rect = client_rect(hwnd)
                if rect is None:
                    continue
                size = rect[2:]
                if not user32.GetWindowLongPtrW(hwnd, GWL_STYLE) & WS_THICKFRAME:   # the game's fixed border
                    make_resizable(hwnd, size)
                    if aspect is None:
                        aspect = size[0] / size[1]
                        self.emit("log", f"Game window can be resized (keeps its {size[0]}x{size[1]} shape)")
                    applied = seen = size                 # the game's area is unchanged: not a resize
                    since = time.monotonic()
                    continue
                if aspect is None:                        # it was resizable already
                    aspect, applied = size[0] / size[1], size
                if size != seen:
                    seen, since = size, time.monotonic()
                    continue
                if size in (applied, asked_for) or time.monotonic() - since < SETTLE or \
                        user32.GetAsyncKeyState(VK_LBUTTON) < 0:
                    continue
                target = fitted(size, applied, aspect)
                asked_for, applied = size, target         # the game resizes its window to this itself
                self.post({"type": "resolution", "width": target[0], "height": target[1]})
            except Exception as e:     # never let window handling disturb the session
                self.emit("log", f"window resize: {type(e).__name__}: {e}")
                self._stop.wait(2.0)
