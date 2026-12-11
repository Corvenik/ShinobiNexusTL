"""Glossary: TSV with columns ja, en, kind, note, source, and optionally one column per other
language, named by its code (pt-BR, fr, …), holding the form to use in that language. Without
one, the model gets the English form and keeps or adapts it. Lines starting with # are comments.

A text that is exactly a glossary term is translated with the term's form, never by the model.
Terms of kind "label" apply only that way, to a whole text: short forms for tight UI labels (stat
names: 物攻 → P.ATK), while sentences keep the model's wording. A text the game puts together from
labels only (a stat and its attribute: 物攻 (陰)) is a label too: P.ATK (Yin), not "physical attack
(Yin)", which ran past its tag on the Ninja Beast Scroll. Terms of kind "stat" apply in
menus, skills and item texts but not in story dialogue (体力 is HP on a stat panel, "stamina" or
"strength" when a character talks).

Names (kind "name") of one kanji only match on their own, not inside a longer kanji word: 響
matches in 「響、嘉神」 but not in 影響 ("influence"); followed by kana, only before a particle or a
form of address (響は, 祈ちゃん), not as a word of its own (響く "to echo", 祈り "a prayer"). Names of
two kanji only match where no kanji comes right before them: a costume or item name is the
character's name followed by the item (閃光水着…, 閃光忍装束), but 大閃光 is not Senko. Names in
katakana don't match inside a longer katakana word (サラ is not in サラサラ, "silky"), and neither
does any katakana term (スパ is not in スパイ). Other one-kanji terms don't match right after a
kanji (銭 is in 銭忍務 but not in 金銭 "money"; 毒 is not in 解毒 "antidote")."""
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

_BASE = ("ja", "en", "kind", "note", "source")
# Names keep their romanization in these languages; others (Russian, Chinese) adapt them.
LATIN = {"en", "fr", "de", "es", "pt-BR", "pt-PT", "it", "nl", "id"}
# where a text is dialogue or narration (stat terms don't apply there)
PROSE = {"story", "home", "choice", "speaker"}

_KANJI = re.compile(r"[㐀-䶿一-鿿豈-﫿々]")


_KATAKANA = re.compile(r"[ァ-ヺー]")
_HIRAGANA = re.compile(r"[ぁ-ゖ]")
# after a one-kanji name: a particle or a form of address; other kana make it a word (響く, 祈り).
# くん before で/だ is the verb (響くんですよね "it resonates"), not the honorific.
_AFTER_NAME = re.compile(r"(?:は|が|を|に|の|と|も|へ|や|で|よ|ね|さん|ちゃん|くん(?![でだ])|様|さま|先輩)")
# what joins labels into one label: 物攻 (陰), 物攻・物防, 物攻/物防
_JOINERS = re.compile(r"[\s()（）\[\]［］・/／]*")


def _katakana(word: str) -> bool:
    return bool(word) and all(_KATAKANA.match(c) for c in word)


def _standalone(text: str, start: int, end: int) -> bool:
    before = text[start - 1] if start > 0 else ""
    after = text[end] if end < len(text) else ""
    if _katakana(text[start:end]):
        return not _KATAKANA.match(before) and not _KATAKANA.match(after)
    if _KANJI.match(before):
        return False
    if end - start >= 2:
        return True
    if _KANJI.match(after):
        return False
    return not _HIRAGANA.match(after) or bool(_AFTER_NAME.match(text, end))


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

    def label_parts(self, text: str):
        """The label terms of a text made of labels only, joined by brackets, dots or slashes (物攻 (陰),
        a stat with its attribute as the game's panels show it), else None. A text that is exactly one
        term isn't put together: exact() has it."""
        rest, found = text, []
        for t in self.terms:                       # longest first
            if t.kind == "label" and t.ja in rest:
                found.append(t)
                rest = rest.replace(t.ja, "\0")    # nothing matches across a term taken out
        if not found or not _JOINERS.fullmatch(rest.replace("\0", "")) or \
                (len(found) == 1 and text.strip() == found[0].ja):
            return None
        return found

    def matches(self, text: str, origin: str = None):
        """The terms a text uses. origin: how the text was found (pipeline origins); terms of kind
        "stat" (体力 = HP) don't apply to story dialogue, where the word means what it says
        (体力を消耗 "worn out"). A text put together from labels uses those labels (label_parts)."""
        parts = self.label_parts(text)
        if parts is not None:
            return parts
        found, covered = [], text
        prose = origin in PROSE
        for t in self.terms:
            if t.kind == "label" or t.ja not in covered or (prose and t.kind == "stat"):
                continue
            # a short kanji name, or any katakana term, must stand on its own (スパ is not in スパイ)
            if t.kind == "name" and len(t.ja) <= 2 and _KANJI.match(t.ja[0]) or _katakana(t.ja):
                spots = [m.start() for m in re.finditer(re.escape(t.ja), covered)
                         if _standalone(covered, m.start(), m.start() + len(t.ja))]
                if not spots:
                    continue
            elif len(t.ja) == 1 and _KANJI.match(t.ja):
                # a one-kanji word isn't that word right after another kanji (銭 is not in 金銭 "money")
                if all(m.start() and _KANJI.match(covered[m.start() - 1])
                       for m in re.finditer(re.escape(t.ja), covered)):
                    continue
            found.append(t)
            covered = covered.replace(t.ja, "\0" * len(t.ja))  # don't double-count substrings
        return found

    @staticmethod
    def check(output: str, matched, lang: str = "en"):
        """Warnings for terms whose form for `lang` is missing from the output (terms without a
        form for that language aren't checked; a name keeps its English spelling in Latin-script
        languages, as exact() uses it). Plurals count: Missions, Missões, Almas Shinovi."""
        low = output.lower()
        out = []
        for t in matched:
            form = t.form(lang) or (t.en if t.kind == "name" and lang in LATIN else None)
            if not form:
                continue
            if t.kind == "name":   # a whole word: "Hirano" is not "Hira"
                used = re.search(r"(?<![^\W\d_])" + re.escape(form.lower()) + r"(?![^\W\d_])", low)
            else:
                used = _uses(low, form.lower(), lang)
            if not used:
                out.append(f"glossary: {t.ja} should be '{form}'")
        return out


def _uses(text: str, form: str, lang: str) -> bool:
    if form in text:
        return True
    if not lang.lower().startswith("pt"):
        return False
    words = []
    for w in form.split():
        if w.endswith("ão"):
            words.append(re.escape(w[:-2]) + "(?:ão|ões|ães|ãos)")
        elif w.endswith("l") and len(w) > 2:
            words.append(re.escape(w[:-1]) + "(?:l|is)")
        elif w.endswith("m") and len(w) > 2:
            words.append(re.escape(w[:-1]) + "(?:m|ns)")
        else:
            words.append(re.escape(w) + "(?:e?s)?")
    return re.search(r"\s+".join(words), text) is not None
