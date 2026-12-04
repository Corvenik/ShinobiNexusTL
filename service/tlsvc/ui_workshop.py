"""The translation workshop window (workshop.py): every known text of the game in one table.

Lines: search and filters, the translation the game shows and where it comes from, edit (a
person's line: checked), mark checked, uncheck, re-translate, back to the file's line, translate
everything missing with the local model. Glossary: the terms, how many lines use each, re-translate
the machine lines that use one. In and out: scan the DMM game, import a translation file, the phone
app's text over adb; export for the phone or send it over adb, export your corrections; publishing
the ready-made file (maintainer setting only).

Changes go to the translation memory at once. While the game runs, each change is sent to it too
(it shows the new line the next time the text appears); otherwise the game uses it from the next Play.
"""
import os
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit,
                               QProgressBar, QPushButton, QSplitter, QTableView, QTableWidget, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget)

from . import gametext, packs, phone, ready, workshop
from .languages import get as get_language
from .paths import DATA, GLOSSARY, TM_PATH
from .ui import APP, card, muted, plain, set_progress

STATUS = {"missing": ("Missing", "#f09b9b"), "machine": ("Machine", "#a9c7df"), "redone": ("Redone", "#a9c7df"),
          "checked": ("Checked", "#82e6bd"), "file": ("Your file", "#f0ca7c"), "glossary": ("Glossary", "#c9d6e3")}
SORTS = ("Reading order", "Problems first")
FILTERS = (("All lines", None), ("Missing", {"missing"}), ("Machine (not checked)", {"machine", "redone"}),
           ("Checked", {"checked"}), ("From your files", {"file"}), ("Glossary terms", {"glossary"}))


class _Bus(QObject):
    event = Signal(str, object)


def _one_line(s, n=160):
    s = s.replace("\r", "").replace("\n", " ⏎ ")
    return s if len(s) <= n else s[:n - 1] + "…"


