"""Shinobi NEXUS Translator: the launcher window (PySide6).

Visual style adapted from DanteTL's theme (Apache-2.0, https://github.com/nhmelo/danteTL).
Sections: translation engine, cloud provider, game, language, play. The window goes to the
system tray while a game session runs and the app exits when the game closes.
"""
import ctypes
import os
import sys
import threading
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu,
                               QMessageBox, QProgressBar, QPushButton, QRadioButton, QScrollArea, QSizePolicy,
                               QSpinBox, QSystemTrayIcon, QVBoxLayout, QWidget)

from . import engine as engine_mod
from . import game, models, packs, pictures, ready
from .cloud.providers import PROVIDERS
from .languages import LANGUAGES
from .languages import get as get_language
from .launcher import Controller, game_dir, memory_counts, save_settings
from .paths import DATA, LOGS

APP = "Shinobi NEXUS Translator"

STYLE = """
QMainWindow, QWidget { background: #111923; color: #e7edf5; font: 10pt 'Segoe UI'; }
QLabel#heading { font-size: 20pt; font-weight: 600; }
QLabel#sectionTitle { font-size: 12pt; font-weight: 600; }
QLabel#muted { color: #9baabc; font-size: 9pt; }
QLabel#mono { color: #c9d6e3; font: 9pt 'Cascadia Mono', 'Consolas'; }
QPushButton, QComboBox { background: #243142; border: 1px solid #3c4c60; border-radius: 6px; padding: 8px 12px; }
QPushButton:hover { background: #304259; }
QPushButton:disabled, QComboBox:disabled { color: #64748b; }
QPushButton#primary { background: #257c73; border-color: #359c90; }
QPushButton#primary:hover { background: #2d9185; }
QPushButton#play { background: #257c73; border-color: #359c90; font-size: 13pt; font-weight: 600; padding: 11px 38px; }
QPushButton#play:hover { background: #2d9185; }
QPushButton#play:disabled { background: #1d3a3a; color: #7f9aa0; }
QPushButton#danger { background: #3a2229; border-color: #8a4a55; }
QPushButton#danger:hover { background: #4a2a33; }
QPushButton#segment { background: #172230; border: 1px solid #304259; border-radius: 0; padding: 9px 18px; color: #aabacc; }
QPushButton#segment[pos="first"] { border-top-left-radius: 6px; border-bottom-left-radius: 6px; }
QPushButton#segment[pos="last"] { border-top-right-radius: 6px; border-bottom-right-radius: 6px; }
QPushButton#segment:checked { background: #257c73; border-color: #359c90; color: #ffffff; }
QComboBox QAbstractItemView { background: #1d2938; selection-background-color: #257c73; }
QLineEdit, QSpinBox { background: #172230; border: 1px solid #3c4c60; border-radius: 6px; padding: 8px 10px; }
QLineEdit:focus, QSpinBox:focus, QPushButton:focus, QComboBox:focus { border: 1px solid #5eead4; }
QProgressBar { border: 1px solid #3c4c60; border-radius: 4px; background: #172230; max-height: 8px; text-align: center; }
QProgressBar::chunk { background: #257c73; border-radius: 3px; }
QScrollArea { border: 0; }
QRadioButton::indicator { width: 14px; height: 14px; border-radius: 8px; border: 1px solid #8b9caf; background: #111923; }
QRadioButton::indicator:checked { border: 1px solid #5eead4;
    background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5, stop:0 #5eead4, stop:0.5 #5eead4, stop:0.56 #111923, stop:1 #111923); }
QCheckBox::indicator { width: 14px; height: 14px; border-radius: 3px; border: 1px solid #8b9caf; background: #111923; }
QCheckBox::indicator:checked { border: 1px solid #5eead4; background: #257c73; image: none; }
QToolTip { background: #243142; color: #e7edf5; border: 1px solid #5eead4; padding: 7px; }
QWidget#card { background: #172230; border: 1px solid #304259; border-radius: 8px; }
QWidget#plain, QStackedWidget#plain { background: transparent; }
QWidget#card QLabel, QWidget#card QCheckBox, QWidget#card QRadioButton { background: transparent; border: 0; }
QFrame#modelRow { background: #1a2635; border: 1px solid #2b3a4c; border-radius: 7px; }
QFrame#modelRow[selected="true"] { border: 1px solid #5eead4; background: #1b2c35; }
QFrame#modelRow QLabel, QFrame#modelRow QRadioButton { background: transparent; }
QLabel#badge { padding: 3px 9px; border-radius: 5px; font-size: 9pt; font-weight: 600; }
QLabel#badge[tone="success"] { background: #183b32; color: #82e6bd; border: 1px solid #3ca983; }
QLabel#badge[tone="warning"] { background: #30291c; color: #f0ca7c; border: 1px solid #b58b3c; }
QLabel#badge[tone="info"] { background: #1b2b39; color: #a9c7df; border: 1px solid #557d9b; }
QLabel#badge[tone="error"] { background: #382127; color: #f09b9b; border: 1px solid #c87580; }
QWidget#banner { border-radius: 6px; }
QWidget#banner[tone="warning"] { background: #30291c; border: 1px solid #b58b3c; }
QWidget#banner[tone="error"] { background: #382127; border: 1px solid #c87580; }
QWidget#banner[tone="info"] { background: #1b2b39; border: 1px solid #557d9b; }
QWidget#banner QLabel { background: transparent; }
QFrame#playBar { background: #0d141c; border-top: 1px solid #243142; }
QFrame#playBar QLabel { background: transparent; }
QTableView, QTableWidget { background: #141e2a; alternate-background-color: #172230; border: 1px solid #304259;
    gridline-color: #243142; selection-background-color: #24524d; selection-color: #ffffff; }
QHeaderView::section { background: #1d2938; color: #aabacc; border: 0; border-right: 1px solid #304259;
    padding: 6px 8px; font-weight: 600; }
QPlainTextEdit { background: #172230; border: 1px solid #3c4c60; border-radius: 6px; padding: 6px; }
QPlainTextEdit:focus { border: 1px solid #5eead4; }
QTabWidget::pane { border: 0; }
QTabBar::tab { background: #172230; color: #aabacc; border: 1px solid #304259; padding: 8px 18px; margin-right: 2px;
    border-top-left-radius: 6px; border-top-right-radius: 6px; }
QTabBar::tab:selected { background: #257c73; border-color: #359c90; color: #ffffff; }
"""


def human(n):
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB"


def restyle(w):
    w.style().unpolish(w)
    w.style().polish(w)


def make_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor("#257c73"))
        p.setPen(Qt.PenStyle.NoPen)
        r = size * 0.2
        p.drawRoundedRect(0, 0, size, size, r, r)
        f = QFont("Yu Gothic UI")
        f.setPixelSize(int(size * 0.66))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#ffffff"))
        p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "忍")
        p.end()
        icon.addPixmap(pm)
    return icon


class Bus(QObject):
    event = Signal(str, object)


def card(title, subtitle=None):
    w = QWidget()
    w.setObjectName("card")
    w.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
    lay = QVBoxLayout(w)
    lay.setContentsMargins(18, 16, 18, 18)
    lay.setSpacing(10)
    t = QLabel(title)
    t.setObjectName("sectionTitle")
    lay.addWidget(t)
    if subtitle:
        s = QLabel(subtitle)
        s.setObjectName("muted")
        s.setWordWrap(True)
        lay.addWidget(s)
    return w, lay


class Banner(QWidget):
    def __init__(self, tone="info"):
        super().__init__()
        self.setObjectName("banner")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 9)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.label)
        self.set("", tone)

    def set(self, text, tone="info"):
        self.label.setText(text)
        self.setProperty("tone", tone)
        restyle(self)
        self.setVisible(bool(text))


def badge(text="", tone="info"):
    b = QLabel(text)
    b.setObjectName("badge")
    b.setProperty("tone", tone)
    return b


