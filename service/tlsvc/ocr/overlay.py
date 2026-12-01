"""The translation overlay on the game window: click-through, never takes focus, shown only while
the game is in front. Each translation is a box in the colour around the original text (a dark box
on busy pictures), so it reads like the button itself. It's visible in the player's own screenshots,
unless OCR has to read the screen area (see capture.py): then it's kept out of screen capture, so
OCR never reads its own English.

Adapted from DanteTL's overlay window and English text layout (Apache-2.0,
https://github.com/nhmelo/danteTL: src/dantetl/ui/overlay.py, text_layout.py, capture/windows.py).
Everything is placed and drawn in physical pixels.
"""
import ctypes
from ctypes import wintypes as wt
from math import ceil

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QTextLayout, QTextOption
from PySide6.QtWidgets import QWidget

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.SetWindowPos.restype = wt.BOOL
user32.SetWindowDisplayAffinity.argtypes = [wt.HWND, wt.DWORD]
user32.SetWindowDisplayAffinity.restype = wt.BOOL

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_LAYERED, WS_EX_NOACTIVATE = 0x20, 0x80, 0x80000, 0x08000000
WDA_NONE, WDA_EXCLUDEFROMCAPTURE = 0x00, 0x11
HWND_TOPMOST = -1
SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x0010, 0x0040
PAD_X, PAD_Y = 8, 4
FONT = "Segoe UI"


def _wrap(text: str, font: QFont, width: int):
    """Lines that fit `width` (Qt line breaking; explicit line breaks kept)."""
    lines = []
    for para in text.split("\n"):
        para = " ".join(para.split())
        if not para:
            continue
        layout = QTextLayout(para, font)
        opt = QTextOption()
        opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(opt)
        utf16 = para.encode("utf-16-le")
        layout.beginLayout()
        while (line := layout.createLine()).isValid():
            line.setLineWidth(max(1, width))
            start = line.textStart() * 2
            lines.append(utf16[start:start + line.textLength() * 2].decode("utf-16-le").rstrip())
        layout.endLayout()
    return lines or [text.strip()]


def layout(text, x, y, w, h, line_height, view_w, view_h):
    """Box (x, y, w, h), font pixel size, line spacing and lines for one translation."""
    preferred = max(12, min(44, round(line_height * 0.8)))
    floor = max(11, round(preferred * 0.7))
    width = max(60, w + 2 * PAD_X)
    font = QFont(FONT)
    px = preferred
    while True:
        font.setPixelSize(px)
        spacing = max(1, ceil(QFontMetricsF(font).lineSpacing()))
        lines = _wrap(text, font, width - 2 * PAD_X)
        need = len(lines) * spacing + 2 * PAD_Y
        if need <= h + 2 * PAD_Y or px <= floor:
            break
        px -= 1
    if need > h + 2 * PAD_Y and width < view_w:          # still too tall: allow some extra width
        width = min(view_w, round(width * 1.5))
        lines = _wrap(text, font, width - 2 * PAD_X)
        need = len(lines) * spacing + 2 * PAD_Y
    box_h = min(view_h, max(h + 2 * PAD_Y, need))
    keep = max(1, (box_h - 2 * PAD_Y) // spacing)
    if len(lines) > keep:
        lines = lines[:keep]
        lines[-1] = QFontMetricsF(font).elidedText(lines[-1] + "…", Qt.TextElideMode.ElideRight, width - 2 * PAD_X)
    bx = max(0, min(x - PAD_X, view_w - width))
    by = max(0, min(y - PAD_Y, view_h - box_h))
    return (bx, by, width, box_h), px, spacing, lines


class Overlay(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setWindowTitle("Shinobi NEXUS Translator overlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._rect = None
        self._items = []
        self._configured = False
        self._excluded = False

    def _configure(self):
        hwnd = int(self.winId())
        style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE,
                                 style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
        user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE if self._excluded else WDA_NONE)
        self._configured = True

    def set_excluded(self, excluded: bool):
        """Keep the overlay out of screen capture (needed only when OCR reads the screen area)."""
        if excluded == self._excluded:
            return
        self._excluded = excluded
        if self._configured:
            user32.SetWindowDisplayAffinity(int(self.winId()), WDA_EXCLUDEFROMCAPTURE if excluded else WDA_NONE)

    def show_scene(self, rect, labels):
        """rect: game client area on screen (physical px) or None;
        labels: (x, y, w, h, line_h, text, lines, background or None)."""
        if rect is None or not labels:
            self._items = []
            self.hide()
            return
        if not self._configured:
            self._configure()
        x, y, w, h = rect
        self._items = items(labels, w, h)
        if not self.isVisible():
            self.show()
        if rect != self._rect or not self.isVisible():
            user32.SetWindowPos(int(self.winId()), HWND_TOPMOST, x, y, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
            self._rect = rect
        self.update()

    def hideEvent(self, event):
        self._rect = None
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(1 / self.devicePixelRatioF(), 1 / self.devicePixelRatioF())
        paint(painter, self._items)
        painter.end()


def items(labels, view_w, view_h):
    """What to draw for (x, y, w, h, line_h, text, lines, background) labels in a view of that size."""
    out = []
    for lx, ly, lw, lh, line_h, text, nlines, bg in labels:
        box, px, spacing, lines = layout(text, lx, ly, lw, lh, line_h, view_w, view_h)
        out.append((box, px, spacing, lines, nlines > 1, bg))
    return out


def paint(painter, drawn):
    """Draw translation boxes (physical pixels): on the overlay, or onto a screenshot."""
    for (bx, by, bw, bh), px, spacing, lines, paragraph, bg in drawn:
        fill, ink, shadow, edge = colors(bg)
        area = QRectF(bx, by, bw, bh)
        painter.setPen(QPen(edge, 1) if edge is not None else Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(area.adjusted(0.5, 0.5, -0.5, -0.5), 5, 5)
        font = QFont(FONT)
        font.setPixelSize(px)
        if not paragraph and len(lines) == 1 and len(lines[0]) <= 24:
            font.setWeight(QFont.Weight.DemiBold)      # a button or label, like the original
        painter.setFont(font)
        align = Qt.AlignmentFlag.AlignLeft if paragraph else Qt.AlignmentFlag.AlignHCenter
        flags = align | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextSingleLine
        top = by + (bh - len(lines) * spacing) / 2
        for i, line in enumerate(lines):
            r = QRectF(bx + PAD_X, top + i * spacing, bw - 2 * PAD_X, spacing)
            painter.setPen(shadow)
            painter.drawText(r.translated(1, 1), flags, line)
            painter.setPen(ink)
            painter.drawText(r, flags, line)


def colors(bg):
    """(box fill, text, text shadow, border or None) for a translation over a given background."""
    if bg is None:                          # busy picture: a dark box reads best
        return QColor(12, 20, 31, 238), QColor("#f1f5f9"), QColor(0, 0, 0, 170), QColor(255, 255, 255, 90)
    r, g, b = bg
    light = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255 > 0.55
    ink = QColor(24, 24, 27) if light else QColor(248, 250, 252)
    shadow = QColor(255, 255, 255, 120) if light else QColor(0, 0, 0, 150)
    return QColor(r, g, b, 250), ink, shadow, None
