"""Live translation of text first seen in the running game.

Every miss is recorded in the translation memory. If the memory already knows it (exactly or as a
number template) the answer goes straight back; otherwise it's queued for the local model, newest
first, and the result is stored as `provisional` and sent to the hook, which applies it on screen.
Text typed out character by character (one component, growing text) is debounced so only the
final line is translated.

With no provider (dictionary-only mode), or after the provider reports an account problem or the
session's cloud request limit, new text is only recorded and stays in Japanese.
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


class LiveTranslator:
    def __init__(self, provider, reply, emit, debounce=0.3, skip_memory=(), lang="en"):
        self.skip_memory = set(skip_memory)   # test only: force a fresh translation for these
        self.provider = provider              # None = dictionary only
        self.lang = lang
        self.reply = reply          # reply(source, translation) -> hook
        self.emit = emit            # emit(kind, payload) -> launcher/UI
        self.debounce = debounce
        self._cv = threading.Condition()
        self._inbox = []
        self._stop = False
        self.stats = {"from_memory": 0, "translated": 0, "failed": 0, "queued": 0, "untranslated": 0}
        SESSIONS.mkdir(parents=True, exist_ok=True)
        self.log_path = SESSIONS / f"{datetime.now():%Y%m%d-%H%M%S}.jsonl"
        self.thread = threading.Thread(target=self._run, name="live-translator", daemon=True)

    def start(self):
        self.thread.start()

    def miss(self, text, via, comp):
        with self._cv:
            self._inbox.append((text, via, comp, time.monotonic()))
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
        last_commit = time.monotonic()
        label = None
        if self.provider is not None:
            try:
                label = f"{self.provider.name}:{self.provider.model}"
            except ProviderError as e:
                self.emit("error", f"translation engine unavailable, continuing with the dictionary only: {e}")
                self.provider = None
        while True:
            with self._cv:
                while not self._stop and not self._inbox and not pending:
                    self._cv.wait(1.0)
                if self._stop:
                    break
                inbox, self._inbox = self._inbox, []
                if not inbox and pending:
                    oldest = min(v["t"] for v in pending.values())
                    wait = oldest + self.debounce - time.monotonic()
                    if wait > 0:
                        self._cv.wait(wait)
                        inbox, self._inbox = self._inbox, []
            for text, via, comp, t in inbox:
                self._ingest(tm, text, via, comp, t, pending, latest_by_comp, failed)
            now = time.monotonic()
            due = [k for k, v in pending.items() if v["t"] + self.debounce <= now]
            if due:
                key = due[-1]                      # newest first: the current screen matters most
                item = pending.pop(key)
                self.stats["queued"] = len(pending)
                self._translate(tm, gl, label, item, failed)
            if time.monotonic() - last_commit > 2:
                tm.commit()
                last_commit = time.monotonic()
        tm.close()

    def _ingest(self, tm, text, via, comp, t, pending, latest_by_comp, failed):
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
            tm.add_source(key, "runtime-template" if template else "runtime", via)
            self.stats["untranslated"] += 1
            return
        prev = latest_by_comp.get(comp)
        if prev in pending:
            p = pending[prev]["text"]
            if text.startswith(p) or p.startswith(text):   # typewriter: keep only the latest
                del pending[prev]
        pending[key] = item
        pending.move_to_end(key)
        latest_by_comp[comp] = key
        self.stats["queued"] = len(pending)

    def _translate(self, tm, gl, label, item, failed):
        src = item["template"] or item["text"]
        tm.add_source(src, "runtime-template" if item["template"] else "runtime", item["via"])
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
        row = tm.lookup(src)
        if translation is None:
            failed.add(src)
            self.stats["failed"] += 1
            tm.set_checks(row["id"], checks)
            self._log(event="failed", source=src, checks=checks)
            return
        provider, model = label.split(":", 1)
        tm.set_translation(row["id"], translation, "provisional", label, provider, model, checks, gl.version)
        self.stats["translated"] += 1
        self._answer(item, translation)
        self._log(event="translated", source=src, translation=translation, seconds=checks["seconds"])
