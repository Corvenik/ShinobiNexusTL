"""OCR next to a play session: watch the game window, read Japanese drawn in pictures, translate it
with the session's engine, and publish what to draw.

  scan thread       ~3 looks per second. A new picture is read once it settles (at most STABLE
                    seconds, for animated screens). While reads of an animated screen keep finding
                    the same text, it's read less and less often (up to every MAX_GAP seconds); a
                    real screen change is read at once. A translation stays up exactly while its
                    letters are where they were (still_there): an animation behind them doesn't take
                    it down or make it blink, new content over them does at once, and a read that
                    misses them (animated pictures are now and then misread) doesn't either.
                    While the game's browser (news, gacha rates) is open, nothing is read.
  translate thread  newest text first; waits while the hook has live text queued (game text first).
  publishing        on_scene(rect, labels): rect = game client area on screen (physical pixels) or
                    None to hide; labels = [(x, y, w, h, line_height, text, lines, background)] in
                    client pixels; background = (r, g, b) around the text, or None on a busy picture.

Translations come from, in order: the label already up at the same place (same letters, or a reading
a little different: a translation doesn't change between reads), everything already known
(dictionary.py, matched despite OCR misreads: match.py), then the engine, only for sentences OCR is sure
of. A short phrase nobody knows is banner or logo lettering, or a piece of it (リリース記念!,
時間限定!確定ガチャ, 水着ガチャ misread as 氷着ガチン): it shows nothing rather than an overlay on the
artwork or nonsense. The game's image buttons are labels the dictionary knows. New translations are
saved as text kind "image". The database is written only after the engine answered, in one short step.
"""
import re
import threading
import time
import traceback

import numpy as np

from .. import pipeline
from ..db import TM
from ..glossary import Glossary
from ..paths import GLOSSARY, LOGS, TM_PATH
from . import capture
from . import models as ocr_models
from .match import Known, distance
from .meiki import MeikiOCR
from .text import OwnedText, blocks, lines_from_ocr, normalize

# Pictures not worth an overlay (the player's call after testing): on the character screens the game
# already says what matters in real text (Role Support, the name and costume, the stats), and boxes
# over the role labels, the skill-type labels, the brush-drawn name and the unlock badge only clutter.
# Character names (glossary) are skipped too. Only the label itself is skipped, read with a stray icon
# character (口攻撃) or a number (秘伝忍法書解放率100%): a text that merely contains one of these words
# (回復アイテム, 攻撃力アップ, a sentence) is treated like any other.
SKIP = ("攻撃", "防御", "補助", "妨害", "回復", "通常技", "秘伝忍法", "秘伝忍法書", "解放率", "リーダースキル")

# What the engine is asked to translate: sentences, i.e. long enough and with grammar in them (the
# gacha descriptions, help pictures). Short phrases are labels: shown when known, else left alone.
SENTENCE = 8
_GRAMMAR = re.compile(r"[がをにでのはともへや]|ます|です|ない")
_DIGITS = re.compile(r"[0-9]+")

TICK = 0.33
STABLE = 0.9
SMALL = 8          # change detection on a 1/8-size copy
STILL = 1.2        # mean difference (0-255) below which the picture counts as unchanged
BIG = 6.0          # mean difference of a new screen, as opposed to an animation on the same one
MAX_GAP = 4.0      # longest pause between reads of an animated screen whose text doesn't change
BUSY = 40          # colour spread around a text above which its background counts as a busy picture
EDGE = 48          # colour step (0-255) that counts as a letter's outline (lower for faint text)
SAME = 0.6         # likeness (correlation, 0-1) of a text's outlines to those at its read: still the same
LOGO = 0.04        # line height (share of the picture's height) from which lettering counts as a logo


def sentence(key: str) -> bool:
    """A normalized reading worth the engine: a sentence rather than a label or a banner phrase."""
    return len(key) >= SENTENCE and _GRAMMAR.search(key) is not None


