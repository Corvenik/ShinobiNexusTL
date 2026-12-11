"""The translation workshop: every known game text for one language in one table, with what the
game shows for it, where that comes from, and what can be done with it. One translation per text,
kept in the translation memory (db.py) next to the ready-made file and the player's own files.

What a line's translation is (the Status column):
  missing   nothing has it: the game shows Japanese until the model or a person translates it
  machine   the model's: this PC's (memory, provisional) or the ready-made file's
  redone    the model's, redone in the workshop on request (memory, status final): it replaces the
            files' line of the moment; a newer file line (a ready-made update) wins again
  checked   a person's (memory, locked): typed here, marked checked, or imported as corrections.
            The model never replaces it, and it wins over every file
  file      from a translation file the player added (translations folder)
  glossary  the text is exactly a glossary term or label: the glossary's form

What the game shows: memory machine < ready-made < glossary < own files < memory redone/checked
(dictionary.py).
"""
import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

from . import packs, pipeline, xunity
from .db import TM
from .dictionary import replaced
from .glossary import Glossary
from .protect import polish

KINDS = ("missing", "machine", "redone", "checked", "file", "glossary")
# where a text was found, as the table names it
WHERE = {"story": "Story", "sheet": "Menu text", "prefab": "Label", "ui": "Label", "choice": "Choice",
         "home": "Home line", "speaker": "Name", "runtime": "In the game", "runtime-template": "In the game",
         "web": "News page", "image": "Picture", "android": "Phone", "file": "Your file", "ready": "Ready-made file",
         "import": "Imported", "manual": "Added by hand", "scan": "Game files", "master": "Game data"}
# found without knowing what kind of text it is
_NO_CONTEXT = ("file", "ready", "import", "manual", "android", "scan")
_SENTENCE = re.compile(r"[。！？!?…」]|<br|\n")
_PLACEHOLDER = re.compile(r"\{[^{}\s]{1,40}\}")
_TAG = re.compile(r"<(?!br\b)/?[A-Za-z][^<>]{0,80}>", re.IGNORECASE)


def edit_problems(source, text):
    """(errors, warnings) for a hand-written translation. Errors: a {placeholder} the game fills
    in is missing or new (the line would show wrong numbers or names). Warnings: formatting tags
    (colours, sizes, icons) that differ from the Japanese."""
    from collections import Counter
    errors, warnings = [], []
    want, have = Counter(_PLACEHOLDER.findall(source)), Counter(_PLACEHOLDER.findall(text))
    if want != have:
        missing = sorted((want - have).elements())
        extra = sorted((have - want).elements())
        if missing:
            errors.append("missing " + " ".join(missing) + " (the game puts a number or name there)")
        if extra:
            errors.append("not in the Japanese: " + " ".join(extra))
    want, have = Counter(t.lower() for t in _TAG.findall(source)), Counter(t.lower() for t in _TAG.findall(text))
    if want != have:
        missing = sorted((want - have).elements())
        if missing:
            warnings.append("formatting missing: " + " ".join(missing))
        if have - want:
            warnings.append("formatting not in the Japanese: " + " ".join(sorted((have - want).elements())))
    return errors, warnings


def kind_of(ln):
    """How the line was found, or for a text known only from a file, a guess from the text itself:
    sentences and line breaks are dialogue (stat terms like 体力 = HP don't apply there)."""
    if ln.origin in _NO_CONTEXT:
        return "story" if _SENTENCE.search(ln.source) else "ui"
    return ln.origin


@dataclass
class Line:
    source: str
    text: str = ""                 # what the game shows ("" = Japanese)
    kind: str = "missing"
    origin: str = "file"           # how the text was found (WHERE)
    ref: str = ""                  # context: speaker and line before, sheet and key…
    entry_id: int = None           # in the translation memory (None: only in a file)
    memory: str = ""               # the memory's translation, also when a file's line is shown instead
    memory_status: str = "new"
    file: str = ""                 # the file whose line is shown (kind file / machine from ready-made)
    ready: str = ""                # the ready-made file's line, if it has one
    replaces: str = None           # redone lines: the file line they replaced (a newer one wins again)
    warnings: list = field(default_factory=list)
    section: str = ""              # where in the game (a story episode, a menu…): the files' heading
    order: int = 0                 # reading order (the files' line order; lines no file has come last)

    @property
    def where(self):
        return WHERE.get(self.origin, self.origin)