def set_progress(bar, done, total):
    """QProgressBar takes 32-bit ints; model files are > 2 GB in bytes, so show per-mille."""
    bar.setMaximum(1000)
    bar.setValue(max(0, min(1000, int(done * 1000 // total))) if total > 0 else 0)


def set_badge(b, text, tone):
    b.setText(text)
    b.setProperty("tone", tone)
    restyle(b)


def muted(text=""):
    lab = QLabel(text)
    lab.setObjectName("muted")
    lab.setWordWrap(True)
    return lab


def plain(cls=QWidget):
    w = cls()
    w.setObjectName("plain")
    return w


class FitStack(QWidget):
    """Pages where only the current one is shown and takes space (QStackedWidget keeps the
    tallest page's height, which leaves big empty areas)."""

    def __init__(self):
        super().__init__()
        self.setObjectName("plain")
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._pages = []
        self._current = 0

    def addWidget(self, w):
        self._pages.append(w)
        self._lay.addWidget(w)
        w.setVisible(len(self._pages) - 1 == self._current)

    def setCurrentIndex(self, i):
        self._current = i
        for k, w in enumerate(self._pages):
            w.setVisible(k == i)

    def currentIndex(self):
        return self._current

    def _fit(self):
        self.updateGeometry()


# ---------------------------------------------------------------- local models
class ModelRow(QFrame):
    STATUS = {"installed": ("Ready", "success"), "unverified": ("Downloaded · not verified", "warning"),
              "partial": ("Paused", "info"), "missing": ("Not downloaded", "info")}

    def __init__(self, model, win):
        super().__init__()
        self.m, self.win = model, win
        self.setObjectName("modelRow")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        top = QHBoxLayout()
        self.radio = QRadioButton(model.name)
        self.radio.setStyleSheet("font-weight: 600;")
        self.radio.toggled.connect(lambda on: on and win.choose_model(model.key))
        top.addWidget(self.radio)
        top.addStretch(1)
        self.size = muted(human(model.size))
        top.addWidget(self.size)
        self.badge = badge()
        top.addWidget(self.badge)
        lay.addLayout(top)
        self.note = muted(model.note)
        lay.addWidget(self.note)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.hide()
        lay.addWidget(self.bar)
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.b_get = QPushButton("Download")
        self.b_get.setObjectName("primary")
        self.b_get.clicked.connect(lambda: win.download_model(model))
        self.b_verify = QPushButton("Verify")
        self.b_verify.clicked.connect(lambda: win.verify_model(model))
        self.b_cancel = QPushButton("Pause")
        self.b_cancel.clicked.connect(lambda: win.cancel_model(model))
        self.b_delete = QPushButton("Delete")
        self.b_delete.setObjectName("danger")
        self.b_delete.clicked.connect(lambda: win.delete_model(model))
        for b in (self.b_get, self.b_verify, self.b_cancel, self.b_delete):
            btns.addWidget(b)
        lay.addLayout(btns)

    def mousePressEvent(self, event):   # the whole card selects the model
        if event.button() == Qt.MouseButton.LeftButton and not self.radio.isChecked():
            self.win.choose_model(self.m.key)
        super().mousePressEvent(event)

    def update_view(self, selected, active, lang):
        self.radio.blockSignals(True)
        self.radio.setChecked(selected)
        self.radio.blockSignals(False)
        self.setProperty("selected", "true" if selected else "false")
        restyle(self)
        st = models.status(self.m)
        if active:
            set_badge(self.badge, "Working…", "info")
        else:
            set_badge(self.badge, *self.STATUS[st])
        self.b_get.setVisible(not active and st in ("missing", "partial"))
        self.b_get.setText("Resume" if st == "partial" else "Download")
        self.b_verify.setVisible(not active and st == "unverified")
        self.b_cancel.setVisible(active)
        self.b_delete.setVisible(not active and st in ("installed", "unverified", "partial"))
        self.bar.setVisible(active)
        note = self.m.note
        if self.m.style == "plamo" and not get_language(lang).plamo:
            note += f"  ·  Can't translate into {get_language(lang).name}."
        self.note.setText(note)


# ---------------------------------------------------------------- ready-made translations
class ReadyRow(QFrame):
    """The ready-made translation for the selected language, as published on GitHub (ready.py)."""
    STATUS = {"missing": ("Not downloaded", "info"), "current": ("Installed", "success"),
              "update": ("Update available", "warning"), "edited": ("Edited", "warning")}

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("modelRow")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        top = QHBoxLayout()
        self.title = QLabel()
        self.title.setStyleSheet("font-weight: 600;")
        top.addWidget(self.title)
        top.addStretch(1)
        self.size = muted()
        top.addWidget(self.size)
        self.badge = badge()
        top.addWidget(self.badge)
        lay.addLayout(top)
        self.note = muted()
        lay.addWidget(self.note)
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.b_get = QPushButton("Download")
        self.b_get.setObjectName("primary")
        self.b_get.clicked.connect(win.download_ready)
        self.b_retry = QPushButton("Try again")
        self.b_retry.clicked.connect(win.load_ready)
        self.b_remove = QPushButton("Remove")
        self.b_remove.setObjectName("danger")
        self.b_remove.clicked.connect(win.remove_ready)
        for b in (self.b_get, self.b_retry, self.b_remove):
            btns.addWidget(b)
        lay.addLayout(btns)

    def update_view(self, lang, offer, local, loaded, error, busy):
        name = get_language(lang).name
        rec = local[0][1] if local else {}
        title = (offer.title if offer else rec.get("title")) or f"{name} translation"
        self.title.setText(f"Ready-made: {title}")
        self.size.setText(f"{offer.size / 1e6:.1f} MB" if offer else "")
        st = ready.status(offer) if offer else ("current" if local else None)
        if busy:
            set_badge(self.badge, "Downloading…", "info")
        elif st:
            set_badge(self.badge, *self.STATUS[st])
        self.badge.setVisible(busy or st is not None)
        if offer:
            facts = [offer.note] if offer.note else []
            facts += [f"{offer.lines:,} lines" if offer.lines else "", f"updated {offer.updated}" if offer.updated else ""]
            note = " · ".join(f for f in facts if f)
            if st == "edited":
                note += "\nThis copy was changed on this PC. Updating replaces it and keeps your copy as a backup."
        elif local:
            note = f"{rec.get('lines', 0):,} lines · updated {rec.get('updated', '?')}. " + (
                f"Couldn't check for a newer version ({error})." if error else
                "Checking for a newer version…" if not loaded else "It's no longer listed online; you can keep using it.")
        elif error:
            note = f"Couldn't check GitHub for ready-made translations ({error})."
        elif not loaded:
            note = "Checking GitHub for ready-made translations…"
        else:
            note = (f"No ready-made {name} translation yet. The app translates as you play, and you can import "
                    "a translation file below.")
        self.note.setText(note)
        self.b_get.setText("Update" if st in ("update", "edited") else "Download")
        self.b_get.setVisible(bool(offer) and not busy and st != "current")
        self.b_retry.setVisible(bool(error) and not busy and not offer)
        self.b_remove.setVisible(st not in (None, "missing") and not busy)


def _known_folder(guid: str):
    """Path of a Windows known folder given as '{GUID}' (NotifyIconSettings stores paths that way)."""
    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]
    g = GUID()
    if ctypes.windll.ole32.CLSIDFromString(ctypes.c_wchar_p(guid), ctypes.byref(g)) != 0:
        return None
    out = ctypes.c_wchar_p()
    if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) != 0:
        return None
    try:
        return out.value
    finally:
        ctypes.windll.ole32.CoTaskMemFree(out)


def promote_tray_icon(tray) -> bool:
    """Windows 11 puts new tray icons in the hidden overflow (^). Show ours on the taskbar once, unless
    a choice is already recorded (IsPromoted exists: the user or Windows decided; we never override it).
    Windows reads the flag when an icon is added, so the icon is re-added. Built app only: from source
    the process is python, whose setting belongs to every Python app. Returns True once handled."""
    from .paths import FROZEN
    if not FROZEN or tray is None:
        return True
    import re
    import winreg
    exe = os.path.normcase(os.path.abspath(sys.executable))
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\NotifyIconSettings")
    except OSError:
        return True
    with root:
        i = 0
        while True:
            try:
                name = winreg.EnumKey(root, i)
            except OSError:
                return False   # not registered yet: try again later
            i += 1
            try:
                with winreg.OpenKey(root, name, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
                    path = winreg.QueryValueEx(k, "ExecutablePath")[0]
                    m = re.match(r"(\{[0-9A-Fa-f-]{36}\})(.*)", path)
                    if m:
                        base = _known_folder(m.group(1))
                        path = (base + m.group(2)) if base else path
                    if os.path.normcase(os.path.abspath(path)) != exe:
                        continue
                    try:
                        winreg.QueryValueEx(k, "IsPromoted")
                        return True
                    except FileNotFoundError:
                        winreg.SetValueEx(k, "IsPromoted", 0, winreg.REG_DWORD, 1)
                tray.hide()
                tray.show()
                return True
            except OSError:
                continue


# ---------------------------------------------------------------- main window
class Window(QMainWindow):
    def __init__(self, icon):
        super().__init__()
        self.setWindowTitle(APP)
        self.setWindowIcon(icon)
        self.resize(860, 900)
        self.setMinimumSize(720, 640)
        self.bus = Bus()
        self.bus.event.connect(self.on_event)
        self.ctl = Controller(lambda kind, payload=None: self.bus.event.emit(kind, payload))
        self.s = self.ctl.settings
        self.s.pop("allow_new_engine", None)
        self.s["allow_new_engine"] = False
        self.jobs = {}                 # model key -> cancel event
        self.signin_cancel = None
        self.session_errors = []
        self.ready_offers = None       # ready-made translations listed on GitHub (None: not known yet)
        self.ready_error = ""
        self.ready_busy = False
        self.pic_packs = None          # English picture sets listed on GitHub (None: not known yet)
        self.pic_error = ""
        self.pic_busy = False
        self.pic_note = ""             # what the last download did
        self.session_info = None       # the running session (for text in pictures switched back on)
        self.ocr = None                # text in pictures (OCR) for the running session
        self.overlay = None
        self.verdict = None
        self.quit_after_finish = False

        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(26, 22, 26, 22)
        body.setSpacing(16)
        scroll.setWidget(self.body)
        root.addWidget(scroll, 1)
        root.addWidget(self._play_bar())
        self.setCentralWidget(central)

        head = QLabel(APP)
        head.setObjectName("heading")
        body.addWidget(head)
        body.addWidget(muted("Plays Shinobi NEXUS with its text translated in the game's own interface. "
                             "Translations are kept in a dictionary on this PC, so each text is translated once."))
        body.addWidget(self._engine_card())
        self.cloud_card = self._cloud_card()
        body.addWidget(self.cloud_card)
        body.addWidget(self._game_card())
        body.addWidget(self._language_card())
        body.addWidget(self._pictures_card())
        body.addWidget(self._ocr_card())
        foot = muted("Interface, cloud providers and the picture overlay adapted from DanteTL (Apache-2.0); text in "
                     "pictures read with MeikiOCR (Apache-2.0). Silent DMM launch method from "
                     "DMMGamePlayerFastLauncher (MIT). See licenses\\ and THIRD_PARTY_NOTICES.md.")
        body.addWidget(foot)
        body.addStretch(1)

        self._tray(icon)
        self.refresh_engine()
        self.refresh_models()
        self.refresh_cloud()
        self.refresh_memory()
        self.refresh_packs()
        self.refresh_ocr()
        self.load_ready()
        if self.s.get("pictures", False):
            self.load_pictures()           # a newer set comes down on its own
        self.refresh_pictures()
        self.check_build()

    # ------------------------------------------------------------ engine
    def _engine_card(self):
        w, lay = card("Translation engine", "Where new text gets translated. Text already in the dictionary "
                                            "is always used directly, whatever the engine.")
        seg = QHBoxLayout()
        seg.setSpacing(0)
        self.engine_group = QButtonGroup(self)
        for i, (key, label) in enumerate((("local", "Local model"), ("cloud", "Cloud provider"),
                                          ("dictionary", "Dictionary only"))):
            b = QPushButton(label)
            b.setObjectName("segment")
            b.setCheckable(True)
            b.setProperty("pos", "first" if i == 0 else "last" if i == 2 else "mid")
            b.setProperty("engine", key)
            self.engine_group.addButton(b)
            seg.addWidget(b)
        seg.addStretch(1)
        self.engine_group.buttonClicked.connect(lambda b: self.set_setting("engine", b.property("engine"), self.refresh_engine))
        lay.addLayout(seg)
        self.engine_stack = FitStack()
        # local
        local = plain()
        ll = QVBoxLayout(local)
        ll.setContentsMargins(0, 6, 0, 0)
        ll.setSpacing(8)
        ll.addWidget(muted("Runs on your graphics card. Free, private, works offline. Models are downloaded once "
                           "from Hugging Face at a pinned version and checked against a known SHA-256."))
        self.rows = {}
        for m in models.catalog():
            row = ModelRow(m, self)
            self.rows[m.key] = row
            ll.addWidget(row)
        self.engine_stack.addWidget(local)
        # cloud
        cloud = plain()
        cl = QVBoxLayout(cloud)
        cl.setContentsMargins(0, 6, 0, 0)
        cl.addWidget(muted("New text is translated by the provider set up under “Cloud provider” below."))
        self.engine_stack.addWidget(cloud)
        # dictionary
        dic = plain()
        dl = QVBoxLayout(dic)
        dl.setContentsMargins(0, 6, 0, 0)
        dl.addWidget(muted("No model and no provider. Text already in the dictionary is translated; new text stays "
                           "in Japanese and is remembered, so a later session with an engine can translate it."))
        self.engine_stack.addWidget(dic)
        lay.addWidget(self.engine_stack)
        return w

    def refresh_engine(self):
        kind = self.s.get("engine", "local")
        for b in self.engine_group.buttons():
            b.setChecked(b.property("engine") == kind)
        self.engine_stack.setCurrentIndex(engine_mod.ENGINES.index(kind) if kind in engine_mod.ENGINES else 0)
        self.engine_stack._fit()
        self.cloud_card.setVisible(kind == "cloud")
        self.update_summary()

    def refresh_models(self):
        lang = self.s.get("target_lang", "en")
        for key, row in self.rows.items():
            row.update_view(key == self.s.get("model"), key in self.jobs, lang)

    def choose_model(self, key):
        self.set_setting("model", key, self.refresh_models)
        self.update_summary()

    def _model_job(self, m, work):
        cancel = threading.Event()
        self.jobs[m.key] = cancel

        def run():
            try:
                work(cancel)
                self.bus.event.emit("dl-done", (m.key, None))
            except Exception as e:   # shown to the user
                self.bus.event.emit("dl-done", (m.key, e))

        threading.Thread(target=run, daemon=True).start()
        self.refresh_models()

    def download_model(self, m):
        if m.key in self.jobs:
            return
        progress = lambda what, d, t: self.bus.event.emit("dl", (m.key, what, d, t))   # noqa: E731
        self._model_job(m, lambda cancel: models.download(m, progress, cancel))

    def verify_model(self, m):
        if m.key in self.jobs:
            return
        progress = lambda what, d, t: self.bus.event.emit("dl", (m.key, what, d, t))   # noqa: E731

        def work(cancel):
            if not models.verify(m, progress, cancel):
                raise IOError("the file doesn't match the published SHA-256: delete it and download it again")
        self._model_job(m, work)

    def cancel_model(self, m):
        if m.key in self.jobs:
            self.jobs[m.key].set()

    def delete_model(self, m):
        if m.key in self.jobs:
            return
        if QMessageBox.question(self, APP, f"Delete {m.name} ({human(m.size)}) from this PC?") == QMessageBox.StandardButton.Yes:
            models.delete(m)
            self.refresh_models()

    # ------------------------------------------------------------ cloud
    def _cloud_card(self):
        w, lay = card("Cloud provider", "Translate new text with an online service or an Ollama server. "
                                        "Keys stay in Windows Credential Manager; sign-ins are encrypted for your Windows account.")
        row = QHBoxLayout()
        self.provider = QComboBox()
        for key, info in PROVIDERS.items():
            self.provider.addItem(info.label, key)
        self.provider.currentIndexChanged.connect(self.provider_changed)
        row.addWidget(self.provider, 1)
        lay.addLayout(row)
        self.cloud_banner = Banner("warning")
        lay.addWidget(self.cloud_banner)
        self.cred_stack = FitStack()
        # api key
        k = plain()
        kl = QHBoxLayout(k)
        kl.setContentsMargins(0, 0, 0, 0)
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText("Paste API key")
        kl.addWidget(self.key_edit, 1)
        b = QPushButton("Save key")
        b.setObjectName("primary")
        b.clicked.connect(self.save_key)
        kl.addWidget(b)
        self.key_remove = QPushButton("Remove")
        self.key_remove.clicked.connect(self.remove_key)
        kl.addWidget(self.key_remove)
        self.cred_stack.addWidget(k)
        # chatgpt
        g = plain()
        gl = QHBoxLayout(g)
        gl.setContentsMargins(0, 0, 0, 0)
        self.gpt_signin = QPushButton("Sign in with ChatGPT")
        self.gpt_signin.setObjectName("primary")
        self.gpt_signin.clicked.connect(self.chatgpt_sign_in)
        self.gpt_cancel = QPushButton("Cancel sign-in")
        self.gpt_cancel.clicked.connect(lambda: self.signin_cancel and self.signin_cancel.set())
        self.gpt_signout = QPushButton("Sign out")
        self.gpt_signout.clicked.connect(self.chatgpt_sign_out)
        for x in (self.gpt_signin, self.gpt_cancel, self.gpt_signout):
            gl.addWidget(x)
        gl.addStretch(1)
        self.cred_stack.addWidget(g)
        # ollama
        o = plain()
        ol = QHBoxLayout(o)
        ol.setContentsMargins(0, 0, 0, 0)
        self.ollama_edit = QLineEdit(self.s.get("ollama_url", ""))
        self.ollama_edit.setPlaceholderText("http://127.0.0.1:11434")
        ol.addWidget(self.ollama_edit, 1)
        b = QPushButton("Save address")
        b.clicked.connect(self.save_ollama)
        ol.addWidget(b)
        self.cred_stack.addWidget(o)
        lay.addWidget(self.cred_stack)
        self.cred_status = muted()
        lay.addWidget(self.cred_status)
        mrow = QHBoxLayout()
        mrow.addWidget(QLabel("Model"))
        self.cloud_model = QComboBox()
        self.cloud_model.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.cloud_model.activated.connect(self.cloud_model_changed)
        mrow.addWidget(self.cloud_model, 1)
        self.refresh_btn = QPushButton("Refresh models")
        self.refresh_btn.clicked.connect(self.refresh_cloud_models)
        mrow.addWidget(self.refresh_btn)
        lay.addLayout(mrow)
        lrow = QHBoxLayout()
        lrow.addWidget(QLabel("Most requests per session"))
        self.limit = QSpinBox()
        self.limit.setRange(10, 100000)
        self.limit.setSingleStep(100)
        self.limit.setValue(int(self.s.get("cloud_limit", 1000)))
        self.limit.valueChanged.connect(lambda v: self.set_setting("cloud_limit", int(v), self.refresh_cloud_banner))
        lrow.addWidget(self.limit)
        lrow.addStretch(1)
        lay.addLayout(lrow)
        return w

    def provider_key(self):
        return self.provider.currentData()

    def provider_changed(self):
        self.set_setting("cloud_provider", self.provider_key(), self.refresh_cloud)

    def refresh_cloud(self):
        p = self.s.get("cloud_provider", "claude")
        i = self.provider.findData(p)
        self.provider.blockSignals(True)
        self.provider.setCurrentIndex(max(0, i))
        self.provider.blockSignals(False)
        info = PROVIDERS[self.provider_key()]
        self.cred_stack.setCurrentIndex({"api-key": 0, "chatgpt": 1, "server": 2}[info.auth])
        self.cred_stack._fit()
        if info.auth == "api-key":
            try:
                from .cloud.secrets import WindowsSecrets
                saved = WindowsSecrets().read(info.key) is not None
            except (OSError, ValueError) as e:
                saved = False
                self.cred_status.setText(str(e))
            self.key_remove.setEnabled(saved)
            self.cred_status.setText("Key saved in Windows Credential Manager." if saved else "No key saved yet.")
        elif info.auth == "chatgpt":
            accts = self._chatgpt_accounts()
            signing = self.signin_cancel is not None
            self.gpt_signin.setVisible(not signing)
            self.gpt_cancel.setVisible(signing)
            self.gpt_signout.setVisible(bool(accts) and not signing)
            if signing:
                self.cred_status.setText("Finish signing in in your browser…")
            elif accts:
                a = accts[0]
                self.cred_status.setText(f"Signed in: {a['label']}" + ("" if a["enabled"] else " (plan use not enabled: sign in again)"))
            else:
                self.cred_status.setText("Uses your ChatGPT plan through OpenAI's official sign-in. No API key needed.")
        else:
            self.cred_status.setText("Ollama on this PC, or another computer on your network.")
        self.fill_cloud_models()
        self.refresh_cloud_banner()

    def _chatgpt_accounts(self):
        try:
            from .cloud.chatgpt import ChatGPTAccounts
            return ChatGPTAccounts().accounts()
        except Exception:
            return []

    def refresh_cloud_banner(self):
        text = engine_mod.disclosure(dict(self.s, engine="cloud"))
        if text:
            self.cloud_banner.set(text, "warning")
        elif self.s.get("cloud_provider") == "ollama":
            self.cloud_banner.set("This Ollama server is on this PC: nothing leaves the computer.", "info")
        else:
            self.cloud_banner.set("")
        self.update_summary()

    def fill_cloud_models(self):
        p = self.provider_key()
        rows = [(m, label) for m, label in PROVIDERS[p].presets]
        known = {m for m, _ in rows}
        for r in engine_mod.cached_models(p):
            if r[0] not in known:
                rows.append((r[0], r[1]))
                known.add(r[0])
        chosen = engine_mod.cloud_model(self.s, p)
        if chosen and chosen not in known:
            rows.insert(0, (chosen, chosen))
        self.cloud_model.clear()
        for mid, label in rows:
            self.cloud_model.addItem(label if label == mid else f"{label}  ·  {mid}", mid)
        i = self.cloud_model.findData(chosen)
        self.cloud_model.setCurrentIndex(max(0, i))
        if not rows:
            self.cloud_model.addItem("Refresh to list models", "")

    def cloud_model_changed(self):
        p, mid = self.provider_key(), self.cloud_model.currentData()
        if mid:
            chosen = dict(self.s.get("cloud_model") or {})
            chosen[p] = mid
            self.set_setting("cloud_model", chosen, self.refresh_cloud_banner)

    def save_key(self):
        from .cloud.secrets import WindowsSecrets
        try:
            WindowsSecrets().write(self.provider_key(), self.key_edit.text())
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, APP, str(e))
            return
        finally:
            self.key_edit.clear()
        self.refresh_cloud()

    def remove_key(self):
        from .cloud.secrets import WindowsSecrets
        try:
            WindowsSecrets().delete(self.provider_key())
        except OSError as e:
            QMessageBox.warning(self, APP, str(e))
        self.refresh_cloud()

    def save_ollama(self):
        from .cloud.ollama import normalize_url
        try:
            url = normalize_url(self.ollama_edit.text())
        except ValueError as e:
            QMessageBox.warning(self, APP, str(e))
            return
        self.ollama_edit.setText(url)
        self.set_setting("ollama_url", url, self.refresh_cloud_banner)

    def refresh_cloud_models(self):
        p = self.provider_key()
        self.refresh_btn.setEnabled(False)
        self.cred_status.setText("Asking the provider for its model list (no translation, no cost)…")
        s = dict(self.s)

        def run():
            try:
                if p == "ollama":
                    from .cloud.ollama import list_models
                    rows = list_models(s.get("ollama_url"))
                elif p == "chatgpt":
                    from .cloud.chatgpt import ChatGPTAccounts
                    accts = [a for a in ChatGPTAccounts().accounts() if a["enabled"]]
                    if not accts:
                        raise RuntimeError("sign in first")
                    rows = [(m, n, {}) for m, n in ChatGPTAccounts().refresh_models(accts[0]["key"])]
                else:
                    from .cloud.providers import discover
                    from .cloud.secrets import WindowsSecrets
                    key = WindowsSecrets().read(p)
                    if not key:
                        raise RuntimeError("save the API key first")
                    rows = discover(p, key)
                self.bus.event.emit("models", (p, rows, None))
            except Exception as e:
                self.bus.event.emit("models", (p, None, str(e)))

        threading.Thread(target=run, daemon=True).start()

    def chatgpt_sign_in(self):
        from .cloud.chatgpt import ChatGPTAccounts
        self.signin_cancel = threading.Event()
        cancel = self.signin_cancel
        self.refresh_cloud()

        def run():
            try:
                key = ChatGPTAccounts().sign_in(cancel)
                self.bus.event.emit("signin", (key, None))
            except Exception as e:
                self.bus.event.emit("signin", (None, str(e)))

        threading.Thread(target=run, daemon=True).start()

    def chatgpt_sign_out(self):
        from .cloud.chatgpt import ChatGPTAccounts
        accts = self._chatgpt_accounts()
        if not accts:
            return

        def run():
            try:
                ok = ChatGPTAccounts().sign_out(accts[0]["key"])
                self.bus.event.emit("signout", "Signed out." + ("" if ok else " (OpenAI didn't confirm the revocation; local tokens were removed.)"))
            except Exception as e:
                self.bus.event.emit("signout", f"Sign-out: {e}")

        threading.Thread(target=run, daemon=True).start()

    # ------------------------------------------------------------ game
    LAUNCH_NOTES = {
        "dmm": "Fast launch: starts the game with the login DMM Game Player already has on this PC, without "
               "opening its window. If that isn't possible (an update is pending, the login expired), DMM Game "
               "Player opens instead. Behind a split-tunnel VPN, add ShinobiNexusTranslator to its tunneled apps.",
        "dmm-official": "DMM Game Player: opens DMM Game Player and starts the game from there, like its own "
                        "Play button. The translator attaches when the game appears.",
        "custom": "Starts the game's ShinoviNexus.exe directly, with the parameters typed below, without "
                  "DMM Game Player. The game has to accept those parameters; if it doesn't start, go back "
                  "to Fast launch.",
    }

    def _game_card(self):
        w, lay = card("Game")
        seg = QHBoxLayout()
        seg.setSpacing(0)
        self.launch_group = QButtonGroup(self)
        modes = (("dmm", "Fast launch"), ("dmm-official", "DMM Game Player"), ("custom", "Custom launch"))
        for i, (key, label) in enumerate(modes):
            b = QPushButton(label)
            b.setObjectName("segment")
            b.setCheckable(True)
            b.setProperty("pos", "first" if i == 0 else "last" if i == len(modes) - 1 else "mid")
            b.setProperty("mode", key)
            self.launch_group.addButton(b)
            seg.addWidget(b)
        seg.addStretch(1)
        self.launch_group.buttonClicked.connect(
            lambda b: self.set_setting("launch_mode", b.property("mode"), self.refresh_launch))
        lay.addLayout(seg)
        self.launch_note = muted()
        lay.addWidget(self.launch_note)
        self.args_label = muted("Parameters passed to ShinoviNexus.exe (spaces separate them, quotes keep spaces):")
        lay.addWidget(self.args_label)
        self.args_edit = QLineEdit(self.s.get("custom_args", ""))
        self.args_edit.setPlaceholderText("-screen-fullscreen 0 -screen-width 1280 -screen-height 720")
        self.args_edit.editingFinished.connect(self.save_args)
        lay.addWidget(self.args_edit)
        self.path_label = QLabel()
        self.path_label.setObjectName("mono")
        self.path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.path_label.setWordWrap(True)
        lay.addWidget(self.path_label)
        self.path_note = muted()
        lay.addWidget(self.path_note)
        row = QHBoxLayout()
        b = QPushButton("Change folder…")
        b.clicked.connect(self.choose_game_dir)
        row.addWidget(b)
        self.detect_btn = QPushButton("Use the DMM install")
        self.detect_btn.clicked.connect(lambda: self.set_setting("game_dir", "", self.check_build))
        row.addWidget(self.detect_btn)
        row.addStretch(1)
        self.build_badge = badge("Checking…", "info")
        row.addWidget(self.build_badge)
        lay.addLayout(row)
        self.build_note = muted()
        lay.addWidget(self.build_note)
        self.close_cb = QCheckBox("Close the translator when the game closes")
        self.close_cb.setChecked(bool(self.s.get("close_with_game", True)))
        self.close_cb.toggled.connect(lambda v: self.set_setting("close_with_game", bool(v)))
        lay.addWidget(self.close_cb)
        self.resize_cb = QCheckBox("Let me resize and maximize the game window, and press F11 for full screen "
                                   "(the game redraws at the new size)")
        self.resize_cb.setChecked(bool(self.s.get("resizable_window", False)))
        self.resize_cb.toggled.connect(lambda v: self.set_setting("resizable_window", bool(v)))
        lay.addWidget(self.resize_cb)
        frow = QHBoxLayout()
        frow.addWidget(QLabel("Frame rate"))
        self.fps_combo = QComboBox()
        for label, value in (("The game's own (30 fps)", 0),
                             ("60 frames a second", 60),
                             ("120 frames a second", 120),
                             ("165 frames a second", 165),
                             ("The monitor's refresh rate (VSync)", "monitor"),
                             ("Unlimited (no cap; the picture can tear)", "unlimited")):
            self.fps_combo.addItem(label, value)
        self.fps_combo.setCurrentIndex(max(0, self.fps_combo.findData(self.s.get("fps_limit", 0))))
        frow.addWidget(self.fps_combo)
        frow.addStretch(1)
        lay.addLayout(frow)
        self.fps_note = muted(self.fps_note_text(self.s.get("fps_limit", 0)))
        lay.addWidget(self.fps_note)
        self.fps_combo.currentIndexChanged.connect(self.fps_changed)   # connected after the note exists
        self.refresh_launch()
        return w

    def refresh_launch(self):
        mode = self.s.get("launch_mode", "dmm")
        for b in self.launch_group.buttons():
            b.setChecked(b.property("mode") == mode)
        self.args_label.setVisible(mode == "custom")
        self.args_edit.setVisible(mode == "custom")
        self.launch_note.setText(self.LAUNCH_NOTES.get(mode, "Test mode: starts the developer's test copy of the game."))

    def save_args(self):
        self.set_setting("custom_args", self.args_edit.text())

    def fps_note_text(self, value):
        if value == "monitor":
            return ("144 frames a second on a 144 Hz monitor, 60 on a 60 Hz one; the game runs at 30 by "
                    "itself. Skills, movies and battle speed keep their timing. Your graphics card draws "
                    "more frames, so it works harder.")
        if value == "unlimited":
            return ("No cap and no VSync: as many frames a second as the graphics card can draw (the picture "
                    "can tear). Skills, movies and battle speed keep their timing.")
        if not value:
            return "The game draws 30 frames a second by itself; skills, movies and battle speed keep their timing."
        return (f"Draws up to {value} frames a second, with VSync when the monitor's refresh rate is a multiple "
                "of it, else the cap alone (as the game does). Skills, movies and battle speed keep their timing.")

    def fps_changed(self):
        value = self.fps_combo.currentData()
        self.set_setting("fps_limit", value)
        self.fps_note.setText(self.fps_note_text(value))
        self.ctl.apply_fps()

    def choose_game_dir(self):
        start = self.s.get("game_dir") or str(game.dmm_install_dir() or "C:\\")
        path = QFileDialog.getExistingDirectory(self, "Shinobi NEXUS folder (contains ShinoviNexus.exe)", start)
        if not path:
            return
        if not (Path(path) / game.EXE).exists():
            QMessageBox.warning(self, APP, f"{game.EXE} isn't in that folder.")
            return
        self.set_setting("game_dir", path, self.check_build)

    def current_game_dir(self):
        if self.s.get("launch_mode") == "direct":
            return Path(self.s["direct_exe"]).parent
        return game_dir(self.s)

    def check_build(self):
        gdir = self.current_game_dir()
        manual = bool(self.s.get("game_dir"))
        self.path_label.setText(str(gdir) if gdir else "Not found")
        self.path_note.setText("Chosen manually." if manual and gdir else
                               "Found through DMM Game Player." if gdir else
                               "Install Shinobi NEXUS with DMM Game Player, or choose its folder.")
        self.detect_btn.setVisible(manual)
        set_badge(self.build_badge, "Checking…", "info")
        self.build_note.setText("")
        if not gdir:
            set_badge(self.build_badge, "Not installed", "error")
            return

        def run():
            try:
                info = game.build_info(gdir)
                self.bus.event.emit("build-ui", (info, game.check_build(info), None))
            except Exception as e:
                self.bus.event.emit("build-ui", (None, None, str(e)))

        threading.Thread(target=run, daemon=True).start()

    # ------------------------------------------------------------ language
    def _language_card(self):
        w, lay = card("Language", "Only languages the game's own font can display are offered.")
        row = QHBoxLayout()
        self.lang = QComboBox()
        for lang in LANGUAGES:
            self.lang.addItem(lang.name, lang.code)
        self.lang.setCurrentIndex(max(0, self.lang.findData(self.s.get("target_lang", "en"))))
        self.lang.currentIndexChanged.connect(lambda: self.set_setting("target_lang", self.lang.currentData(), self.language_changed))
        row.addWidget(self.lang)
        row.addStretch(1)
        lay.addLayout(row)
        self.ready_row = ReadyRow(self)
        lay.addWidget(self.ready_row)
        self.mem_label = muted()
        lay.addWidget(self.mem_label)
        self.pack_label = muted()
        lay.addWidget(self.pack_label)
        prow = QHBoxLayout()
        for text, slot in (("Import translation file…", self.import_pack), ("Open translations folder", self.open_packs),
                           ("Export my translations…", self.export_pack)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            prow.addWidget(b)
        prow.addStretch(1)
        lay.addLayout(prow)
        wrow = QHBoxLayout()
        b = QPushButton("Translation workshop…")
        b.setObjectName("primary")
        b.clicked.connect(self.open_workshop)
        wrow.addWidget(b)
        wrow.addWidget(muted("Every text of the game in one table: correct lines, translate missing ones with the "
                             "local model, scan the game, exchange files with the phone app."), 1)
        lay.addLayout(wrow)
        return w

    def open_workshop(self):
        from .ui_workshop import WorkshopWindow
        win = getattr(self, "workshop", None)
        if win is None or win.lang != self.s.get("target_lang", "en"):
            if win is not None:
                win.close()
            self.workshop = win = WorkshopWindow(self)
        win.show()
        win.raise_()
        win.activateWindow()

    def refresh_packs(self):
        lang = self.s.get("target_lang", "en")
        files = [p for p in packs.packs(lang) if not p.ready_made]
        if not files:
            self.pack_label.setText(f"Your translation files: none for {get_language(lang).name}. A file you import "
                                    "(from a friend, for example) replaces the app's own and the ready-made "
                                    "translations for every line it has.")
            return
        parts = []
        for p in files:
            title = f" · {p.title}" if p.title else ""
            bad = f" · {p.bad_lines} unreadable lines skipped" if p.bad_lines else ""
            parts.append(f"{p.path.name} ({len(p.entries):,} lines{title}{bad})")
        self.pack_label.setText("Your translation files (they replace the app's own and the ready-made translations "
                                "for every line they have): " + "; ".join(parts))

    # ready-made translations (ready.py)
    def _offer(self):
        lang = self.s.get("target_lang", "en")
        return next((o for o in self.ready_offers or [] if o.language == lang), None)

    def refresh_ready(self):
        lang = self.s.get("target_lang", "en")
        self.ready_row.update_view(lang, self._offer(), ready.installed(lang), self.ready_offers is not None,
                                   self.ready_error, self.ready_busy)

    def load_ready(self):
        """Ask GitHub which ready-made translations exist: a small list, nothing is downloaded."""
        self.ready_error = ""

        def run():
            try:
                self.bus.event.emit("ready-index", (ready.fetch_index(), None))
            except Exception as e:   # shown in the row
                self.bus.event.emit("ready-index", (None, ready.describe(e)))

        threading.Thread(target=run, daemon=True).start()
        self.refresh_ready()

    def download_ready(self):
        offer = self._offer()
        if offer is None or self.ready_busy:
            return
        if ready.status(offer) == "edited" and QMessageBox.question(
                self, APP, f"{offer.file} was changed on this PC. Replace it with the published version?\n\n"
                           f"Your copy is kept as {offer.file}.bak.") != QMessageBox.StandardButton.Yes:
            return
        self.ready_busy = True

        def run():
            try:
                self.bus.event.emit("ready-done", (offer, None, ready.download(offer)))
            except Exception as e:   # shown to the user
                self.bus.event.emit("ready-done", (offer, ready.describe(e), None))

        threading.Thread(target=run, daemon=True).start()
        self.refresh_ready()

    def remove_ready(self):
        names = [name for name, _ in ready.installed(self.s.get("target_lang", "en"))]
        offer = self._offer()
        if offer is not None and offer.path.exists() and offer.file not in names:
            names.append(offer.file)
        if not names or self.ready_busy:
            return
        if QMessageBox.question(self, APP, "Remove the ready-made translation from this PC? You can download it "
                                           "again at any time.") != QMessageBox.StandardButton.Yes:
            return
        for name in names:
            ready.remove(name)
        self.refresh_ready()
        self.refresh_packs()

    def import_pack(self):
        import shutil
        from . import packs
        start = str(Path.home() / "Downloads")
        path, _ = QFileDialog.getOpenFileName(self, "Translation file", start, "Translation files (*.txt);;All files (*)")
        if not path:
            return
        try:
            pack = packs.read(path)
        except (OSError, UnicodeError) as e:
            QMessageBox.warning(self, APP, f"Couldn't read that file: {e}")
            return
        if not pack.entries:
            QMessageBox.warning(self, APP, "No translations found in that file. Each line should look like "
                                           "Japanese=translation.")
            return
        dest = packs.folder() / Path(path).name
        if dest.exists() and dest.resolve() != Path(path).resolve():
            if QMessageBox.question(self, APP, f"Replace the existing {dest.name}?") != QMessageBox.StandardButton.Yes:
                return
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.resolve() != Path(path).resolve():
                shutil.copyfile(path, dest)
        except OSError:
            QMessageBox.warning(self, APP, f"Windows didn't allow writing to {dest.parent}. Copy the file there "
                                           "yourself, or run the translator as administrator once.")
            return
        note = "" if pack.language == self.s.get("target_lang", "en") else \
            f"\n\nThis file is for {get_language(pack.language).name}; it's used when that language is selected."
        QMessageBox.information(self, APP, f"Added {dest.name}: {len(pack.entries):,} translations.{note}")
        self.refresh_packs()

    def open_packs(self):
        from . import packs
        try:
            packs.folder().mkdir(parents=True, exist_ok=True)
            os.startfile(packs.folder())
        except OSError as e:
            QMessageBox.warning(self, APP, str(e))

    def export_pack(self):
        from . import packs
        from .launcher import dictionary_pairs
        lang = self.s.get("target_lang", "en")
        start = str(Path.home() / "Documents" / f"my-translation-{lang}.txt")
        path, _ = QFileDialog.getSaveFileName(self, "Export translations", start, "Translation files (*.txt)")
        if not path:
            return
        try:
            n = packs.write(path, lang, dictionary_pairs(lang), title="Exported from Shinobi NEXUS Translator")
        except OSError as e:
            QMessageBox.warning(self, APP, str(e))
            return
        QMessageBox.information(self, APP, f"Saved {n:,} translations to {path}.\n\nAnyone can use this file by "
                                           "importing it (or putting it in their translations folder).")

    # ------------------------------------------------------------ English pictures (pictures.py)
    def _pictures_card(self):
        w, lay = card("English pictures", "Menu buttons, tabs and badges have their Japanese drawn into the "
                                          "picture. With this on, the game shows English versions of them "
                                          "instead, downloaded from GitHub. The game's files never change.")
        self.pic_cb = QCheckBox("Replace pictures and buttons with English versions")
        self.pic_cb.setChecked(bool(self.s.get("pictures", False)))
        self.pic_cb.toggled.connect(self.toggle_pictures)
        lay.addWidget(self.pic_cb)
        self.pic_label = muted()
        lay.addWidget(self.pic_label)
        row = QHBoxLayout()
        row.addWidget(muted("Your own: a PNG in the pictures folder replaces the game's picture with the same "
                            "name and size. Updates never overwrite pictures you add or change."), 1)
        self.pic_retry = QPushButton("Try again")
        self.pic_retry.clicked.connect(self.load_pictures)
        b_open = QPushButton("Open pictures folder")
        b_open.clicked.connect(self.open_pictures)
        b_add = QPushButton("Add a picture…")
        b_add.clicked.connect(self.add_picture)
        for b in (self.pic_retry, b_open, b_add):
            row.addWidget(b)
        lay.addLayout(row)
        return w

    def _pic_pack(self):
        lang = self.s.get("target_lang", "en")
        return next((p for p in self.pic_packs or [] if p.language == lang), None)

    def refresh_pictures(self):
        lang = self.s.get("target_lang", "en")
        on = bool(self.s.get("pictures", False))
        n = len(pictures.files(lang))
        pack, rec = self._pic_pack(), pictures.installed(lang)
        if self.pic_busy:
            text = "Getting the English pictures from GitHub" + (f" ({pack.size / 1e6:.1f} MB)…" if pack else "…")
        elif not on:
            text = "Off: the game shows its own pictures." + (f" {n:,} English pictures are on this PC." if n else "")
        else:
            parts = [f"{n:,} English pictures" + (f" (published {rec['updated']})" if rec and rec.get("updated") else "")
                     + "." if n else "No English pictures on this PC yet."]
            if self.pic_error:
                parts.append(f"Couldn't get them from GitHub ({self.pic_error}).")
            elif self.pic_packs is not None and pack is None and not n:
                parts.append(f"None are published for {get_language(lang).name} yet.")
            if self.pic_note:
                parts.append(self.pic_note)
            text = " ".join(parts)
        self.pic_label.setText(text)
        self.pic_retry.setVisible(on and bool(self.pic_error) and not self.pic_busy)

    def toggle_pictures(self, on):
        """English pictures on: text in pictures goes off (it would read the same buttons) and comes back as it
        was when they're switched off."""
        on = bool(on)
        if on:
            self.s.setdefault("ocr_before_pictures", bool(self.s.get("ocr", True)))
            self.s["ocr"] = False
            self.stop_ocr()
        else:
            self.s["ocr"] = bool(self.s.pop("ocr_before_pictures", self.s.get("ocr", True)))
        self.pic_note = ""
        self.set_setting("pictures", on)
        self.sync_ocr_box()
        self.refresh_ocr()
        self.ctl.apply_pictures()                  # a running game gets them (or lets them go) at once
        if on:
            self.load_pictures()                   # downloaded when this PC doesn't have the latest set
        elif self.s.get("ocr", True) and self.ctl.busy() and self.session_info:
            self.start_ocr(self.session_info)
        self.refresh_pictures()

    def load_pictures(self):
        """Ask GitHub which English pictures are published (a small list) and download the set when this PC
        doesn't have it yet, or a newer one is out."""
        if self.pic_busy:
            return
        lang = self.s.get("target_lang", "en")
        self.pic_busy, self.pic_error = True, ""

        def run():
            listed, pack, err, res = None, None, None, None
            try:
                listed = pictures.fetch_index()
                pack = next((p for p in listed if p.language == lang), None)
                if pack is not None and pictures.status(pack) != "current":
                    res = pictures.download(pack)
            except Exception as e:   # shown in the card
                err = pictures.describe(e)
            self.bus.event.emit("pic-done", (listed, err, res))

        threading.Thread(target=run, name="pictures", daemon=True).start()
        self.refresh_pictures()

    def open_pictures(self):
        d = pictures.folder(self.s.get("target_lang", "en"))
        try:
            d.mkdir(parents=True, exist_ok=True)
            os.startfile(d)
        except OSError as e:
            QMessageBox.warning(self, APP, f"Windows didn't allow opening {d}: {e}")

    def add_picture(self):
        """The player's own picture for one of the game's: chosen on this PC, checked, put in the folder."""
        from PySide6.QtWidgets import QInputDialog
        lang = self.s.get("target_lang", "en")
        start = str(Path.home() / "Pictures")
        path, _ = QFileDialog.getOpenFileName(self, "Your picture", start, "PNG pictures (*.png)")
        if not path:
            return
        names, stem = pictures.known(lang), Path(path).stem
        items = names if stem in names else [""] + names
        name, ok = QInputDialog.getItem(
            self, APP, "Which of the game's pictures does it replace? Choose one of the pictures already in the "
                       "folder, or type the game picture's name.", items, items.index(stem) if stem in items else 0,
            True)
        name = (name or "").strip()
        if not ok or not name:
            return
        if name.lower().endswith(".png"):
            name = name[:-4].strip()
        if (pictures.folder(lang) / (name + ".png")).exists() and QMessageBox.question(
                self, APP, f"Replace the current {name}.png? It's kept as {name}.png.bak.") != QMessageBox.StandardButton.Yes:
            return
        try:
            res = pictures.add(path, name, lang)
        except pictures.Refused as e:
            QMessageBox.warning(self, APP, str(e))
            return
        except OSError:
            QMessageBox.warning(self, APP, f"Windows didn't allow writing to {pictures.folder(lang)}. Copy the picture "
                                           "there yourself, or run the translator as administrator once.")
            return
        self.ctl.apply_pictures(only=[res["path"]])   # a running game gets it at once
        QMessageBox.information(self, APP, " ".join(filter(None, (
            f"Added {res['path'].name}.",
            "" if res["checked"] else "Its size couldn't be checked here: if it isn't the size of the game's "
                                      "picture, the game keeps its own (the log says so).",
            "" if self.s.get("pictures", False) else "It's used once English pictures are switched on."))))
        self.refresh_pictures()

    # ------------------------------------------------------------ text in pictures (OCR)
    def _ocr_card(self):
        w, lay = card("Text in pictures", "Some buttons, banners and titles are pictures with Japanese drawn in, "
                                          "which no text translation can reach. This reads them on your PC and shows "
                                          "the translation over them. Text the game shows as text is never read here, "
                                          "so nothing is translated twice.")
        self.ocr_cb = QCheckBox("Translate text in pictures")
        self.ocr_cb.toggled.connect(lambda v: self.set_setting("ocr", bool(v), self.refresh_ocr))
        lay.addWidget(self.ocr_cb)
        self.ocr_label = muted()
        lay.addWidget(self.ocr_label)
        self.sync_ocr_box()
        return w

    def sync_ocr_box(self):
        """Ticked as set, but greyed out (and off) while English pictures are on."""
        pics_on = bool(self.s.get("pictures", False))
        self.ocr_cb.blockSignals(True)
        self.ocr_cb.setChecked(bool(self.s.get("ocr", True)) and not pics_on)
        self.ocr_cb.blockSignals(False)
        self.ocr_cb.setEnabled(not pics_on)

    def refresh_ocr(self):
        from .ocr import models as ocr_models
        if self.s.get("pictures", False):
            self.ocr_label.setText("Off while English pictures are on. Switching those off brings this back as it was.")
        elif not self.s.get("ocr", True):
            self.ocr_label.setText("Off: only text the game shows as text is translated.")
        elif ocr_models.ready():
            self.ocr_label.setText("Text reader ready. It uses a little CPU while you play, and the translations "
                                   "show only while the game is in front (tray icon → Show translations of "
                                   "pictures turns them off).")
        else:
            self.ocr_label.setText(f"The text reader ({ocr_models.SIZE / 1e6:.0f} MB, from Hugging Face) downloads "
                                   "automatically the first time you play.")

    def start_ocr(self, info):
        """Start reading text in pictures for a play session (runs once the hook is in)."""
        self.stop_ocr()
        if not self.s.get("ocr", True) or self.s.get("pictures", False):
            return

        def run():
            from .ocr import models as ocr_models
            from .ocr.session import OcrSession
            try:
                if not ocr_models.ready():
                    self.ctl.emit("log", "Downloading the text reader for pictures (first time only)")
                    ocr_models.ensure(lambda what, d, t: self.bus.event.emit("progress", (f"{what} text reader", d, t)))
                session = OcrSession(info["pid"], info["lang"], info.get("provider"), info.get("owned"),
                                     info.get("live"),
                                     on_scene=lambda rect, labels: self.bus.event.emit("ocr-scene", (rect, labels)),
                                     emit=lambda kind, p=None: self.ctl.emit(kind, p))
                session.start()
                self.ctl.emit("log", "Reading text in pictures")
                self.bus.event.emit("ocr-started", session)
            except Exception as e:
                self.ctl.emit("log", f"Text in pictures couldn't start: {e}")

        threading.Thread(target=run, name="ocr-start", daemon=True).start()

    def stop_ocr(self):
        session, self.ocr = self.ocr, None
        if session is not None:
            st = session.stats
            self.ctl.emit("log", f"Text in pictures: {st['reads']} reads, {st['translated']} translated, "
                                 f"{st['from_dictionary']} from the dictionary ({session.capture_mode} capture)")
            threading.Thread(target=session.stop, name="ocr-stop", daemon=True).start()
        if self.overlay is not None:
            self.overlay.show_scene(None, [])

    def save_screenshot(self):
        """The game window as the player sees it, translations of pictures included. Windows' own
        screenshots can't show those when the overlay has to be kept out of screen capture."""
        from datetime import datetime
        from PySide6.QtGui import QImage
        from .ocr import capture
        from .ocr.overlay import items, paint
        try:
            running = game.processes()
            hwnd = capture.find_game_window(running[0][0]) if running else None
            rect = capture.client_rect(hwnd) if hwnd else None
            if rect is None:
                raise RuntimeError("the game window isn't open")
            frame = capture.grab_window(hwnd, rect)
            if frame is None:
                frame = capture.grab(rect)
            h, w = frame.shape[:2]
            img = QImage(frame.tobytes(), w, h, 4 * w, QImage.Format.Format_RGB32).copy()
            labels = self.ocr.labels() if self.ocr is not None else []
            if labels:
                painter = QPainter(img)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                paint(painter, items(labels, w, h))
                painter.end()
            folder = Path.home() / "Pictures" / "Screenshots"
            folder.mkdir(parents=True, exist_ok=True)
            out = folder / f"Shinobi NEXUS {datetime.now():%Y-%m-%d %H%M%S}.png"
            if not img.save(str(out)):
                raise OSError(f"couldn't write {out}")
            message = f"Screenshot saved: {out}"
        except Exception as e:
            message = f"Couldn't save a screenshot: {e}"
        self.ctl.emit("log", message)      # no Windows notifications (the player's choice): log and tray tip only
        if self.tray is not None:
            self.tray.setToolTip(f"{APP}\n{message}")

    def toggle_image_translations(self, visible):
        if self.ocr is not None:
            self.ocr.set_visible(visible)
        if not visible and self.overlay is not None:
            self.overlay.show_scene(None, [])

    def language_changed(self):
        self.refresh_memory()
        self.refresh_ready()
        self.refresh_packs()
        self.pic_note = ""
        if self.s.get("pictures", False):
            self.load_pictures()
        self.refresh_pictures()
        self.refresh_models()
        self.update_summary()

    def refresh_memory(self):
        lang = self.s.get("target_lang", "en")
        try:
            c = memory_counts(lang)
        except Exception as e:
            self.mem_label.setText(f"Dictionary unavailable: {e}")
            return
        done = sum(v for k, v in c.items() if k != "new")
        self.mem_label.setText(f"Dictionary for {get_language(lang).name}: {done:,} texts translated "
                               f"({c.get('locked', 0):,} by hand) · {c.get('new', 0):,} known texts not translated yet.")

    # ------------------------------------------------------------ play bar
    def _play_bar(self):
        bar = QFrame()
        bar.setObjectName("playBar")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(26, 14, 26, 14)
        lay.setSpacing(14)
        info = QVBoxLayout()
        info.setSpacing(3)
        self.summary = QLabel()
        self.summary.setStyleSheet("font-weight: 600;")
        info.addWidget(self.summary)
        self.status = muted("Ready")
        info.addWidget(self.status)
        self.run_bar = QProgressBar()
        self.run_bar.setTextVisible(False)
        self.run_bar.hide()
        info.addWidget(self.run_bar)
        lay.addLayout(info, 1)
        self.stop_btn = QPushButton("Stop translating")
        self.stop_btn.clicked.connect(self.stop)
        self.stop_btn.hide()
        lay.addWidget(self.stop_btn)
        self.play_btn = QPushButton("▶  Play")
        self.play_btn.setObjectName("play")
        self.play_btn.clicked.connect(self.play)
        lay.addWidget(self.play_btn)
        return bar

    def update_summary(self):
        if not hasattr(self, "summary"):
            return
        lang = get_language(self.s.get("target_lang", "en")).name
        kind = self.s.get("engine", "local")
        if kind == "local":
            m = models.by_key(self.s.get("model"))
            eng = f"{m.name if m else 'no model'} (local)"
        elif kind == "cloud":
            p = self.s.get("cloud_provider", "claude")
            eng = f"{PROVIDERS[p].label.split(' ·')[0]} · {engine_mod.cloud_model(self.s, p) or 'no model'}"
        else:
            eng = "Dictionary only"
        self.summary.setText(f"Japanese → {lang}  ·  {eng}")

    def preflight(self):
        """Fast checks before starting; returns an error message or None."""
        if not self.current_game_dir():
            return "Shinobi NEXUS wasn't found. Install it with DMM Game Player or choose its folder under Game."
        kind = self.s.get("engine", "local")
        lang = get_language(self.s.get("target_lang", "en"))
        if kind == "local":
            m = models.by_key(self.s.get("model"))
            if m is None or models.status(m) not in ("installed", "unverified"):
                return "Download a translation model first (Translation engine → Download)."
            if m.style == "plamo" and not lang.plamo:
                return f"{m.name} can't translate into {lang.name}. Choose Gemma or Qwen."
            if m.key in self.jobs:
                return f"{m.name} is still being downloaded or checked."
        elif kind == "cloud":
            p = self.s.get("cloud_provider", "claude")
            if not engine_mod.cloud_model(self.s, p):
                return "Choose a model for the cloud provider (Refresh models)."
            auth = PROVIDERS[p].auth
            if auth == "api-key":
                from .cloud.secrets import WindowsSecrets
                if WindowsSecrets().read(p) is None:
                    return "Save the provider's API key first."
            elif auth == "chatgpt" and not any(a["enabled"] for a in self._chatgpt_accounts()):
                return "Sign in to ChatGPT first."
        return None

    def play(self):
        problem = self.preflight()
        if problem:
            QMessageBox.information(self, APP, problem)
            return
        if self.verdict == "new-engine":
            r = QMessageBox.question(
                self, APP, "The game was updated to a new engine version that this translator hasn't been checked "
                           "with yet.\n\nTry translating anyway? If the hook doesn't match, it turns itself off and "
                           "the game keeps running in Japanese.")
            self.s["allow_new_engine"] = r == QMessageBox.StandardButton.Yes
        text = engine_mod.disclosure(self.s)
        p = self.s.get("cloud_provider")
        consent = dict(self.s.get("cloud_consent") or {})
        if text and not consent.get(p):
            box = QMessageBox(self)
            box.setWindowTitle(APP)
            box.setIcon(QMessageBox.Icon.Information)
            box.setText(text)
            cb = QCheckBox("Don't ask again for this provider")
            box.setCheckBox(cb)
            box.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
            if box.exec() != QMessageBox.StandardButton.Ok:
                return
            if cb.isChecked():
                consent[p] = True
                self.set_setting("cloud_consent", consent)
        self.session_errors = []
        if self.ctl.play():
            self.set_busy(True)
            if self.tray is not None:
                self.hide()

    def stop(self):
        self.ctl.stop()

    def set_busy(self, busy):
        self.body.setEnabled(not busy)
        self.play_btn.setEnabled(not busy)
        self.stop_btn.setVisible(busy)
        if not busy:
            self.run_bar.hide()
        if self.tray is not None:
            self.tray_stop.setEnabled(busy)

    # ------------------------------------------------------------ tray
    def _tray(self, icon):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(icon, self)
        self.tray.setToolTip(APP)
        menu = QMenu()
        show = QAction("Show window", self)
        show.triggered.connect(self.show_window)
        menu.addAction(show)
        self.tray_stop = QAction("Stop translating", self)
        self.tray_stop.setEnabled(False)
        self.tray_stop.triggered.connect(self.stop)
        menu.addAction(self.tray_stop)
        self.tray_images = QAction("Show translations of pictures", self)
        self.tray_images.setCheckable(True)
        self.tray_images.setChecked(True)
        self.tray_images.toggled.connect(self.toggle_image_translations)
        menu.addAction(self.tray_images)
        shot = QAction("Save screenshot with translations", self)
        shot.triggered.connect(lambda: QTimer.singleShot(400, self.save_screenshot))   # once the menu has closed
        menu.addAction(shot)
        menu.addSeparator()
        quit_ = QAction("Quit", self)
        quit_.triggered.connect(self.quit_app)
        menu.addAction(quit_)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: reason == QSystemTrayIcon.ActivationReason.Trigger and self.show_window())
        self.tray.show()
        self._tray_menu = menu
        QTimer.singleShot(2000, lambda: promote_tray_icon(self.tray) or QTimer.singleShot(
            5000, lambda: promote_tray_icon(self.tray)))

    def show_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_app(self):
        self.save_args()
        if self.ctl.busy():
            r = QMessageBox.question(self, APP, "Stop translating and quit? The game keeps running, in Japanese.")
            if r != QMessageBox.StandardButton.Yes:
                return
            self.quit_after_finish = True
            self.ctl.stop()
            QTimer.singleShot(15000, QApplication.instance().quit)   # safety net
            return
        QApplication.instance().quit()

    def closeEvent(self, event):
        if self.ctl.busy() and self.tray is not None:
            event.ignore()
            self.hide()
            return
        if self.ctl.busy():
            self.quit_app()
            event.ignore()
            return
        self.save_args()
        event.accept()
        QApplication.instance().quit()

    # ------------------------------------------------------------ settings + events
    def set_setting(self, key, value, then=None):
        self.s[key] = value
        save_settings({k: v for k, v in self.s.items() if k != "allow_new_engine"})
        if then:
            then()

    def on_event(self, kind, p):
        if kind == "status":
            self.status.setText(str(p))
        elif kind == "error":
            self.session_errors.append(str(p))       # shown in the window when the session ends
            self.status.setText(str(p))
        elif kind == "stats":
            self.status.setText(
                f"On screen: {p.get('hit', 0):,} from dictionary · {p.get('applied', 0):,} translated live · "
                f"{p.get('queued', 0)} waiting" + (f" · {p.get('failed', 0)} failed" if p.get("failed") else "")
                + (f" · {p.get('untranslated', 0)} left in Japanese" if p.get("untranslated") else ""))
            if self.tray is not None:
                self.tray.setToolTip(f"{APP}\n{p.get('hit', 0):,} from dictionary · {p.get('applied', 0):,} live")
        elif kind == "progress":
            what, done, total = p
            if total:
                self.run_bar.show()
                set_progress(self.run_bar, done, total)
                self.status.setText(f"{what.capitalize()} {done * 100 // total}%")
        elif kind == "build":
            self.on_event("build-ui", (p["info"], p["verdict"], None))
        elif kind == "build-ui":
            info, verdict, err = p
            self.verdict = verdict
            if err:
                set_badge(self.build_badge, "Check failed", "error")
                self.build_note.setText(err)
                return
            tone, text, note = {
                "validated": ("success", "Supported version", "The translation hook is known to work with this game version."),
                "new-code": ("info", "Game updated", "Same engine as a checked version: the hook verifies itself when the game starts."),
                "new-engine": ("warning", "New engine version", "Not checked yet: you'll be asked before translating."),
            }[verdict]
            set_badge(self.build_badge, text, tone)
            self.build_note.setText(f"{note}  Unity {info['unity'].split(' ')[0]}, IL2CPP metadata v{info['metadata']}.")
        elif kind == "dl":
            key, what, done, total = p
            row = self.rows.get(key)
            if row:
                if what == "connecting":
                    row.bar.setMaximum(0)   # busy animation until data flows
                    set_badge(row.badge, "Connecting…", "info")
                else:
                    set_progress(row.bar, done, total)
                    pct = done * 100 // max(total, 1)
                    size = f"  {done / 1e9:.1f} / {total / 1e9:.1f} GB" if total >= 1e9 else ""
                    set_badge(row.badge, f"{what.capitalize()} {pct}%{size}", "info")
        elif kind == "dl-done":
            key, err = p
            self.jobs.pop(key, None)
            m = models.by_key(key)
            self.refresh_models()
            if err is not None and not isinstance(err, models.Cancelled):
                QMessageBox.warning(self, APP, f"{m.name}: {err}")
        elif kind == "models":
            prov, rows, err = p
            self.refresh_btn.setEnabled(True)
            if err:
                self.cred_status.setText(f"Model list: {err}")
                return
            engine_mod.store_models(prov, rows)
            if prov == self.provider_key():
                self.fill_cloud_models()
                self.cred_status.setText(f"{len(rows)} models available.")
        elif kind == "session":
            self.session_info = p
            self.start_ocr(p)
        elif kind == "ocr-started":
            if self.ctl.busy():
                self.ocr = p
                if self.tray is not None and not self.tray_images.isChecked():
                    p.set_visible(False)
            else:                          # the session ended while it was starting
                threading.Thread(target=p.stop, daemon=True).start()
        elif kind == "ocr-scene":
            rect, labels = p
            if self.ocr is None or (self.tray is not None and not self.tray_images.isChecked()):
                rect, labels = None, []
            if self.overlay is None and labels:
                from .ocr.overlay import Overlay
                self.overlay = Overlay()
            if self.overlay is not None:
                self.overlay.set_excluded(self.ocr is not None and self.ocr.capture_mode == "screen")
                self.overlay.show_scene(rect, labels)
        elif kind == "ready-index":
            offers, err = p
            if offers is not None:
                self.ready_offers = offers
            self.ready_error = err or ""
            self.refresh_ready()
        elif kind == "pic-done":
            listed, err, res = p
            self.pic_busy = False
            if listed is not None:
                self.pic_packs = listed
            self.pic_error = err or ""
            if res is not None:
                done = [f"{res[k]:,} {w}" for k, w in (("added", "new"), ("updated", "changed"), ("removed", "removed"))
                        if res[k]]
                self.pic_note = " ".join(filter(None, (
                    f"Just downloaded: {', '.join(done)}." if done else "",
                    f"{len(res['kept']):,} of yours kept as they are." if res["kept"] else "")))
                self.ctl.apply_pictures()          # a running game gets them at once
            self.refresh_pictures()
        elif kind == "ready-done":
            offer, err, backup = p
            self.ready_busy = False
            self.refresh_ready()
            self.refresh_packs()
            if err:
                QMessageBox.warning(self, APP, f"Couldn't download the ready-made translation: {err}")
            elif backup or self.ctl.busy():
                QMessageBox.information(self, APP, " ".join(filter(None, (
                    f"Your changed copy was kept as {backup}." if backup else "",
                    "It's used from the next time the game starts." if self.ctl.busy() else ""))))
        elif kind == "signin":
            key, err = p
            self.signin_cancel = None
            if key:
                self.set_setting("chatgpt_account", key)
            self.refresh_cloud()
            if err:
                QMessageBox.information(self, APP, err)
        elif kind == "signout":
            self.refresh_cloud()
            self.cred_status.setText(str(p))
        elif kind == "finished":
            self.session_info = None
            self.stop_ocr()
            self.set_busy(False)
            self.s["allow_new_engine"] = False
            self.status.setText("Ready")
            self.refresh_memory()
            self.refresh_ocr()
            if self.quit_after_finish:
                QApplication.instance().quit()
                return
            if p and p.get("game_closed") and self.s.get("close_with_game", True):
                QTimer.singleShot(800, QApplication.instance().quit)
                return
            self.show_window()
            if self.session_errors:
                QMessageBox.warning(self, APP, self.session_errors[-1] +
                                    f"\n\nDetails are in {LOGS / 'launcher.log'}")


# ---------------------------------------------------------------- startup
APP_ICON = DATA / "app.ico"   # the game's own icon, copied from the installed ShinoviNexus.exe


def load_icon(settings) -> QIcon:
    """The game's icon (refreshed when the game's exe changes); a drawn icon if the game isn't found."""
    from .paths import SANDBOX_EXE
    gdir = game_dir(settings)
    exe = gdir / game.EXE if gdir else SANDBOX_EXE
    try:
        if exe.exists() and (not APP_ICON.exists() or APP_ICON.stat().st_mtime < exe.stat().st_mtime):
            game.extract_icon(exe, APP_ICON)
    except Exception:
        pass
    if APP_ICON.exists():
        icon = QIcon(str(APP_ICON))
        if not icon.isNull():
            return icon
    return make_icon()


def selftest(out: Path) -> int:
    """Packaging check (no window, no settings written): every runtime piece loads in this build."""
    import importlib
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    lines, ok = [], True
    try:
        from . import __version__
        from .paths import AGENT, MODEL_CATALOG, ROOT
        lines.append(f"version {__version__}; data root {ROOT}")
        for mod in ("frida", "anthropic", "cryptography.hazmat.primitives.ciphers.aead", "jwt", "requests", "pefile",
                    "numpy", "onnxruntime", "websocket", "lz4.block", "msgpack", "tlsvc.unity", "tlsvc.ui_workshop"):
            m = importlib.import_module(mod)
            lines.append(f"import {mod}: ok {getattr(m, '__version__', '')}")
        import onnxruntime   # the text reader's native runtime loads
        lines.append(f"onnxruntime providers {onnxruntime.get_available_providers()}")
        from .ocr import overlay as _overlay, session as _session   # noqa: F401
        lines.append("text in pictures: modules ok")
        lines.append(f"agent {AGENT.exists()} ({AGENT.stat().st_size} B); models {len(models.catalog())} from {MODEL_CATALOG.name}")
        app = QApplication.instance() or QApplication([sys.argv[0]])
        app.setStyleSheet(STYLE)
        from .launcher import load_settings
        w = Window(load_icon(load_settings()))
        w.set_setting = lambda key, value, then=None: None
        lines.append(f"window ok; build badge '{w.build_badge.text()}'; summary '{w.summary.text()}'")
        lines.append(f"tray available {QSystemTrayIcon.isSystemTrayAvailable()}")
        if "--nettest" in sys.argv:   # network path check, run as this exe (VPN split tunnels match by name)
            import socket
            import time
            import urllib.request
            t = time.perf_counter()
            s = socket.create_connection(("huggingface.co", 443), timeout=60)
            fam = "IPv6" if s.family == socket.AF_INET6 else "IPv4"
            s.close()
            lines.append(f"connect huggingface.co: {fam} in {time.perf_counter() - t:.2f}s")
            m = models.by_key("plamo-3-0.8b") or models.catalog()[0]
            t = time.perf_counter()
            req = urllib.request.Request(m.url, headers={"User-Agent": models.USER_AGENT, "Range": "bytes=0-1048575"})
            with urllib.request.urlopen(req, timeout=60) as r:
                n = len(r.read())
            lines.append(f"model download: first {n} bytes in {time.perf_counter() - t:.2f}s (HTTP {r.status})")
    except Exception:
        ok = False
        lines.append(traceback.format_exc())
    out.write_text("\n".join(lines + ["OK" if ok else "FAILED"]) + "\n", encoding="utf-8")
    return 0 if ok else 1


def main():
    from . import net
    net.install()
    if "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        return selftest(Path(sys.argv[i + 1]) if len(sys.argv) > i + 1 else LOGS / "selftest.txt")
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\ShinobiNexusTL.Launcher")
    already = ctypes.windll.kernel32.GetLastError() == 183   # ERROR_ALREADY_EXISTS
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ShinobiNexusTL.Launcher")
    except (AttributeError, OSError):
        pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP)
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(STYLE)
    from .launcher import load_settings
    s = load_settings()
    icon = load_icon(s)
    app.setWindowIcon(icon)
    if already:
        QMessageBox.information(None, APP, "The translator is already running (look for its icon in the system tray).")
        return 0

    shown, showing = set(), [False]

    def excepthook(exc, val, tb):
        """Log every error; show each distinct one once, and never stack dialogs (a repeating
        error must not bury the app in message boxes)."""
        LOGS.mkdir(parents=True, exist_ok=True)
        with open(LOGS / "launcher.log", "a", encoding="utf-8") as f:
            f.write(f"{__import__('datetime').datetime.now():%Y-%m-%d %H:%M:%S} [crash] "
                    + "".join(traceback.format_exception(exc, val, tb)))
        text = f"{exc.__name__}: {val}" if str(val) else exc.__name__
        if showing[0] or text in shown:
            return
        shown.add(text)
        showing[0] = True
        try:
            QMessageBox.warning(None, APP, f"Unexpected error: {text}\n\nDetails are in {LOGS / 'launcher.log'}")
        finally:
            showing[0] = False
    sys.excepthook = excepthook

    w = Window(icon)
    w.show()
    code = app.exec()
    del mutex
    return code
