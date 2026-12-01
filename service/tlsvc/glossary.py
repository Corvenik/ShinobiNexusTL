"""Glossary: TSV with columns ja, en, kind, note, source. Lines starting with # are comments.

Names (kind "name") of one or two kanji only match on their own, not inside a longer kanji word:
響 matches in 「響、嘉神」 but not in 影響 ("influence")."""
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

_KANJI = re.compile(r"[㐀-䶿一-鿿豈-﫿々]")


def _standalone(text: str, start: int, end: int) -> bool:
    before = text[start - 1] if start > 0 else ""
    after = text[end] if end < len(text) else ""
    return not (_KANJI.match(before) or _KANJI.match(after))


@dataclass(frozen=True)
class Term:
    ja: str
    en: str
    kind: str = ""
    note: str = ""
    source: str = ""


class Glossary:
    def __init__(self, path):
        self.path = Path(path)
        raw = self.path.read_text(encoding="utf-8-sig") if self.path.exists() else ""
        self.version = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]
        self.terms = []
        for line in raw.splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            cols = (line.split("\t") + [""] * 5)[:5]
            if cols[0] == "ja" and cols[1] == "en":
                continue  # header
            if cols[0] and cols[1]:
                self.terms.append(Term(*[c.strip() for c in cols]))
        self.terms.sort(key=lambda t: len(t.ja), reverse=True)  # longest match first

    def matches(self, text: str):
        found, covered = [], text
        for t in self.terms:
            if t.ja not in covered:
                continue
            if t.kind == "name" and len(t.ja) <= 2 and _KANJI.match(t.ja[0]):
                spots = [m.start() for m in re.finditer(re.escape(t.ja), covered)
                         if _standalone(covered, m.start(), m.start() + len(t.ja))]
                if not spots:
                    continue
            found.append(t)
            covered = covered.replace(t.ja, "\0" * len(t.ja))  # don't double-count substrings
        return found

    @staticmethod
    def check(output: str, matched):
        low = output.lower()
        return [f"glossary: {t.ja} should be '{t.en}'" for t in matched if t.en.lower() not in low]
