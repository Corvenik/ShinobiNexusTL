"""Glossary: TSV with columns ja, en, kind, note, source, and optionally one column per other
language, named by its code (pt-BR, fr, …), holding the form to use in that language. Without
one, the model gets the English form and keeps or adapts it. Lines starting with # are comments.

A text that is exactly a glossary term is translated with the term's form, never by the model.
Terms of kind "label" apply only that way, to a whole text: short forms for tight UI labels (stat
names: 物攻 → P.ATK), while sentences keep the model's wording.

Names (kind "name") of one kanji only match on their own, not inside a longer kanji word: 響
matches in 「響、嘉神」 but not in 影響 ("influence"). Names of two kanji only match where no kanji
comes right before them: a costume or item name is the character's name followed by the item
(閃光水着…, 閃光忍装束), but 大閃光 is not Senko."""
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

_BASE = ("ja", "en", "kind", "note", "source")
# Names keep their romanization in these languages; others (Russian, Chinese) adapt them.
LATIN = {"en", "fr", "de", "es", "pt-BR", "pt-PT", "it", "nl", "id"}

_KANJI = re.compile(r"[㐀-䶿一-鿿豈-﫿々]")


def _standalone(text: str, start: int, end: int) -> bool:
    before = text[start - 1] if start > 0 else ""
    after = text[end] if end < len(text) else ""
    if _KANJI.match(before):
        return False
    return end - start >= 2 or not _KANJI.match(after)


@dataclass(frozen=True)
class Term:
    ja: str
    en: str
    kind: str = ""
    note: str = ""
    source: str = ""
    forms: tuple = ()            # ((language code, form), …) for languages other than English

    def form(self, lang: str = "en"):
        """The form to use in `lang`: English, or the language's own column; None if it has none."""
        if lang == "en":
            return self.en
        return next((f for code, f in self.forms if code.lower() == lang.lower()), None)


class Glossary:
    def __init__(self, path):
        self.path = Path(path)
        raw = self.path.read_text(encoding="utf-8-sig") if self.path.exists() else ""
        self.version = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]
        self.terms = []
        extra = []                   # language columns after the five base ones, from the header
        for line in raw.splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            # \n in a cell is a line break (a two-line label); no other escapes
            cells = [c.strip().replace("\\n", "\n") for c in line.split("\t")]
            if cells[:2] == ["ja", "en"]:
                extra = cells[len(_BASE):]
                continue  # header
            cols = (cells + [""] * len(_BASE))[:len(_BASE)]
            forms = tuple((code, f) for code, f in zip(extra, cells[len(_BASE):]) if code and f)
            if cols[0] and cols[1]:
                self.terms.append(Term(*cols, forms=forms))
        self.terms.sort(key=lambda t: len(t.ja), reverse=True)  # longest match first

    def exact(self, text: str, lang: str = "en"):
        """The glossary's translation when the whole text is a term (labels first), else None."""
        key = text.strip()
        best = None
        for t in self.terms:
            if t.ja != key:
                continue
            form = t.form(lang) or (t.en if t.kind == "name" and lang in LATIN else None)
            if form and (best is None or t.kind == "label"):
                best = form
        return best

    def exact_pairs(self, lang: str = "en"):
        """(ja, translation) for every term that has a form in `lang`, labels winning."""
        out = {}
        for t in sorted(self.terms, key=lambda t: t.kind == "label"):
            form = t.form(lang) or (t.en if t.kind == "name" and lang in LATIN else None)
            if form:
                out[t.ja] = form
        return out

    def matches(self, text: str):
        found, covered = [], text
        for t in self.terms:
            if t.kind == "label" or t.ja not in covered:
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
    def check(output: str, matched, lang: str = "en"):
        """Warnings for terms whose form for `lang` is missing from the output (terms without a
        form for that language aren't checked)."""
        low = output.lower()
        return [f"glossary: {t.ja} should be '{t.form(lang)}'" for t in matched
                if t.form(lang) and t.form(lang).lower() not in low]
