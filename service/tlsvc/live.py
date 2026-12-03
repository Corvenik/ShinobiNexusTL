"""Live translation of text first seen in the running game.

Every miss is recorded in the translation memory right away (a short batched write). If the memory
already knows it (exactly or as a number template) the answer goes straight back; otherwise it's
queued for the engine and the result is stored as `provisional` and sent to the hook, which applies
it on screen.

Order: text still on screen (the latest text of its component) comes first, newest first, but text
that has waited longer than AGING seconds goes next, so nothing on screen starves. Text a component
has since replaced is translated after that, for when it comes back. Text typed out character by
character (one component, growing text) is debounced so only the final line is translated.

The database is never written while the engine works: other parts of the app (news pages, text in
pictures) write to it too, and a write lock held across a model call made them fail.

With no provider (dictionary-only mode), or after the provider reports an account problem or the
session's cloud request limit, new text is only recorded and stays in Japanese.

Translations that disagree with the current glossary (refresh.py) are redone when nothing else is
waiting: refresh() queues them, and each one goes to the hook like a live result.
"""
import json
import threading
import time
from collections import OrderedDict
from datetime import datetime

from . import pipeline, templating
from .db import RANK, TM
from .glossary import Glossary
from .paths import GLOSSARY, SESSIONS, TM_PATH
from .providers import ProviderError

AGING = 3.0     # seconds: text on screen waiting longer than this is translated before newer text