# the section of lines no translation file places (game scans, the live game): by where they were found
NOT_PLACED = "Not in the ready-made file · {}"


class Workshop:
    """The table for one language. Reads the memory and files when loaded; changes go to the
    memory at once and update the affected lines (call load() again after big changes)."""

    def __init__(self, tm_path, glossary_path, lang):
        self.tm_path, self.glossary_path, self.lang = Path(tm_path), Path(glossary_path), lang
        self.gl = Glossary(self.glossary_path)
        self.lines = {}            # source -> Line
        self._files = ({}, {}, {})  # ready-made, own files, glossary labels: as of the last load()
        self.lock = threading.RLock()

    # ------------------------------------------------------------ reading
    def _tm(self):
        return TM(self.tm_path, self.lang)

    def load(self):
        self.gl = Glossary(self.glossary_path)
        tm = self._tm()
        try:
            rows = tm.con.execute(
                "SELECT e.id, e.source, t.translation, COALESCE(t.status, 'new') AS status, t.checks, "
                "(SELECT o.origin FROM occurrences o WHERE o.entry_id = e.id ORDER BY o.origin = 'image', "
                " o.first_seen LIMIT 1) AS origin, "
                "(SELECT o.ref FROM occurrences o WHERE o.entry_id = e.id ORDER BY o.origin = 'image', "
                " o.first_seen LIMIT 1) AS ref "
                "FROM entries e LEFT JOIN translations t ON t.entry_id = e.id AND t.lang = ?", (self.lang,)).fetchall()
        finally:
            tm.close()
        ready, own, placed = {}, {}, {}
        all_packs = packs.packs(self.lang)
        # sections and reading order: from files with headings first (the ready-made file before own
        # files), then files without (an older ready-made file, a friend's file): the first one wins
        for pack in sorted(all_packs, key=lambda p: (not any(p.sections.values()), not p.ready_made)):
            for ja in pack.entries:
                if ja not in placed:
                    placed[ja] = (pack.sections.get(ja) or ("Ready-made file" if pack.ready_made
                                                            else f"From {pack.path.name}"), len(placed))
        for pack in all_packs:
            for ja, tr in pack.entries.items():
                (ready if pack.ready_made else own)[ja] = (tr, pack.path.name)
        exact = self.gl.exact_pairs(self.lang)
        self._files = (ready, own, exact)          # as loaded: refresh_line uses them
        lines = {}
        for r in rows:
            ln = Line(r["source"], entry_id=r["id"], origin=r["origin"] or "runtime", ref=r["ref"] or "",
                      memory=r["translation"] or "", memory_status=r["status"])
            self._memory_extras(ln, r)
            lines[ln.source] = ln
        for ja in set(ready) | set(own):
            if ja not in lines:
                lines[ja] = Line(ja, origin="file" if ja in own else "ready")
        rest = sorted((ln for ja, ln in lines.items() if ja not in placed), key=lambda ln: (ln.where, ln.source))
        for n, ln in enumerate(rest):
            placed[ln.source] = (NOT_PLACED.format(ln.where), len(placed) + n)
        for ln in lines.values():
            ln.ready = ready.get(ln.source, ("", ""))[0]
            ln.section, ln.order = placed[ln.source]
            self._resolve(ln, ready, own, exact)
        with self.lock:
            self.lines = lines
        return lines

    def sections(self):
        """Section headings in reading order (each once)."""
        first = {}
        for ln in list(self.lines.values()):
            if ln.section not in first or ln.order < first[ln.section]:
                first[ln.section] = ln.order
        return sorted(first, key=first.get)

    def grouped(self, pairs):
        """packs.write's sections for these (ja, translation) pairs: their lines' headings in reading
        order (texts the table doesn't have go last, sorted)."""
        at = {ja: self.lines.get(ja) for ja, _ in pairs}
        known = sorted((ln for ln in at.values() if ln is not None), key=lambda ln: ln.order)
        out = {}
        for ln in known:
            out.setdefault(ln.section, []).append(ln.source)
        return list(out.items())

    @staticmethod
    def _memory_extras(ln, r):
        ln.replaces = replaced(r["checks"]) if r["status"] == "final" else None
        ln.warnings = []
        if r["checks"] and not r["translation"]:
            try:
                ch = json.loads(r["checks"])
                ln.warnings = [f"the model failed: {e}" for e in ch.get("errors", [])][:2]
            except ValueError:
                pass

    def _file_line(self, source):
        """What the files would show for this text (own files > glossary labels > ready-made), or None."""
        ready, own, exact = self._files
        if source in own:
            return own[source][0]
        if source in exact:
            return exact[source]
        return ready[source][0] if source in ready else None

    def _resolve(self, ln, ready, own, exact):
        """What the game shows for this line and why (dictionary.table's order)."""
        st = ln.memory_status
        file_line = own[ln.source][0] if ln.source in own else exact.get(ln.source) or \
            (ready[ln.source][0] if ln.source in ready else None)
        chosen = st == "locked" or st == "final" and (ln.replaces is None or file_line is None
                                                      or ln.replaces == file_line)
        if ln.memory and chosen:
            ln.text, ln.kind, ln.file = ln.memory, ("checked" if st == "locked" else "redone"), ""
        elif ln.source in own:
            ln.text, ln.file = own[ln.source]
            ln.kind = "file"
        elif ln.source in exact:
            ln.text, ln.kind, ln.file = exact[ln.source], "glossary", ""
        elif ln.source in ready:             # machine lines as the game gets them (dictionary.py)
            text, ln.file = ready[ln.source]
            ln.text, ln.kind = polish(ln.source, text), "machine"
        elif ln.memory:
            ln.text, ln.kind, ln.file = polish(ln.source, ln.memory), "machine", ""
        else:
            ln.text, ln.kind, ln.file = "", "missing", ""
        if ln.kind in ("machine", "redone"):
            terms = self.gl.matches(ln.source, kind_of(ln))
            ln.warnings = Glossary.check(ln.text, terms, self.lang) if terms else []
        elif ln.kind != "missing":
            ln.warnings = []

    def refresh_line(self, source):
        """Re-read one line after a change (files and glossary as loaded)."""
        tm = self._tm()
        try:
            r = tm.lookup(source)
        finally:
            tm.close()
        with self.lock:
            ln = self.lines.get(source)
            if ln is None:
                ln = Line(source, order=1 << 30)
                ln.section = NOT_PLACED.format(ln.where)
            if r is not None:
                ln.entry_id, ln.memory, ln.memory_status = r["id"], r["translation"] or "", r["status"]
                self._memory_extras(ln, r)
            self._resolve(ln, *self._files)
            self.lines[source] = ln
        return ln

    def counts(self):
        out = dict.fromkeys(KINDS, 0)
        for ln in list(self.lines.values()):
            out[ln.kind] += 1
        out["glossary_warnings"] = sum(1 for ln in list(self.lines.values()) if ln.warnings and ln.kind != "missing")
        return out

    def find(self, kinds=None, text="", origin=None, term=None, disagree=False, section=None):
        """Lines matching every given filter. text: in the Japanese or the translation (case-blind);
        term: a glossary term whose Japanese the line uses; disagree: lines missing a term's form;
        section: a heading of sections()."""
        low = text.lower()
        out = []
        for ln in list(self.lines.values()):
            if kinds and ln.kind not in kinds:
                continue
            if origin and ln.where != origin:
                continue
            if section is not None and ln.section != section:
                continue
            if low and low not in ln.source.lower() and low not in ln.text.lower():
                continue
            if term is not None and not (
                    (ln.source.strip() == term.ja or term in (self.gl.label_parts(ln.source) or ()))
                    if term.kind == "label" else term in self.gl.matches(ln.source, kind_of(ln))):
                continue
            if disagree and not (ln.warnings and ln.kind in ("machine", "redone")):
                continue
            out.append(ln)
        return out

    # ------------------------------------------------------------ changing
    def _entry(self, tm, ln, origin="manual", ref="workshop"):
        if ln.entry_id is None:
            row = tm.lookup(ln.source)
            ln.entry_id = row["id"] if row else tm.add_source(ln.source, origin, ref)
        return ln.entry_id

    def edit(self, source, text, note="written in the workshop"):
        """A person's translation: checked, wins over every file."""
        text = text.strip("\r\n") if text else text
        if not text or not text.strip():
            raise ValueError("an empty translation can't be saved: use 'Use the file's line' to remove one")
        ln = self.lines.get(source) or Line(source)
        tm = self._tm()
        try:
            tm.set_translation(self._entry(tm, ln), text, "locked", "manual", note=note)
            tm.commit()
        finally:
            tm.close()
        return self.refresh_line(source)

    def check(self, sources):
        """Mark the shown translations as checked by a person (missing lines are skipped)."""
        done = 0
        tm = self._tm()
        try:
            for s in sources:
                ln = self.lines.get(s)
                if ln is None or not ln.text or ln.kind == "checked":
                    continue
                tm.set_translation(self._entry(tm, ln), ln.text, "locked", "manual", note="checked in the workshop")
                done += 1
            tm.commit()
        finally:
            tm.close()
        for s in sources:
            self.refresh_line(s)
        return done

    def uncheck(self, sources):
        """Checked → no longer protected: the text stays (as redone) until the model redoes it."""
        done = 0
        tm = self._tm()
        try:
            for s in sources:
                ln = self.lines.get(s)
                if ln is None or ln.kind != "checked":
                    continue
                tm.set_translation(ln.entry_id, ln.memory, "final", "manual", note="unchecked in the workshop",
                                   checks={"replaces": self._file_line(s)})
                done += 1
            tm.commit()
        finally:
            tm.close()
        for s in sources:
            self.refresh_line(s)
        return done

    def forget(self, sources):
        """Remove this PC's translation of these lines: the file's line shows again, or Japanese."""
        done = 0
        tm = self._tm()
        try:
            for s in sources:
                ln = self.lines.get(s)
                if ln is None or not ln.memory or ln.entry_id is None:
                    continue
                tm.clear_translation(ln.entry_id, "manual", "removed in the workshop")
                done += 1
            tm.commit()
        finally:
            tm.close()
        for s in sources:
            self.refresh_line(s)
        return done

    def translate(self, prov, sources, progress=None, cancel=None, on_line=None):
        """Translate these lines with the engine: missing ones become machine lines, others are
        redone (they then replace the file's line). Checked lines are never touched.
        progress(done, total); on_line(Line) after each one. Returns (ok, failed)."""
        todo = [self.lines[s] for s in sources if s in self.lines and self.lines[s].kind != "checked"]
        gl = self.gl
        label = f"{prov.name}:{prov.model}"
        ok = failed = 0
        tm = self._tm()
        try:
            for n, ln in enumerate(todo, 1):
                if cancel is not None and cancel.is_set():
                    break
                origin, ref = ln.origin, ln.ref
                if origin in _NO_CONTEXT:                      # no context recorded: guess the kind
                    origin = "story" if _SENTENCE.search(ln.source) else "ui"
                text, checks = pipeline.translate(prov, gl, ln.source, origin, ref)
                eid = self._entry(tm, ln, ln.origin, ln.file or "workshop")
                if text:
                    # a line nothing had is the model's like a live one; a redone line replaces the files'
                    # line of now (a newer file line wins again)
                    status = "provisional" if ln.kind == "missing" else "final"
                    if status == "final":
                        checks = dict(checks, replaces=self._file_line(ln.source))
                    tm.set_translation(eid, text, status, label, prov.name, prov.model, checks, gl.version,
                                       note="workshop")
                    ok += 1
                else:
                    tm.set_checks(eid, checks)
                    failed += 1
                tm.commit()
                self.refresh_line(ln.source)
                if on_line:
                    on_line(self.lines[ln.source])
                if progress:
                    progress(n, len(todo))
        finally:
            tm.close()
        return ok, failed

    # ------------------------------------------------------------ in
    def add_texts(self, items, origin_default="scan"):
        """Record texts found somewhere (game scan, phone): items of {text, origin, ref}. Returns
        how many were new to the memory."""
        new = 0
        tm = self._tm()
        try:
            for it in items:
                if tm.lookup(it["text"]) is None:
                    new += 1
                tm.add_source(it["text"], it.get("origin") or origin_default, (it.get("ref") or it.get("origin")
                                                                              or origin_default)[:300])
            tm.commit()
        finally:
            tm.close()
        return new

    def import_pairs(self, pairs, as_checked, name, replace_checked=False):
        """Lines from a translation file. Empty translations only add the text (to translate later).
        as_checked: a person's corrections (checked) rather than machine translations (redone). Lines
        the game already shows that way are skipped; checked lines stay unless replace_checked.
        Returns counts: texts, new_texts, changed, same, kept_checked."""
        c = {"texts": 0, "new_texts": 0, "changed": 0, "same": 0, "kept_checked": 0}
        tm = self._tm()
        try:
            for ja, tr in pairs:
                if not ja:
                    continue
                c["texts"] += 1
                ln = self.lines.get(ja)
                if ln is None and tm.lookup(ja) is None:       # not in the table yet (memory or a file)
                    c["new_texts"] += 1
                eid = tm.add_source(ja, "import", name[:300])
                tr = (tr or "").strip("\r\n")
                if not tr.strip():
                    continue
                # the same as shown, or the ready-made file's line (a phone export carries those too):
                # nothing to change
                if ln is not None and (tr == ln.text or tr == ln.ready):
                    c["same"] += 1
                    continue
                if ln is not None and ln.kind == "checked" and not replace_checked:
                    c["kept_checked"] += 1
                    continue
                tm.set_translation(eid, tr, "locked" if as_checked else "final", "manual",
                                   note=f"imported from {name}" + ("" if as_checked else " (machine)"),
                                   checks=None if as_checked else {"replaces": self._file_line(ja)})
                c["changed"] += 1
            tm.commit()
        finally:
            tm.close()
        return c

    # ------------------------------------------------------------ out
    def shown_table(self):
        return {ln.source: ln.text for ln in list(self.lines.values()) if ln.text}

    def for_phone(self):
        """What this PC shows beyond the ready-made file and the glossary (the phone has both):
        corrections, redone and new lines, the player's own files."""
        exact = self.gl.exact_pairs(self.lang)
        return sorted((ln.source, ln.text) for ln in list(self.lines.values())
                      if ln.text and ln.text not in (ln.ready, polish(ln.source, ln.ready)) and exact.get(ln.source) != ln.text
                      and ln.origin != "web")       # the phone's news pages aren't translated

    def corrections(self):
        """A person's lines only (checked): what to send to whoever makes the ready-made files."""
        return sorted((ln.source, ln.text) for ln in list(self.lines.values()) if ln.kind == "checked")

    def full(self, exclude_origins=("image", "web")):
        """Every translated game text with what the game shows (a complete translation file).
        Texts only ever seen in pictures or on news pages are left out."""
        return sorted((ln.source, ln.text) for ln in list(self.lines.values())
                      if ln.text and ln.origin not in exclude_origins)


def read_pairs(path):
    """(language or None, title, [(japanese, translation or "")]) of a translation file, keeping the
    lines without a translation (the phone app's export of the game's text has those)."""
    from .languages import BY_CODE
    header, pairs = {}, []
    for raw in Path(path).read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = raw.strip("﻿")
        if not line.strip():
            continue
        if line.lstrip().startswith("//"):
            m = packs._HEADER.match(line.strip())
            if m and not pairs:
                header.setdefault(m.group(1).strip().lower(), m.group(2))
            continue
        try:
            kv = xunity.decode(line)
        except (ValueError, IndexError):
            continue
        if kv and kv[0]:
            pairs.append((kv[0], kv[1] or ""))
    lang = header.get("language", "").strip()
    code = next((c for c in BY_CODE if c.lower() == lang.lower()), None) or packs._language_from_name(Path(path).stem)
    return code, header.get("title", ""), pairs


def summary_counts(c):
    return (f"{c['missing']:,} missing · {c['machine'] + c['redone']:,} machine · {c['checked']:,} checked"
            + (f" · {c['file']:,} from your files" if c.get("file") else ""))
