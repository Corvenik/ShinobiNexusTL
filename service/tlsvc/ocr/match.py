"""Matching what OCR read against what's already known, despite misreads.

OCR on game pictures now and then reads a wrong character (超務 for 忍務) and picks up the icon next
to a label as extra characters (口攻撃, 五(()妨害 for 攻撃 and 妨害). Before anything is sent to the
engine, a reading (normalized: letters and digits only) is matched against everything already known:

  1. exactly;
  2. without numbers or Latin letters at its edges (a number at the end is kept: の消費20 → Cost 20);
  3. a known text that makes up most of it, with at most two stray characters (口攻撃 → 攻撃);
  4. a known text of the same length with one wrong character (two for eight or more), when exactly
     one known text is that close, or exactly one of the closest is a glossary term (妨書 is one
     character from 妨害, the Disrupt role, and from a few other words: the game's term wins).
     Two wrong characters of a short text are as often a different word as a misread: 引き直し可能
     (can redraw) is two from 引き直し確認 (Reroll Confirm).
  5. a known text missing its last character, when exactly one known text is: a notification badge
     on an image button hides it (シアター with the red "new" dot on the ー reads シアタ).
"""
import re

_EDGES = re.compile(r"^[0-9A-Za-z]+|[0-9A-Za-z]+$")
_TRAILING_NUMBER = re.compile(r"[0-9]+$")
MAX_FUZZY = 12


def distance(a: str, b: str, limit: int) -> int:
    """Edit distance, or limit + 1 as soon as it's known to be larger."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur, best = [i], i
        for j, cb in enumerate(b, 1):
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            cur.append(v)
            best = min(best, v)
        if best > limit:
            return limit + 1
        prev = cur
    return prev[-1]


class Known:
    def __init__(self, table: dict, preferred=()):
        """table: normalized Japanese -> translation; preferred: normalized glossary terms."""
        self.table = table
        self.preferred = set(preferred)
        self.by_len = {}
        for key in table:
            if 2 <= len(key) <= MAX_FUZZY:
                self.by_len.setdefault(len(key), []).append(key)

    def find(self, key: str):
        """(translation, how) for a normalized reading, or (None, None)."""
        translation, how, _ = self.match(key)
        return translation, how

    def match(self, key: str):
        """(translation, how, the known text it matched) for a normalized reading, or (None, None, None)."""
        t = self.table.get(key)
        if t:
            return t, "exact", key
        number = _TRAILING_NUMBER.search(key)
        core = _EDGES.sub("", key)
        if len(core) < 2:
            return None, None, None

        def with_number(tr):
            n = number.group(0) if number else ""
            return f"{tr} {n}" if n and n not in tr else tr

        t = self.table.get(core)
        if t:
            return with_number(t), "edges", core
        for size in range(len(core) - 1, 1, -1):          # the longest known text inside it
            if len(core) - size > 2 or size < len(core) / 2:
                break
            for i in range(len(core) - size + 1):
                t = self.table.get(core[i:i + size])
                if t:
                    return with_number(t), "inside", core[i:i + size]
        if len(core) <= MAX_FUZZY:
            limit = 1 if len(core) < 8 else 2
            best, found = limit + 1, []
            for cand in self.by_len.get(len(core), ()):
                d = distance(core, cand, limit)
                if d < best:
                    best, found = d, [cand]
                elif d == best and d <= limit:
                    found.append(cand)
            if best <= limit:
                terms = [f for f in found if f in self.preferred]
                pick = found[0] if len(found) == 1 else (terms[0] if len(terms) == 1 else None)
                if pick is not None:
                    return with_number(self.table[pick]), "close", pick
        if 3 <= len(core) < MAX_FUZZY:
            cut = [k for k in self.by_len.get(len(core) + 1, ()) if k.startswith(core)]
            if len(cut) == 1:
                return with_number(self.table[cut[0]]), "close", cut[0]
        return None, None, None