class LiveTranslator:
    def __init__(self, provider, reply, emit, debounce=0.3, skip_memory=(), lang="en", gave_up=None):
        self.skip_memory = set(skip_memory)   # test only: force a fresh translation for these
        self.provider = provider              # None = dictionary only
        self.lang = lang
        self.reply = reply          # reply(source, translation) -> hook
        self.emit = emit            # emit(kind, payload) -> launcher/UI
        self.gave_up = gave_up or (lambda text: None)   # gave_up(text): no translation this session
        self.debounce = debounce
        self._cv = threading.Condition()
        self._inbox = []
        self._redo = []             # (entry_id, source, origin, ref): glossary refresh, lowest priority
        self._stop = False
        self.stats = {"from_memory": 0, "translated": 0, "failed": 0, "queued": 0, "untranslated": 0,
                      "refreshed": 0}
        SESSIONS.mkdir(parents=True, exist_ok=True)
        self.log_path = SESSIONS / f"{datetime.now():%Y%m%d-%H%M%S}.jsonl"
        self.thread = threading.Thread(target=self._run, name="live-translator", daemon=True)

    def start(self):
        self.thread.start()

    def miss(self, text, via, comp):
        with self._cv:
            self._inbox.append((text, via, comp, time.monotonic()))
            self._cv.notify()

    def refresh(self, items):
        """Redo these translations (refresh.disagreeing) when nothing on screen is waiting."""
        with self._cv:
            self._redo.extend(items)
            self._cv.notify()

    def stop(self, timeout=15):
        with self._cv:
            self._stop = True
            self._cv.notify()
        self.thread.join(timeout)

    def _log(self, **event):
        event["at"] = datetime.now().isoformat(timespec="seconds")
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")

    @staticmethod
    def _known(tm, key):
        row = tm.lookup(key)
        if row and row["translation"] and RANK.get(row["status"], 0) >= 1:
            return row["translation"]
        return None

    def _answer(self, item, translation):
        if item["template"]:
            self.reply(item["template"], translation)
            self.reply(item["text"], templating.fill(translation, item["nums"]))
        else:
            self.reply(item["text"], translation)

    def _run(self):
        tm, gl = TM(TM_PATH, self.lang), Glossary(GLOSSARY)
        pending, latest_by_comp, failed = OrderedDict(), {}, set()
        seen = []                  # misses to record: one short write per round, never during a model call
        label = None
        if self.provider is not None:
            try:
                label = f"{self.provider.name}:{self.provider.model}"
            except ProviderError as e:
                self.emit("error", f"translation engine unavailable, continuing with the dictionary only: {e}")
                self.provider = None
        while True:
            redo = None
            with self._cv:
                while not self._stop and not self._inbox and not pending and not seen and \
                        not (self._redo and self.provider is not None):
                    self._cv.wait(1.0)
                if self._stop:
                    break
                inbox, self._inbox = self._inbox, []
                if not inbox and pending and not seen:
                    oldest = min(v["t"] for v in pending.values())
                    wait = oldest + self.debounce - time.monotonic()
                    if wait > 0:
                        self._cv.wait(wait)
                        inbox, self._inbox = self._inbox, []
                if not inbox and not pending and not seen and self._redo and self.provider is not None:
                    redo = self._redo.pop(0)
            try:
                if redo is not None:
                    self._refresh_one(tm, gl, label, redo)
                    continue
                for text, via, comp, t in inbox:
                    self._ingest(tm, text, via, comp, t, pending, latest_by_comp, failed, seen)
                self._record(tm, seen)
                item = self._next(pending, latest_by_comp)
                if item is not None:
                    self._translate(tm, gl, label, item, failed)
            except Exception as e:     # one bad text or a busy database must not stop live translation
                self._error(e)
        # still waiting at the end of the session: remember them, so they can be translated later
        seen.extend((k, "runtime-template" if v["template"] else "runtime", v["via"]) for k, v in pending.items())
        try:
            self._record(tm, seen)
        except Exception as e:
            self._error(e)
        tm.close()

    def _error(self, e):
        self.stats["errors"] = self.stats.get("errors", 0) + 1
        if self.stats["errors"] <= 5:
            self.emit("log", f"live translation: {type(e).__name__}: {e}")

    def _ingest(self, tm, text, via, comp, t, pending, latest_by_comp, failed, seen):
        tp = templating.templatize(text)
        template, nums = (tp if tp else (None, []))
        key = template or text
        known = None if text in self.skip_memory else self._known(tm, key)   # lookup only, no insert
        item = {"text": text, "template": template, "nums": nums, "via": via, "comp": comp, "t": t}
        if known:
            self.stats["from_memory"] += 1
            self._answer(item, known)
            return
        if key in failed:
            return
        if self.provider is None:   # dictionary only: remember the text for later, leave it as is
            failed.add(key)
            seen.append((key, "runtime-template" if template else "runtime", via))
            self.stats["untranslated"] += 1
            return
        prev = latest_by_comp.get(comp)
        if prev in pending and prev != key:
            p = pending[prev]["text"]
            if text.startswith(p) or p.startswith(text):   # typewriter: keep only the latest
                del pending[prev]
        pending[key] = item
        pending.move_to_end(key)
        latest_by_comp[comp] = key
        self.stats["queued"] = len(pending)

    @staticmethod
    def _record(tm, seen):
        """Record new texts in one short transaction (kept for the next round if the database is busy)."""
        if not seen:
            return
        for source, origin, via in seen:
            tm.add_source(source, origin, via)
        tm.commit()
        seen.clear()

    def _next(self, pending, latest_by_comp):
        """The next text to translate: on screen first (newest, unless one has waited too long),
        then text that was replaced on screen, oldest first."""
        now = time.monotonic()
        due = [(k, v) for k, v in pending.items() if v["t"] + self.debounce <= now]
        if not due:
            return None
        shown = [(k, v) for k, v in due if latest_by_comp.get(v["comp"]) == k]
        if shown:
            k, item = shown[0] if now - shown[0][1]["t"] > AGING else shown[-1]
        else:
            k, item = due[0]
        del pending[k]
        self.stats["queued"] = len(pending)
        return item

    def _refresh_one(self, tm, gl, label, redo):
        """Redo one machine translation that disagrees with the glossary; the hook gets the new one."""
        entry_id, source, origin, ref = redo
        try:
            translation, checks = pipeline.translate(self.provider, gl, source, origin, ref)
        except ProviderError as e:
            self.provider = None
            self.emit("error", f"{e} — continuing with the dictionary only")
            return
        row = tm.get(entry_id)
        if row is None or row["status"] != "provisional":   # changed meanwhile (an edit): keep that
            return
        provider, model = label.split(":", 1)
        if translation is not None and translation != row["translation"]:
            tm.set_translation(entry_id, translation, "provisional", label, provider, model, checks, gl.version,
                               note="glossary changed")
            self.stats["refreshed"] += 1
            self.reply(source, translation)
            self._log(event="refreshed", source=source, old=row["translation"], translation=translation)
        else:   # same wording, or the model failed: don't try again until the glossary changes
            tm.stamp_glossary(entry_id, gl.version)
        tm.commit()

    def _translate(self, tm, gl, label, item, failed):
        src = item["template"] or item["text"]
        if self.provider is None:   # engine stopped earlier in this session
            failed.add(src)
            self.stats["untranslated"] += 1
            return
        try:
            translation, checks = pipeline.translate(self.provider, gl, src, "runtime", item["via"])
        except ProviderError as e:
            failed.add(src)
            self.stats["failed"] += 1
            self.provider = None    # account/limit/server problem: don't keep hammering it
            self.emit("error", f"{e} — continuing with the dictionary only")
            return
        # one short write, after the engine answered
        eid = tm.add_source(src, "runtime-template" if item["template"] else "runtime", item["via"])
        if translation is None:
            failed.add(src)
            self.stats["failed"] += 1
            tm.set_checks(eid, checks)
            tm.commit()
            self._log(event="failed", source=src, checks=checks)
            self.gave_up(item["text"])     # text in pictures may read it off the screen instead
            return
        provider, model = label.split(":", 1)
        tm.set_translation(eid, translation, "provisional", label, provider, model, checks, gl.version)
        tm.commit()
        self.stats["translated"] += 1
        self._answer(item, translation)
        self._log(event="translated", source=src, translation=translation, seconds=checks["seconds"])