class LinesModel(QAbstractTableModel):
    HEAD = ("Japanese", "Translation", "Status", "Section")

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.rows = []
        self.at = {}

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.at = {ln.source: i for i, ln in enumerate(rows)}
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 4

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.HEAD[section]
        return None

    def flags(self, index):
        f = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
        return f | Qt.ItemFlag.ItemIsEditable if index.column() == 1 else f

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        ln = self.rows[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return _one_line(ln.source)
            if col == 1:
                return _one_line(ln.text) if ln.text else "—"
            if col == 2:
                label = STATUS[ln.kind][0]
                return label + (" ⚠" if ln.warnings and ln.kind != "missing" else "")
            return ln.section
        if role == Qt.ItemDataRole.EditRole and col == 1:
            return ln.text
        if role == Qt.ItemDataRole.ForegroundRole:
            if col == 2:
                return QColor(STATUS[ln.kind][1])
            if col == 1 and not ln.text:
                return QColor("#64748b")
        if role == Qt.ItemDataRole.ToolTipRole:
            tip = [ln.source]
            if ln.text:
                tip.append("→ " + ln.text)
            if ln.file:
                tip.append(f"From {ln.file}")
            tip.append(f"{ln.section} ({ln.where})")
            tip += ln.warnings
            return "\n".join(tip)
        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if role != Qt.ItemDataRole.EditRole or index.column() != 1:
            return False
        ln = self.rows[index.row()]
        value = str(value)
        if value == ln.text or not value.strip():
            return False
        self.win.save_edit(ln.source, value)
        return True

    def line_changed(self, source):
        i = self.at.get(source)
        if i is not None and i < len(self.rows):
            self.rows[i] = self.win.ws.lines.get(source, self.rows[i])
            self.dataChanged.emit(self.index(i, 0), self.index(i, 3))


class WorkshopWindow(QMainWindow):
    def __init__(self, main):
        super().__init__(main, Qt.WindowType.Window)
        self.main = main
        self.lang = main.s.get("target_lang", "en")
        self.setWindowTitle(f"Translation workshop · Japanese → {get_language(self.lang).name}")
        self.resize(1180, 800)
        self.ws = workshop.Workshop(TM_PATH, GLOSSARY, self.lang)
        self.bus = _Bus()
        self.bus.event.connect(self.on_event)
        self.cancel = None             # threading.Event of the running job
        self.engine = None             # the workshop's own local model (when no game session lends one)
        self.prov = None
        self.term_filter = None
        self.term_counts = {}
        self._editing = None           # source shown in the detail editor

        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(18, 14, 18, 12)
        root.setSpacing(10)
        self.summary = QLabel("Loading…")
        self.summary.setStyleSheet("font-weight: 600;")
        root.addWidget(self.summary)
        root.addWidget(muted("Changes are saved at once and win over the ready-made and your own translation files. "
                             "While the game runs they're sent to it too (shown the next time the text appears); "
                             "otherwise the game uses them from the next Play."))
        self.tabs = QTabWidget()
        self.tabs.addTab(self._lines_tab(), "Lines")
        self.tabs.addTab(self._glossary_tab(), "Glossary")
        self.tabs.addTab(self._inout_tab(), "In and out")
        root.addWidget(self.tabs, 1)
        bottom = QHBoxLayout()
        self.job_label = muted("")
        bottom.addWidget(self.job_label, 1)
        self.job_bar = QProgressBar()
        self.job_bar.setTextVisible(False)
        self.job_bar.setFixedWidth(260)
        self.job_bar.hide()
        bottom.addWidget(self.job_bar)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.cancel_job)
        self.cancel_btn.hide()
        bottom.addWidget(self.cancel_btn)
        root.addLayout(bottom)
        self.setCentralWidget(central)
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(250)
        self._filter_timer.timeout.connect(self.apply_filter)
        self.reload()

    # ------------------------------------------------------------ tabs
    def _lines_tab(self):
        w = plain()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 10, 0, 0)
        row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search the Japanese or the translation…")
        self.search.textChanged.connect(lambda: self._filter_timer.start())
        row.addWidget(self.search, 2)
        self.kind_box = QComboBox()
        for label, _ in FILTERS:
            self.kind_box.addItem(label)
        self.kind_box.currentIndexChanged.connect(self.apply_filter)
        row.addWidget(self.kind_box)
        self.where_box = QComboBox()
        self.where_box.addItem("Everywhere")
        self.where_box.currentIndexChanged.connect(self.apply_filter)
        row.addWidget(self.where_box)
        self.section_box = QComboBox()       # a story episode, a menu…: the ready-made file's headings
        self.section_box.addItem("All sections")
        self.section_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.section_box.setMinimumContentsLength(24)
        self.section_box.setMaxVisibleItems(30)
        self.section_box.currentIndexChanged.connect(self.apply_filter)
        row.addWidget(self.section_box, 1)
        self.sort_box = QComboBox()
        self.sort_box.addItems(SORTS)
        self.sort_box.currentIndexChanged.connect(self.apply_filter)
        row.addWidget(self.sort_box)
        self.disagree_cb = QCheckBox("Disagrees with the glossary")
        self.disagree_cb.toggled.connect(self.apply_filter)
        row.addWidget(self.disagree_cb)
        lay.addLayout(row)
        self.term_bar = QHBoxLayout()
        self.term_label = muted("")
        self.term_bar.addWidget(self.term_label, 1)
        self.term_clear = QPushButton("Show all terms' lines")
        self.term_clear.clicked.connect(lambda: self.set_term(None))
        self.term_bar.addWidget(self.term_clear)
        lay.addLayout(self.term_bar)
        self.term_label.hide()
        self.term_clear.hide()

        split = QSplitter(Qt.Orientation.Vertical)
        self.model = LinesModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(26)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        h.resizeSection(3, 300)
        self.table.selectionModel().selectionChanged.connect(self.show_detail)
        split.addWidget(self.table)

        detail = plain()
        d = QVBoxLayout(detail)
        d.setContentsMargins(0, 8, 0, 0)
        self.d_source = QLabel()
        self.d_source.setWordWrap(True)
        self.d_source.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.d_source.setStyleSheet("font-size: 11pt;")
        d.addWidget(self.d_source)
        self.d_context = muted()
        self.d_context.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        d.addWidget(self.d_context)
        self.d_edit = QPlainTextEdit()
        self.d_edit.setPlaceholderText("Translation (Enter for a line break; Save keeps it as checked)")
        self.d_edit.setFixedHeight(84)
        d.addWidget(self.d_edit)
        drow = QHBoxLayout()
        self.d_warn = muted()
        self.d_warn.setStyleSheet("color: #f0ca7c;")
        drow.addWidget(self.d_warn, 1)
        self.d_save = QPushButton("Save (checked)")
        self.d_save.setObjectName("primary")
        self.d_save.clicked.connect(self.save_detail)
        drow.addWidget(self.d_save)
        d.addLayout(drow)
        split.addWidget(detail)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)
        lay.addWidget(split, 1)

        act = QHBoxLayout()
        self.b_check = QPushButton("Mark checked")
        self.b_check.setToolTip("A person checked these lines: the model never replaces them.")
        self.b_check.clicked.connect(lambda: self.run_selected("check"))
        self.b_uncheck = QPushButton("Uncheck")
        self.b_uncheck.clicked.connect(lambda: self.run_selected("uncheck"))
        self.b_redo = QPushButton("Re-translate")
        self.b_redo.setToolTip("Translate the selected lines again with the local model (checked lines are skipped).")
        self.b_redo.clicked.connect(lambda: self.translate(self.selected_sources()))
        self.b_forget = QPushButton("Use the file's line")
        self.b_forget.setToolTip("Remove this PC's translation of the selected lines: the ready-made or your file's "
                                 "line shows again (or Japanese, if no file has one).")
        self.b_forget.clicked.connect(lambda: self.run_selected("forget"))
        for b in (self.b_check, self.b_uncheck, self.b_redo, self.b_forget):
            act.addWidget(b)
        act.addStretch(1)
        self.b_missing = QPushButton("Translate missing lines")
        self.b_missing.setObjectName("primary")
        self.b_missing.clicked.connect(self.translate_missing)
        act.addWidget(self.b_missing)
        lay.addLayout(act)
        return w

    def _glossary_tab(self):
        w = plain()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.addWidget(muted("Names and terms the model must use, and short forms for tight labels. A machine line "
                            "that lacks a term's form shows ⚠ in the table. Editing the glossary file stops the app "
                            "from updating it with the terms of newer versions."))
        self.terms = QTableWidget(0, 6)
        self.terms.setHorizontalHeaderLabels(["Japanese", get_language(self.lang).name, "Kind", "Note", "Lines",
                                              "Disagree"])
        self.terms.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.terms.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.terms.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.terms.setAlternatingRowColors(True)
        self.terms.verticalHeader().hide()
        th = self.terms.horizontalHeader()
        for c in range(6):
            th.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        th.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.terms.doubleClicked.connect(self.show_term_lines)
        lay.addWidget(self.terms, 1)
        row = QHBoxLayout()
        for text, slot in (("Show its lines", self.show_term_lines),
                           ("Re-translate its machine lines", self.redo_term_lines),
                           ("Open the glossary file", self.open_glossary), ("Reload", self.reload)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        return w

    def _inout_tab(self):
        w = plain()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.setSpacing(12)
        c, cl = card("Bring in", "New texts are added to the table; translations from a file go in as corrections or "
                                 "as machine lines, as you choose.")
        for text, note, slot in (
                ("Scan the game (DMM)", "Reads the game's text from its files on this PC (about a minute; the game's "
                                        "files are only read). Lines the game shows live (skills, items, missions) "
                                        "aren't in its files: those come in as you play.", self.scan_game),
                ("Import a translation file…", "Any file of Japanese=translation lines: a friend's corrections, the "
                                               "phone app's export, a translation you made elsewhere.", self.import_file),
                ("Get the phone's game text (adb)", "The game's text as the phone app found it, over USB or wireless "
                                                    "debugging (the phone app must have translated once).",
                 self.pull_phone)):
            r = QHBoxLayout()
            b = QPushButton(text)
            b.setMinimumWidth(250)
            b.clicked.connect(slot)
            r.addWidget(b)
            r.addWidget(muted(note), 1)
            cl.addLayout(r)
        lay.addWidget(c)
        c, cl = card("Send out", "The PC game uses the table directly. For the phone and for sharing:")
        for text, note, slot in (
                ("Send to the phone (adb)", "Copies what this PC knows beyond the ready-made file (your corrections, "
                                            "redone and new lines) into the phone app's own files; then tap Translate "
                                            "there.", self.push_phone),
                ("Export for the phone…", "The same as a file, to import in the phone app.", self.export_phone),
                ("Export my corrections…", "Only the lines a person checked or wrote: to send to whoever makes the "
                                           "ready-made translation.", self.export_corrections)):
            r = QHBoxLayout()
            b = QPushButton(text)
            b.setMinimumWidth(250)
            b.clicked.connect(slot)
            r.addWidget(b)
            r.addWidget(muted(note), 1)
            cl.addLayout(r)
        lay.addWidget(c)
        if self.main.s.get("maintainer"):
            c, cl = card("Publish (maintainer)", f"Makes the ready-made {get_language(self.lang).name} file from "
                                                 "every translated game text in the table and uploads it to the "
                                                 f"`translations` release of {ready.REPO}. Everyone using the app "
                                                 "is then offered it as an update.")
            r = QHBoxLayout()
            for text, upload in (("Build the file…", False), ("Publish…", True)):
                b = QPushButton(text)
                if upload:
                    b.setObjectName("danger")
                b.clicked.connect(lambda _=False, u=upload: self.publish(u))
                r.addWidget(b)
            r.addStretch(1)
            cl.addLayout(r)
            lay.addWidget(c)
        self.io_log = muted("")
        self.io_log.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.io_log)
        lay.addStretch(1)
        return w

    # ------------------------------------------------------------ jobs
    def busy(self):
        return self.cancel is not None

    def start_job(self, label, work, cancellable=True):
        """Run work(cancel) on a thread; it reports with self.bus. One job at a time."""
        if self.busy():
            QMessageBox.information(self, APP, "Another task is still running: wait for it or cancel it.")
            return False
        self.cancel = threading.Event()
        self.job_label.setText(label)
        self.job_bar.setMaximum(0)
        self.job_bar.show()
        self.cancel_btn.setVisible(cancellable)
        self._set_actions(False)
        cancel = self.cancel

        def run():
            try:
                work(cancel)
                self.bus.event.emit("job-done", None)
            except Exception as e:   # shown to the user
                self.bus.event.emit("job-done", f"{type(e).__name__}: {e}" if not isinstance(
                    e, (phone.PhoneError, RuntimeError, OSError, ValueError)) else str(e))
        threading.Thread(target=run, name="workshop-job", daemon=True).start()
        return True

    def cancel_job(self):
        if self.cancel is not None:
            self.cancel.set()
            self.job_label.setText(self.job_label.text() + " (stopping…)")

    def _set_actions(self, on):
        for b in (self.b_check, self.b_uncheck, self.b_redo, self.b_forget, self.b_missing, self.d_save):
            b.setEnabled(on)

    def progress(self, label, done, total):
        self.bus.event.emit("progress", (label, done, total))

    def provider(self, cancel):
        """The local model: the running game session's, or the workshop's own (started once)."""
        shared = self.main.ctl.live_provider
        if shared is not None:
            return shared
        if self.prov is not None:
            return self.prov
        from .engine import Engine
        settings = dict(self.main.s, engine="local", target_lang=self.lang)
        self.bus.event.emit("status", "Starting the local model…")
        self.engine = Engine(settings, lambda kind, p=None: self.bus.event.emit("status", str(p))
                             if kind in ("status", "log") else None,
                             lambda what, d, t: self.progress(f"{what}", d, t), cancel)
        try:
            self.prov = self.engine.start()
        except InterruptedError:
            self.engine.stop()
            self.engine = None
            raise RuntimeError("Cancelled.")
        except Exception as e:
            self.engine.stop()
            self.engine = None
            raise RuntimeError(f"The local model couldn't start: {e}. The workshop translates with the local model "
                               "only (nothing is sent anywhere, no costs): download one under Translation engine.")
        return self.prov

    # ------------------------------------------------------------ events
    def on_event(self, kind, p):
        if kind == "loaded":
            self.fill_where()
            self.fill_sections()
            self.apply_filter()
            self.update_summary()
            self.fill_terms()
        elif kind == "terms":
            self.term_counts = p
            self.fill_terms()
        elif kind == "status":
            self.job_label.setText(p)
        elif kind == "progress":
            label, done, total = p
            if total:
                set_progress(self.job_bar, done, total)
                self.job_label.setText(f"{label}: {done:,} / {total:,}")
        elif kind == "line":
            self.model.line_changed(p.source)
            self.main.ctl.send_translation(p.source, p.text)
            if self._editing == p.source:
                self.show_detail()
        elif kind == "io":
            self.io_log.setText(p)
            self.tabs.setCurrentIndex(2)
        elif kind == "message":
            QMessageBox.information(self, APP, p)
        elif kind == "reload":
            self.reload()
        elif kind == "job-done":
            self.cancel = None
            self.job_bar.hide()
            self.cancel_btn.hide()
            self._set_actions(True)
            self.update_summary()
            if p:
                self.job_label.setText("")
                QMessageBox.warning(self, APP, p)
            elif not self.job_label.text().startswith("Done"):
                self.job_label.setText("Done.")

    def reload(self):
        def run():
            self.ws.load()
            self.bus.event.emit("loaded", None)
            counts = {}
            for ln in list(self.ws.lines.values()):
                for t in self.ws.gl.matches(ln.source, ln.origin):
                    n = counts.setdefault(t.ja, [0, 0])
                    n[0] += 1
                    n[1] += bool(ln.warnings and ln.kind in ("machine", "redone")
                                 and any(t.ja in w for w in ln.warnings))
            exact = {}
            for ln in list(self.ws.lines.values()):
                exact[ln.source.strip()] = exact.get(ln.source.strip(), 0) + 1
            for t in self.ws.gl.terms:
                if t.kind == "label":
                    counts.setdefault(t.ja, [0, 0])[0] += exact.get(t.ja, 0)
            self.bus.event.emit("terms", counts)
        self.summary.setText("Loading…")
        threading.Thread(target=run, name="workshop-load", daemon=True).start()

    def update_summary(self):
        c = self.ws.counts()
        total = sum(c[k] for k in workshop.KINDS)
        playing = " · the game is running: changes go to it at once" if self.main.ctl.live_hook else ""
        self.summary.setText(f"{total:,} texts · " + workshop.summary_counts(c)
                             + (f" · {c['glossary_warnings']:,} disagree with the glossary" if c["glossary_warnings"]
                                else "") + playing)
        self.b_missing.setText(f"Translate missing lines ({c['missing']:,})")
        self.b_missing.setEnabled(c["missing"] > 0 and not self.busy())

    def fill_where(self):
        current = self.where_box.currentText()
        places = sorted({ln.where for ln in list(self.ws.lines.values())})
        self.where_box.blockSignals(True)
        self.where_box.clear()
        self.where_box.addItem("Everywhere")
        self.where_box.addItems(places)
        i = self.where_box.findText(current)
        self.where_box.setCurrentIndex(max(0, i))
        self.where_box.blockSignals(False)

    def fill_sections(self):
        current = self.section_box.currentText()
        self.section_box.blockSignals(True)
        self.section_box.clear()
        self.section_box.addItem("All sections")
        self.section_box.addItems(self.ws.sections())
        i = self.section_box.findText(current)
        self.section_box.setCurrentIndex(max(0, i))
        self.section_box.blockSignals(False)

    def apply_filter(self):
        kinds = FILTERS[self.kind_box.currentIndex()][1]
        where = self.where_box.currentText() if self.where_box.currentIndex() > 0 else None
        section = self.section_box.currentText() if self.section_box.currentIndex() > 0 else None
        rows = self.ws.find(kinds=kinds, text=self.search.text().strip(), origin=where, term=self.term_filter,
                            disagree=self.disagree_cb.isChecked(), section=section)
        if self.sort_box.currentIndex() == 0:          # as the game tells it: episode by episode, menu by menu
            rows.sort(key=lambda ln: ln.order)
        else:
            order = {"missing": 0, "machine": 1, "redone": 1, "file": 2, "glossary": 3, "checked": 4}
            rows.sort(key=lambda ln: (not ln.warnings, order[ln.kind], ln.order))
        self.model.set_rows(rows)
        self.show_detail()

    def set_term(self, term):
        self.term_filter = term
        if term is None:
            self.term_label.hide()
            self.term_clear.hide()
        else:
            self.term_label.setText(f"Lines using {term.ja} ({term.form(self.lang) or term.en})")
            self.term_label.show()
            self.term_clear.show()
        self.apply_filter()

    def selected_lines(self):
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        return [self.model.rows[r] for r in rows if r < len(self.model.rows)]

    def selected_sources(self):
        return [ln.source for ln in self.selected_lines()]

    def show_detail(self, *_):
        sel = self.selected_lines()
        if len(sel) != 1:
            self._editing = None
            self.d_source.setText(f"{len(sel):,} lines selected" if sel else "Select a line to see it in full.")
            self.d_context.setText("")
            self.d_edit.setPlainText("")
            self.d_edit.setEnabled(False)
            self.d_warn.setText("")
            return
        ln = sel[0]
        self._editing = ln.source
        self.d_source.setText(ln.source)
        facts = [f"{STATUS[ln.kind][0]} · {ln.where}", ln.section]
        if ln.file:
            facts.append(f"from {ln.file}")
        if ln.ref and ln.origin == "story":
            facts.append(ln.ref)
        elif ln.ref and ln.origin in ("sheet",):
            facts.append(ln.ref)
        if ln.memory and ln.memory != ln.text:
            facts.append(f"this PC's translation (not shown): {ln.memory}")
        if ln.ready and ln.ready != ln.text:
            facts.append(f"ready-made: {ln.ready}")
        self.d_context.setText("  ·  ".join(facts))
        self.d_edit.setEnabled(not self.busy())
        self.d_edit.setPlainText(ln.text)
        self.d_warn.setText("  ".join(ln.warnings))

    # ------------------------------------------------------------ line actions
    def save_edit(self, source, text):
        errors, warnings = workshop.edit_problems(source, text)
        if errors:
            QMessageBox.warning(self, APP, "This line can't be saved like that: " + "; ".join(errors) + ".")
            return
        if warnings and QMessageBox.question(
                self, APP, "; ".join(warnings).capitalize() + ".\n\nThe game shows the line without the Japanese's "
                           "colours or sizes where they're missing. Save it anyway?") != QMessageBox.StandardButton.Yes:
            return
        try:
            ln = self.ws.edit(source, text)
        except ValueError as e:
            QMessageBox.warning(self, APP, str(e))
            return
        self.on_event("line", ln)
        self.update_summary()

    def save_detail(self):
        if self._editing is None:
            return
        text = self.d_edit.toPlainText()
        ln = self.ws.lines.get(self._editing)
        if ln is not None and text == ln.text and ln.kind == "checked":
            return
        if ln is not None and text == ln.text:
            self.run_selected("check")
            return
        self.save_edit(self._editing, text)

    def run_selected(self, action):
        sources = self.selected_sources()
        if not sources:
            QMessageBox.information(self, APP, "Select one or more lines first.")
            return
        n = getattr(self.ws, action)(sources)
        for s in sources:
            self.on_event("line", self.ws.lines[s])
        self.update_summary()
        self.job_label.setText({"check": f"{n:,} lines marked checked.", "uncheck": f"{n:,} lines unchecked.",
                                "forget": f"{n:,} translations removed from this PC."}[action])

    def translate(self, sources, label="Translating"):
        todo = [s for s in sources if self.ws.lines.get(s) and self.ws.lines[s].kind != "checked"]
        if not todo:
            QMessageBox.information(self, APP, "Nothing to translate there (checked lines are never replaced).")
            return

        def work(cancel):
            prov = self.provider(cancel)
            ok, failed = self.ws.translate(prov, todo, lambda d, t: self.progress(label, d, t), cancel,
                                           on_line=lambda ln: self.bus.event.emit("line", ln))
            self.bus.event.emit("status", f"Done: {ok:,} translated" + (f", {failed:,} the model couldn't do "
                                                                         "(they stay as they were)" if failed else "")
                                + (" (cancelled)" if cancel.is_set() else "") + ".")
        self.start_job(f"{label}…", work)

    def translate_missing(self):
        missing = [ln.source for ln in self.ws.find(kinds={"missing"})]
        if not missing:
            return
        minutes = max(1, round(len(missing) * 0.5 / 60))
        if len(missing) > 200 and QMessageBox.question(
                self, APP, f"Translate {len(missing):,} lines with the local model? That takes roughly {minutes} "
                           "minutes on a GPU (longer on the CPU). You can cancel; what's done is kept.") \
                != QMessageBox.StandardButton.Yes:
            return
        self.translate(missing, "Translating missing lines")

    # ------------------------------------------------------------ glossary
    def fill_terms(self):
        terms = self.ws.gl.terms
        self.terms.setRowCount(len(terms))
        counts = self.term_counts
        # the terms with lines to fix first, then the most used
        order = sorted(terms, key=lambda t: (-counts.get(t.ja, [0, 0])[1], -counts.get(t.ja, [0, 0])[0], t.ja))
        for i, t in enumerate(order):
            n = counts.get(t.ja, [0, 0])
            for c, v in enumerate((t.ja, t.form(self.lang) or (t.en + " (English)"), t.kind, t.note,
                                   f"{n[0]:,}", f"{n[1]:,}" if n[1] else "")):
                item = QTableWidgetItem(v)
                if c == 0:
                    item.setData(Qt.ItemDataRole.UserRole, t)
                if c == 5 and n[1]:
                    item.setForeground(QColor("#f0ca7c"))
                self.terms.setItem(i, c, item)

    def _term(self):
        row = self.terms.currentRow()
        item = self.terms.item(row, 0) if row >= 0 else None
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def show_term_lines(self, *_):
        t = self._term()
        if t is None:
            QMessageBox.information(self, APP, "Select a term first.")
            return
        self.kind_box.setCurrentIndex(0)
        self.set_term(t)
        self.tabs.setCurrentIndex(0)

    def redo_term_lines(self):
        t = self._term()
        if t is None:
            QMessageBox.information(self, APP, "Select a term first.")
            return
        lines = [ln.source for ln in self.ws.find(kinds={"machine", "redone"}, term=t)]
        if not lines:
            QMessageBox.information(self, APP, f"No machine lines use {t.ja}.")
            return
        if QMessageBox.question(self, APP, f"Re-translate the {len(lines):,} machine lines that use {t.ja} "
                                           f"({t.form(self.lang) or t.en}) with the local model? Checked lines are "
                                           "kept.") != QMessageBox.StandardButton.Yes:
            return
        self.set_term(t)
        self.tabs.setCurrentIndex(0)
        self.translate(lines, f"Re-translating lines with {t.ja}")

    def open_glossary(self):
        try:
            os.startfile(GLOSSARY)
        except OSError as e:
            QMessageBox.warning(self, APP, str(e))

    # ------------------------------------------------------------ in
    def scan_game(self):
        from .launcher import game_dir
        gdir = game_dir(self.main.s)
        if gdir is None:
            QMessageBox.information(self, APP, "Shinobi NEXUS wasn't found on this PC (choose its folder under Game "
                                               "in the main window).")
            return

        def work(cancel):
            records = gametext.scan(gdir, lambda d, t: self.progress("Reading the game's files", d, t), cancel)
            if cancel.is_set():
                self.bus.event.emit("status", "Scan cancelled: nothing was added.")
                return
            items = gametext.collect(records, self.ws.gl)
            known = set(self.ws.lines)
            self.ws.add_texts(items)
            new = sum(1 for it in items if it["text"] not in known)
            self.ws.load()
            missing = sum(1 for it in items if self.ws.lines.get(it["text"]) and not self.ws.lines[it["text"]].text)
            self.bus.event.emit("reload", None)
            self.bus.event.emit("io", f"Game scan: {len(items):,} texts in the game's files, {new:,} new to the table, "
                                      f"{missing:,} without a translation yet.")
        self.start_job("Scanning the game…", work)

    def import_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Translation file", str(Path.home() / "Downloads"),
                                              "Translation files (*.txt);;All files (*)")
        if path:
            self._import(Path(path), Path(path).name)

    def _import(self, path, name):
        try:
            lang, title, pairs = workshop.read_pairs(path)
        except OSError as e:
            QMessageBox.warning(self, APP, f"Couldn't read that file: {e}")
            return
        if not pairs:
            QMessageBox.warning(self, APP, "No lines found in that file. Each line should look like "
                                           "Japanese=translation.")
            return
        if lang and lang != self.lang and QMessageBox.question(
                self, APP, f"This file is for {get_language(lang).name}, but the workshop shows "
                           f"{get_language(self.lang).name}. Import it anyway?") != QMessageBox.StandardButton.Yes:
            return
        translated = sum(1 for _, tr in pairs if tr.strip())
        as_checked, replace = False, False
        if translated:
            box = QMessageBox(self)
            box.setWindowTitle(APP)
            box.setText(f"{name}: {len(pairs):,} lines, {translated:,} with a translation.\n\nWho made the "
                        "translations? Lines that are the same as now, or the same as the ready-made file, are "
                        "skipped; your checked lines are kept.")
            b_person = box.addButton("A person (corrections)", QMessageBox.ButtonRole.AcceptRole)
            b_machine = box.addButton("A machine", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            if box.clickedButton() not in (b_person, b_machine):
                return
            as_checked = box.clickedButton() is b_person

        def work(cancel):
            c = self.ws.import_pairs(pairs, as_checked, name, replace)
            self.ws.load()
            self.bus.event.emit("reload", None)
            parts = [f"{c['texts']:,} lines", f"{c['new_texts']:,} new texts"]
            if c["changed"] or as_checked or translated:
                parts.append(f"{c['changed']:,} translations taken" + (" as checked" if as_checked else " as machine"))
            if c["same"]:
                parts.append(f"{c['same']:,} unchanged")
            if c["kept_checked"]:
                parts.append(f"{c['kept_checked']:,} kept (you had checked them)")
            self.bus.event.emit("io", f"Imported {name}: " + ", ".join(parts) + ".")
            for ja, tr in pairs:
                ln = self.ws.lines.get(ja)
                if tr.strip() and ln is not None and ln.text:
                    self.main.ctl.send_translation(ja, ln.text)
        self.start_job(f"Importing {name}…", work, cancellable=False)

    def pull_phone(self):
        def work(cancel):
            adb = phone.Adb()
            serial, desc = adb.pick()
            self.bus.event.emit("status", f"Reading the game's text from {desc}…")
            path = adb.pull_texts(serial)
            try:
                _, _, pairs = workshop.read_pairs(path)
            finally:
                path.unlink(missing_ok=True)
            known = set(self.ws.lines)
            self.ws.add_texts([{"text": ja, "origin": "android", "ref": desc} for ja, _ in pairs])
            new = sum(1 for ja, _ in pairs if ja not in known)
            self.ws.load()
            self.bus.event.emit("reload", None)
            missing = sum(1 for ja, _ in pairs if self.ws.lines.get(ja) and not self.ws.lines[ja].text)
            self.bus.event.emit("io", f"From {desc}: {len(pairs):,} texts of the game, {new:,} new to the table, "
                                      f"{missing:,} without a translation yet.")
        self.start_job("Connecting to the phone…", work, cancellable=False)

    # ------------------------------------------------------------ out
    def _save_as(self, title, default):
        path, _ = QFileDialog.getSaveFileName(self, title, str(Path.home() / "Documents" / default),
                                              "Translation files (*.txt)")
        return Path(path) if path else None

    def export_phone(self):
        pairs = self.ws.for_phone()
        if not pairs:
            QMessageBox.information(self, APP, "This PC has nothing the phone's ready-made file doesn't have yet.")
            return
        path = self._save_as("Export for the phone", f"pc-workshop-{self.lang}.txt")
        if path:
            n = packs.write(path, self.lang, pairs, title="From the PC translation workshop",
                            sections=self.ws.grouped(pairs))
            self.on_event("io", f"Saved {n:,} lines to {path}. Import it in the phone app, then tap Translate.")

    def push_phone(self):
        pairs = self.ws.for_phone()
        if not pairs:
            QMessageBox.information(self, APP, "This PC has nothing the phone's ready-made file doesn't have yet.")
            return

        def work(cancel):
            adb = phone.Adb()
            serial, desc = adb.pick()
            tmp = Path(tempfile.mkdtemp(prefix="sntl-phone-")) / f"pc-workshop-{self.lang}.txt"
            try:
                n = packs.write(tmp, self.lang, pairs, title="From the PC translation workshop",
                                sections=self.ws.grouped(pairs))
                adb.push_file(serial, tmp, tmp.name)
            finally:
                tmp.unlink(missing_ok=True)
            self.bus.event.emit("io", f"Sent {n:,} lines to {desc} ({tmp.name}). In the phone app, tap Translate to "
                                      "use them.")
        self.start_job("Sending to the phone…", work, cancellable=False)

    def export_corrections(self):
        pairs = self.ws.corrections()
        if not pairs:
            QMessageBox.information(self, APP, "No checked lines yet: lines you write or mark checked are your "
                                               "corrections.")
            return
        path = self._save_as("Export my corrections", f"corrections-{self.lang}.txt")
        if path:
            n = packs.write(path, self.lang, pairs, title="Corrections (checked by a person)",
                            sections=self.ws.grouped(pairs))
            self.on_event("io", f"Saved {n:,} corrections to {path}.")

    def publish(self, upload):
        from . import publish as pub
        lang_name = get_language(self.lang).name
        offers = self.main.ready_offers or []
        current = next((o for o in offers if o.language == self.lang), None)
        title, ok = QInputDialog.getText(self, APP, "Title shown in the app:", text=(current.title if current else
                                         f"Full {lang_name} translation"))
        if not ok:
            return
        note, ok = QInputDialog.getText(self, APP, "One line under the title:", text=(current.note if current else ""))
        if not ok:
            return
        pairs = self.ws.full()
        out = DATA / "publish" / self.lang
        if upload and QMessageBox.question(
                self, APP, f"Upload {len(pairs):,} lines as the ready-made {lang_name} translation to {ready.REPO} "
                           "(release `translations`)? Everyone using the app is offered it as an update; other "
                           "languages stay as they are.") != QMessageBox.StandardButton.Yes:
            return

        def work(cancel):
            path = pub.write_file(out, self.lang, pairs, title, note, author=ready.REPO.split("/")[0],
                                  sections=self.ws.grouped(pairs))
            if not upload:
                self.bus.event.emit("io", f"Built {path} ({len(pairs):,} lines). Nothing was uploaded.")
                return
            self.bus.event.emit("status", "Reading the published list…")
            index = pub.merged_index(ready.fetch_index(), path, title, note)
            tok = pub.token(ready.REPO.split("/")[0])
            if not tok:
                raise RuntimeError("No GitHub sign-in found in Git Credential Manager for this repository.")
            log = []
            url = pub.upload(ready.REPO, [path], index, tok, log=log.append)
            tok = None
            self.bus.event.emit("io", f"Published {path.name} ({len(pairs):,} lines): " + "; ".join(log) + f". {url}")
        self.start_job("Publishing…" if upload else "Building the file…", work, cancellable=False)

    # ------------------------------------------------------------ closing
    def closeEvent(self, event):
        if self.busy():
            if QMessageBox.question(self, APP, "A task is still running. Stop it and close?") != \
                    QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.cancel.set()
        engine, self.engine, self.prov = self.engine, None, None
        if engine is not None:
            threading.Thread(target=engine.stop, daemon=True).start()
        if getattr(self.main, "workshop", None) is self:
            self.main.workshop = None
        self.main.refresh_memory()
        event.accept()
