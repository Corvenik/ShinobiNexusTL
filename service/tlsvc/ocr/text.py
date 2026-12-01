"""What OCR may translate, and how its lines are grouped.

OwnedText: Japanese the game is showing as text right now without a translation yet (the hook's
misses, news paragraphs waiting for theirs). OCR never translates a line that comes from one of them:
it is matched per source string with character trigrams, so OCR misreads and lines split by wrapping
still match. Once a text is translated it's released: it then shows in English, so Japanese OCR finds
with the same words is a picture (the Gacha button while a news title mentions ガチャ). Short lines
only match a whole owned text, never a piece of a longer one.

blocks(): keeps lines that are really Japanese, drops owned ones, and joins the lines of a paragraph so
they are translated together. A block is "reliable" when every character was read confidently:
stylised banner lettering is often misread, and a misread is only used if it matches a known text.
"""
import re
import statistics
import threading
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass

_TAG = re.compile(r"<[^<>\n]{1,80}>")
_FMT = re.compile(r"\{\d+(?::[^{}]*)?\}")
_JP = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uff66-\uff9f]")
_END = "。！？!?」』）)…"


def normalize(text: str) -> str:
    """Letters and digits only (kana and kanji count as letters), full-width folded."""
    text = _FMT.sub("", _TAG.sub("", unicodedata.normalize("NFKC", text)))
    return "".join(ch for ch in text if ch.isalnum())


def _grams(norm: str, n: int = 3):
    if len(norm) < n:
        return {norm} if norm else set()
    return {norm[i:i + n] for i in range(len(norm) - n + 1)}


SHORT = 6          # a line this short only matches a whole owned text


class OwnedText:
    """Thread-safe: the hook and page threads add and release, the OCR thread asks."""

    MAX_POSTINGS = 3000   # a trigram in more texts than this is too common to tell sources apart

    def __init__(self):
        self._lock = threading.Lock()
        self._texts = []                  # normalized
        self._ids = {}                    # normalized -> id, while owned
        self._post = defaultdict(list)    # trigram -> text ids

    def add(self, text: str):
        norm = normalize(text)
        if len(norm) < 2:
            return
        with self._lock:
            if norm in self._ids:
                return
            tid = len(self._texts)
            self._texts.append(norm)
            self._ids[norm] = tid
            for g in _grams(norm):
                post = self._post[g]
                if len(post) <= self.MAX_POSTINGS:
                    post.append(tid)

    def discard(self, text: str):
        """The text got its translation: it's English on screen now, so it no longer hides pictures."""
        with self._lock:
            self._ids.pop(normalize(text), None)

    def __len__(self):
        return len(self._ids)

    def owns(self, line: str, threshold: float = 0.6) -> bool:
        """True when the line is (a piece of) text the game shows untranslated as text."""
        norm = normalize(line)
        if not norm:
            return False
        with self._lock:
            if norm in self._ids:
                return True
            if len(norm) < SHORT:
                return False
            alive = set(self._ids.values())
            recent = [t for t in self._texts[-200:] if self._ids.get(t) is not None]
            if any(norm in t for t in recent):                   # recent, exact: the common case
                return True
            counts, usable = Counter(), 0
            for g in _grams(norm):
                post = self._post.get(g)
                if post is None:
                    usable += 1                                  # a trigram no owned text has
                    continue
                if len(post) > self.MAX_POSTINGS:
                    continue
                usable += 1
                counts.update(set(post) & alive)
            if not usable or not counts:
                return False
            return counts.most_common(1)[0][1] / usable >= threshold


@dataclass
class Line:
    text: str
    x: int
    y: int
    w: int
    h: int
    vertical: bool = False
    reliable: bool = True        # every Japanese character read with confidence (see RELIABLE)


@dataclass
class Block:
    lines: list
    text: str
    key: str
    x: int
    y: int
    w: int
    h: int
    line_height: int
    vertical: bool = False
    bg: tuple = None             # (r, g, b) around the text, for an overlay box that blends in
    reliable: bool = True
    strokes: tuple = None        # (threshold, outlines) of its letters at the read (session.strokes)


def japanese(text: str, confidences=()) -> bool:
    jp = len(_JP.findall(text))
    visible = sum(1 for c in text if not c.isspace())
    if jp < 2 or jp < 0.5 * visible:
        return False
    return not confidences or statistics.fmean(confidences) >= 0.45


# Measured on the game's screens: correctly read labels have every character at 0.71 or more (most
# above 0.9); misread stylised lettering always has one below 0.55 (氷着ガチや for 水着ガチャ: 0.38).
RELIABLE = 0.6


def lines_from_ocr(results) -> list:
    out = []
    for r in results:
        text = r.get("text", "")
        jp_conf = [c["conf"] for c in r.get("chars", []) if _JP.match(c["char"])]
        if not japanese(text, jp_conf):
            continue
        x1, y1, x2, y2 = r["bbox"]
        out.append(Line(text, x1, y1, x2 - x1, y2 - y1, bool(r.get("is_vertical")),
                        not jp_conf or min(jp_conf) >= RELIABLE))
    return out


def _joins(a: Line, b: Line) -> bool:
    """b continues the paragraph that ends with a (horizontal text)."""
    if a.vertical or b.vertical:
        return False
    hmax = max(a.h, b.h)
    if abs(a.h - b.h) > 0.35 * hmax:
        return False
    gap = b.y - (a.y + a.h)
    if gap < -0.3 * hmax or gap > 0.9 * hmax:
        return False
    overlap = min(a.x + a.w, b.x + b.w) - max(a.x, b.x)
    return overlap >= 0.5 * min(a.w, b.w) or abs(a.x - b.x) <= hmax


def blocks(lines, owned: OwnedText = None) -> list:
    keep = [ln for ln in lines if owned is None or not owned.owns(ln.text)]
    keep.sort(key=lambda ln: (ln.y, ln.x))
    groups = []
    for ln in keep:
        for g in groups:
            if _joins(g[-1], ln):
                g.append(ln)
                break
        else:
            groups.append([ln])
    out = []
    for g in groups:
        width = max(ln.x + ln.w for ln in g) - min(ln.x for ln in g)
        parts = [g[0].text]
        for prev, ln in zip(g, g[1:]):
            # a line that ends a sentence or stops short ends its own line; otherwise it wrapped
            short = prev.w < 0.7 * width
            parts.append(("\n" if prev.text.rstrip().endswith(tuple(_END)) or short else "") + ln.text)
        text = "".join(parts)
        x = min(ln.x for ln in g)
        y = min(ln.y for ln in g)
        out.append(Block(g, text, normalize(text), x, y, max(ln.x + ln.w for ln in g) - x,
                         max(ln.y + ln.h for ln in g) - y, int(statistics.median(ln.h for ln in g)), g[0].vertical,
                         reliable=all(ln.reliable for ln in g)))
    return out
