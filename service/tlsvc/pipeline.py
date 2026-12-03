"""One translation pipeline for the CLI, bulk preparation and live play:
mask markup -> provider -> restore + verify -> glossary check, with one deterministic retry.
Markup that wraps the whole text is set aside and put back after translation. When the model keeps
getting a line with <br> wrong, the line is retried with ordinary line breaks instead, which the
game's text renderer shows the same way (other markup stays protected). As a last resort, a line is
translated without its colours and sizes (icons, line breaks and placeholders stay)."""
import re
import time

from .glossary import Glossary
from .protect import outer_markup, protect, restore, tidy_spaces
from .providers import EmptyOutput, unwrap_quotes


_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)
# formatting tags (colour, style, size, spacing…), not icons (<sprite …>) or line breaks
_STYLING = re.compile(r"<(?!/?(?:sprite|br)\b)[^<>\n]{1,80}>", re.IGNORECASE)
# furigana drawn as markup: the word, a step back, then its reading small and raised
# (妖魔<space=-2em><voffset=1em><size=40%><mspace=1.67em>ようま</mspace></size></voffset>). Only the word is
# translated: with the markup the model kept 妖魔 and spelled out the reading over the English.
_RUBY = re.compile(r"(?:<line-height=[\d.]+%>)?([^<]*)<space=-?[\d.]+em><voffset=-?[\d.]+em><size=[\d.]+%>"
                   r"<mspace=[\d.]+em>[^<]*</mspace></size></voffset>", re.IGNORECASE)


def translate(prov, gl: Glossary, src: str, origin: str, ref: str):
    """Return (translation or None, checks dict). None means: do not use (checks say why)."""
    text, checks = _route(prov, gl, src, origin, ref)
    return (tidy_spaces(text) if text else text), checks


def _route(prov, gl: Glossary, src: str, origin: str, ref: str):
    exact = gl.exact(src, getattr(getattr(prov, "target", None), "code", "en"))
    if exact:   # the whole text is a glossary term or label: its form, not the model's
        return exact, {"errors": [], "warnings": [], "seconds": 0.0, "attempts": 0, "glossary": True}
    if _RUBY.search(src):
        return _route(prov, gl, _RUBY.sub(r"\1", src), origin, ref)
    if origin == "story" and (_BR.search(src) or "\n" in src):
        # story lines wrap by themselves in the game's box (the hook drops their Japanese line breaks
        # too): the model gets the sentence whole instead of guessing where a break goes in English
        return _route(prov, gl, _BR.sub("", src).replace("\n", ""), origin, ref)
    head, core, tail = outer_markup(src)
    if head:
        text, checks = _route(prov, gl, core, origin, ref)
        return (head + text + tail if text is not None else None), checks
    text, checks = _translate(prov, gl, src, origin, ref)
    if text is None and _BR.search(src):
        # the model keeps losing a <br> (real case: a skill description with highlighted numbers):
        # ordinary line breaks look the same in the game, and the other markup stays protected
        plain, retry = _translate(prov, gl, _BR.sub("\n", src), origin, ref)
        if plain is not None:
            retry["warnings"] = retry.get("warnings", []) + ["<br> markers became line breaks"]
            retry["attempts"] = checks.get("attempts", 0) + retry.get("attempts", 0)
            return plain, retry
    if text is None and _STYLING.search(src):
        # last resort (real case: the data-download dialog, a red size and a small-print section): the
        # text without its colours and sizes beats Japanese; icons, line breaks and placeholders stay
        bare = _STYLING.sub("", _BR.sub("\n", src))
        plain, retry = _translate(prov, gl, bare, origin, ref)
        if plain is not None:
            retry["warnings"] = retry.get("warnings", []) + ["formatting dropped: the model couldn't keep it"]
            retry["attempts"] = checks.get("attempts", 0) + retry.get("attempts", 0)
            return plain, retry
    return text, checks


def _translate(prov, gl: Glossary, src: str, origin: str, ref: str):
    masked, tokens = protect(src)
    terms = gl.matches(src, origin)
    budget = max(64, 4 * len(src) + 32)

    target = getattr(getattr(prov, "target", None), "code", "en")
    if target != "en":   # accents/Cyrillic tokenize less densely than plain English
        budget = max(96, 6 * len(src) + 48)

    def attempt(reminder=None, temperature=None):
        try:
            out = prov.translate_masked(masked, origin, ref, terms, budget, temperature, reminder, source=src)
        except EmptyOutput as e:
            return "", [f"empty output: {e}"], [], ""
        restored, errs, warns = restore(src, unwrap_quotes(src, out), tokens)
        return restored, errs, warns, out

    t0 = time.perf_counter()
    text, errors, warnings, raw = attempt()
    attempts = 1
    if errors:
        reminder = None
        if tokens:
            markers = " ".join(f"⟦{i}⟧" for i in range(len(tokens)))
            reminder = f"(Your answer must contain each of these markers exactly once: {markers})"
        text, errors, warnings, raw = attempt(reminder, 0.0)
        attempts = 2
    if text and not errors:                       # the terms' forms for the target language
        missing = Glossary.check(text, terms, target)
        if missing and getattr(prov, "follows_glossary", True):
            # the model now and then ignores a term or leaves it in Japanese ("our 忍務"): once more,
            # with the forms spelled out; kept only if it misses fewer terms and keeps the markup
            low = text.lower()
            forms = "; ".join(f"{t.ja} = {t.form(target)}" for t in terms
                              if t.form(target) and t.form(target).lower() not in low)
            hint = f"(Use exactly these forms in your answer: {forms}.)"
            if tokens:
                hint += " (Keep each marker " + " ".join(f"⟦{i}⟧" for i in range(len(tokens))) + " exactly once.)"
            again, errs2, warns2, _raw = attempt(hint, 0.0)
            attempts += 1
            if again and not errs2:
                still = Glossary.check(again, terms, target)
                if len(still) < len(missing):
                    text, warnings, missing = again, warns2, still
        warnings += missing
    checks = {"errors": errors, "warnings": warnings, "seconds": round(time.perf_counter() - t0, 2),
              "attempts": attempts}
    if errors:
        checks["rejected_output"] = raw
        return None, checks
    return text, checks