def strokes(frame, b, threshold=None):
    """(threshold, outlines) of a block's letters: the strength of the colour steps in its area, kept
    only where strong (letters, not the soft animation behind them). The threshold is chosen at the
    read (half the strongest steps, for faint text) and reused after."""
    if frame is None:
        return None
    crop = frame[b.y:b.y + b.h, b.x:b.x + b.w, :3].astype(np.int16)
    if crop.shape[0] < 4 or crop.shape[1] < 4:
        return None
    gx = np.abs(np.diff(crop, axis=1)).max(axis=2)[:-1, :]
    gy = np.abs(np.diff(crop, axis=0)).max(axis=2)[:, :-1]
    steps = np.maximum(gx, gy)
    if threshold is None:
        threshold = max(24, min(EDGE, int(np.percentile(steps, 95)) // 2))
    return threshold, np.where(steps > threshold, steps, 0).astype(np.float32)


def _likeness(a, b) -> float:
    a = a - a.mean()
    b = b - b.mean()
    d = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum()) / d if d > 0 else 0.0


def still_there(was, frame, b):
    """True while a text's letter outlines are the ones of its read (a pixel of jitter allowed),
    whatever changes behind them; False when the text is gone, moved or replaced, even by other text
    of the same size; None when it can't tell (no picture, or too faint to have outlines)."""
    if was is None or frame is None:
        return None
    threshold, before = was
    if int((before > 0).sum()) < 12:
        return None
    now = strokes(frame, b, threshold)
    if now is None or now[1].shape != before.shape:
        return False
    now = now[1]
    if _likeness(before, now) >= SAME:
        return True
    h, w = before.shape
    core = before[1:h - 1, 1:w - 1]
    return any(_likeness(core, now[1 + dy:h - 1 + dy, 1 + dx:w - 1 + dx]) >= SAME
               for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx)


def over_game(screen_rects, client) -> bool:
    """Some of the game's browser windows (news, gacha rates) are shown over its picture."""
    cx, cy, cw, ch = client
    return any(min(x + w, cx + cw) > max(x, cx) and min(y + h, cy + ch) > max(y, cy) for x, y, w, h in screen_rects)


def outside(lines, screen_rects, client):
    """Lines that aren't in the game's web browser (its pages are translated in the page itself)."""
    if not screen_rects:
        return lines
    cx, cy = client[0], client[1]
    rects = [(x - cx, y - cy, w, h) for x, y, w, h in screen_rects]

    def inside(ln):
        mx, my = ln.x + ln.w / 2, ln.y + ln.h / 2
        return any(x <= mx <= x + w and y <= my <= y + h for x, y, w, h in rects)

    return [ln for ln in lines if not inside(ln)]


def overlap(a, b) -> float:
    """Intersection over union of two blocks' boxes."""
    w = min(a.x + a.w, b.x + b.w) - max(a.x, b.x)
    h = min(a.y + a.h, b.y + b.h) - max(a.y, b.y)
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / (a.w * a.h + b.w * b.h - inter)


def background(frame, b):
    """(r, g, b) just around a block of text, or None when that's a busy picture."""
    h, w = frame.shape[:2]
    pad = max(2, b.line_height // 6)
    x0, y0, x1, y1 = max(0, b.x - pad), max(0, b.y - pad), min(w, b.x + b.w + pad), min(h, b.y + b.h + pad)
    parts = [frame[y0:b.y, x0:x1, :3], frame[b.y + b.h:y1, x0:x1, :3],
             frame[b.y:b.y + b.h, x0:b.x, :3], frame[b.y:b.y + b.h, b.x + b.w:x1, :3]]
    ring = np.concatenate([p.reshape(-1, 3) for p in parts if p.size]) if any(p.size for p in parts) else None
    if ring is None or not len(ring):
        return None
    med = np.median(ring, axis=0)
    if float(np.abs(ring.astype(np.int16) - med).mean()) > BUSY:
        return None
    blue, green, red = (int(v) for v in med)          # frames are BGRA
    return red, green, blue


class OcrSession:
    def __init__(self, pid, lang, provider=None, owned: OwnedText = None, live=None, on_scene=None, emit=None):
        self.pid, self.lang, self.provider = pid, lang, provider
        self.owned = owned if owned is not None else OwnedText()
        self.live = live
        self.on_scene = on_scene or (lambda rect, labels: None)
        self.emit = emit or (lambda kind, p=None: None)
        self.stats = {"reads": 0, "translated": 0, "from_dictionary": 0, "left_to_hook": 0}
        self.capture_mode = "window"  # "screen" if the game window gives no picture of its own
        self._stop = threading.Event()
        self._visible = threading.Event()
        self._visible.set()
        self._cv = threading.Condition()
        self._lock = threading.Lock()
        self._pending = {}           # key -> block (insertion order = age)
        self._cache = {}             # key -> translation
        self._failed = set()
        self._scene = []             # blocks of the last read
        self._hidden = set()         # keys whose area changed since the last read
        self._rect = None
        self._threads = []
        self._gap, self._last_read, self._last_keys = 0.0, 0.0, None
        self._dictionary = {}
        self._known = Known({})
        self._skip = {normalize(w) for w in SKIP}

    # ---------- lifecycle ----------
    def start(self):
        for target, name in ((self._scan_loop, "ocr-scan"), (self._translate_loop, "ocr-translate")):
            t = threading.Thread(target=target, name=name, daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self, timeout=5):
        self._stop.set()
        with self._cv:
            self._cv.notify_all()
        for t in self._threads:
            t.join(timeout)
        self.on_scene(None, [])

    def set_visible(self, visible: bool):
        (self._visible.set if visible else self._visible.clear)()
        if not visible:
            self.on_scene(None, [])

    # ---------- publishing ----------
    def labels(self):
        """The translations of the last read, as overlay labels (also for screenshots)."""
        with self._lock:
            return [(b.x, b.y, b.w, b.h, b.line_height, self._cache[b.key], len(b.lines), b.bg) for b in self._scene
                    if b.key in self._cache and b.key not in self._hidden]

    def _publish(self):
        labels = self.labels()
        with self._lock:
            rect = self._rect
        self.on_scene(rect if labels else None, labels)

    # ---------- reading the screen ----------
    def _grab(self, hwnd, rect):
        if self.capture_mode == "window":
            frame = capture.grab_window(hwnd, rect)
            if frame is not None:
                return frame
            self.capture_mode = "screen"
            self.emit("log", "Text in pictures: the game window gives no picture of its own; reading its screen area")
        return capture.grab(rect)

    def _scan_loop(self):
        try:
            self._dictionary = self._load_dictionary()
            glossary = Glossary(GLOSSARY).terms
            terms = {normalize(t.ja) for t in glossary}
            self._known = Known(self._dictionary, {t for t in terms if t in self._dictionary})
            self._skip |= {normalize(t.ja) for t in glossary if t.kind == "name"}
            ocr = MeikiOCR(*ocr_models.paths())
        except Exception as e:
            self.emit("log", f"Text in pictures unavailable: {e}")
            return
        hwnd, last_small, read_small, moving_since = None, None, None, None
        while not self._stop.wait(TICK):
            try:
                if not self._visible.is_set():
                    continue
                if not hwnd or capture.client_rect(hwnd) is None:
                    hwnd = capture.find_game_window(self.pid)
                rect = capture.client_rect(hwnd) if hwnd else None
                if rect is None or not capture.game_in_front(self.pid):
                    with self._lock:
                        self._rect = None
                    self.on_scene(None, [])
                    last_small = read_small = None     # read again when the game is back in front
                    continue
                if over_game(capture.browser_rects(hwnd), rect):
                    # the news (or another page) is open: its text is translated in the page, and around
                    # it are the news screen's banners. Nothing is read until it's closed.
                    with self._lock:
                        self._rect, self._scene, self._hidden = rect, [], set()
                    self.on_scene(None, [])
                    last_small = read_small = None
                    continue
                frame = self._grab(hwnd, rect)
                small = frame[::SMALL, ::SMALL, :3].astype(np.int16)
                same_size = read_small is not None and read_small.shape == small.shape
                self._hide_changed(frame)
                with self._lock:
                    self._rect = rect
                change = float(np.abs(small - read_small).mean()) if same_size else 255.0
                moving = last_small is None or last_small.shape != small.shape or \
                    np.abs(small - last_small).mean() > STILL
                last_small = small
                now = time.monotonic()
                if change <= STILL or (change < BIG and now - self._last_read < self._gap):
                    moving_since = None                # same picture, or the same animated screen
                    self._publish()
                    continue
                if moving:
                    moving_since = moving_since or now
                    if now - moving_since < STABLE:
                        self._publish()
                        continue
                moving_since = None
                results = ocr.run_ocr(np.ascontiguousarray(frame[:, :, :3]))
                read_small, self._last_read = small, time.monotonic()
                self.stats["reads"] += 1
                lines = outside(lines_from_ocr(results), capture.browser_rects(hwnd), rect)
                mine = blocks(lines, self.owned)
                for b in mine:
                    b.bg = background(frame, b)
                    b.strokes = strokes(frame, b)
                keys = frozenset(b.key for b in mine)
                self._gap = min(MAX_GAP, max(STABLE, self._gap * 2)) if keys == self._last_keys else 0.0
                self._last_keys = keys
                self.stats["left_to_hook"] += len(lines) - sum(len(b.lines) for b in mine)
                self._take(mine, frame)
            except Exception:
                self._log_error()

    def _hide_changed(self, frame):
        """Hide the translations whose letters are no longer where they were (still_there). Only the
        scan thread changes the scene, so it's read without holding the lock for the pixel work."""
        scene = [b for b in self._scene if b.key in self._cache]
        hidden = {b.key for b in scene if still_there(b.strokes, frame, b) is False}
        with self._lock:
            self._hidden = hidden

    def _take(self, found, frame=None):
        with self._lock:
            before = [p for p in self._scene if p.key in self._cache]
            scene, kept = [], set()
            for b in found:
                p, how = self._same_place(b, before, frame)
                if how == "pixels":       # the label that's up: its letters haven't moved, keep it as it is
                    if id(p) not in kept:
                        kept.add(id(p))
                        scene.append(p)
                    continue
                scene.append(b)
                if b.key in self._cache or b.key in self._failed:
                    continue
                if how == "text":         # the same label read a little differently: keep its translation
                    self._cache[b.key] = self._cache[p.key]
                    b.bg = p.bg
                    continue
                known, how, matched = self._known.match(b.key)
                if matched in self._skip or self._skipped(b.key):
                    self._failed.add(b.key)   # not worth an overlay (SKIP)
                    continue
                if known and how != "exact" and (self._logo(b, frame) or (how == "close" and not b.reliable
                                                                          and len(b.key) < 4)):
                    known = None   # a guess on logo lettering, or on a short uncertain reading: no label
                if known:
                    self._cache[b.key] = known
                    self.stats["from_dictionary"] += 1
                elif self.provider is not None and b.reliable and sentence(b.key):
                    self._pending.pop(b.key, None)
                    self._pending[b.key] = b
                else:
                    # a misread, or a short phrase nobody knows (banner or logo lettering): nothing
                    # rather than nonsense or a box over the artwork
                    self._failed.add(b.key)
            # a translation stays up while its letters are there, even when this read missed them
            showing = [b for b in scene if b.key in self._cache or b.key in self._pending]
            for p in before:
                if id(p) not in kept and not any(overlap(p, b) > 0 for b in showing) \
                        and still_there(p.strokes, frame, p) is True:
                    scene.append(p)
            self._scene, self._hidden = scene, set()
        with self._cv:
            self._cv.notify()
        self._publish()

    @staticmethod
    def _logo(b, frame) -> bool:
        """Lettering this big is a logo or a title drawn in the picture (チュートリアルガチャ on a
        banner, read as ガチャン): shown only when read exactly as a known text, like the 忍務 button."""
        return frame is not None and b.line_height >= LOGO * frame.shape[0]

    def _skipped(self, key):
        """The reading is a skipped word (or several), give or take one stray character (the role icon
        read as 口 in 口攻撃) and numbers (秘伝忍法書解放率100%); 回復アイテム is not."""
        rest = key
        for w in sorted(self._skip, key=len, reverse=True):
            rest = rest.replace(w, "")
        return rest != key and len(_DIGITS.sub("", rest)) <= 1

    def _same_place(self, b, before, frame):
        """(label, how) for a label already up where b was read: "pixels" when its letters are still
        exactly there (whatever OCR made of them this time), "text" when b reads nearly the same."""
        for p in before:
            if overlap(b, p) < 0.5:
                continue
            if still_there(p.strokes, frame, p) is True:
                return p, "pixels"
            limit = max(1, len(p.key) // 3)
            if distance(b.key, p.key, limit) <= limit:
                return p, "text"
        return None, None

    def _load_dictionary(self):
        """Everything already known (dictionary.py), keyed by normalized Japanese."""
        from ..dictionary import table
        out = {}
        for ja, tr in table(self.lang, skip_pictures=True).items():
            key = normalize(ja)
            if len(key) >= 2:
                out[key] = tr
        return out

    # ---------- translating ----------
    def _translate_loop(self):
        tm, gl = TM(TM_PATH, self.lang), Glossary(GLOSSARY)
        try:
            while not self._stop.is_set():
                with self._cv:
                    while not self._stop.is_set() and not self._pending:
                        self._cv.wait(1.0)
                    if self._stop.is_set():
                        break
                # the hook's live text goes first
                while self.live is not None and self.live.stats.get("queued", 0) > 0 and not self._stop.wait(0.2):
                    pass
                with self._lock:
                    if not self._pending:
                        continue
                    key, block = self._pending.popitem()        # newest first
                    visible = any(b.key == key for b in self._scene)
                if not visible or key in self._cache:
                    continue
                try:
                    text = self._translate(tm, gl, block)
                except Exception as e:     # one picture's text must not stop the others
                    self.emit("log", f"Text in pictures: translation failed: {type(e).__name__}: {e}")
                    text = None
                with self._lock:
                    if text:
                        self._cache[key] = text
                        self.stats["translated"] += 1
                    else:
                        self._failed.add(key)
                self._publish()
        finally:
            tm.close()

    def _translate(self, tm, gl, block):
        row = tm.lookup(block.text)
        if row and row["translation"] and any(o["origin"] != "image" for o in tm.occurrences(row["id"])):
            return row["translation"]      # game text the dictionary knows (an earlier picture reading isn't reused)
        # the engine first, then one short write
        text, checks = pipeline.translate(self.provider, gl, block.text, "image", "ocr")
        eid = tm.add_source(block.text, "image", "ocr")
        if text:
            label = f"{self.provider.name}:{self.provider.model}"
            tm.set_translation(eid, text, "provisional", label, self.provider.name, self.provider.model,
                               checks, gl.version)
        else:
            tm.set_checks(eid, checks)
        tm.commit()
        return text

    def _log_error(self):
        try:
            LOGS.mkdir(parents=True, exist_ok=True)
            with open(LOGS / "ocr.log", "a", encoding="utf-8") as f:
                f.write(traceback.format_exc() + "\n")
        except OSError:
            pass
