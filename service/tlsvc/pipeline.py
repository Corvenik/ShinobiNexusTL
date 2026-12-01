"""One translation pipeline for the CLI, bulk preparation and live play:
mask markup -> provider -> restore + verify -> glossary check, with one deterministic retry.
Markup that wraps the whole text is set aside and put back after translation. When a line's only
markup is <br> and the model keeps dropping it, the line is retried with ordinary line breaks,
which the game's text renderer shows the same way."""
import re
import time

from .glossary import Glossary
from .protect import outer_markup, protect, restore
from .providers import EmptyOutput, unwrap_quotes


_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)


def translate(prov, gl: Glossary, src: str, origin: str, ref: str):
    """Return (translation or None, checks dict). None means: do not use (checks say why)."""
    head, core, tail = outer_markup(src)
    if head:
        text, checks = translate(prov, gl, core, origin, ref)
        return (head + text + tail if text is not None else None), checks
    text, checks = _translate(prov, gl, src, origin, ref)
    if text is None:
        _, tokens = protect(src)
        if tokens and all(_BR.fullmatch(t) for t in tokens):
            plain, retry = _translate(prov, gl, _BR.sub("\n", src), origin, ref)
            if plain is not None:
                retry["warnings"] = retry.get("warnings", []) + ["<br> markers became line breaks"]
                retry["attempts"] = checks.get("attempts", 0) + retry.get("attempts", 0)
                return plain, retry
    return text, checks


def _translate(prov, gl: Glossary, src: str, origin: str, ref: str):
    masked, tokens = protect(src)
    terms = gl.matches(src)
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
    if text and not errors and target == "en":   # glossary terms are English names
        warnings += Glossary.check(text, terms)
    checks = {"errors": errors, "warnings": warnings, "seconds": round(time.perf_counter() - t0, 2),
              "attempts": attempts}
    if errors:
        checks["rejected_output"] = raw
        return None, checks
    return text, checks
