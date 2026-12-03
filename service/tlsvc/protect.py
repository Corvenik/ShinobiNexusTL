"""Mask markup before machine translation and verify it after.

Masked as numbered tokens the model must copy exactly once:
  - TextMeshPro rich-text tags, including unknown or unbalanced ones (the game has a stray
    "</voffset>"): <size=60>, </size>, <style="OR_01">, <color=#fff>, <br> ...
  - .NET format items: {0}, {1:N0}, {0:D3}, {0:yyyy/MM/dd HH:mm:ss}, and escaped {{ }}.
Line breaks stay in the text; a changed count is reported as a warning, not a failure.
Adjacent tags with no text between them ("<size=60><style=\"OR_01\">") are one formatting unit
and become ONE marker: fewer markers are much easier for small models to keep in place.
"""
import re

TOKEN = "⟦{}⟧"
TOKEN_RE = re.compile(r"⟦(\d+)⟧")
TAG = r"<[^<>\n]{1,80}>"
# .NET format items, escaped braces, and named placeholders the game fills in ({player}: the
# player's name in story lines)
FMT = r"\{\{|\}\}|\{\d+(?:,\s*-?\d+)?(?::[^{}\n]*)?\}|\{[A-Za-z_]\w*\}"
MARKUP_RE = re.compile(f"{TAG}|{FMT}")                 # single items (used to spot markup)
MASK_RE = re.compile(f"(?:{TAG})+|{FMT}")              # tag runs merged into one marker


def protect(text: str):
    tokens = []

    def sub(m):
        tokens.append(m.group(0))
        return TOKEN.format(len(tokens) - 1)

    return MASK_RE.sub(sub, text), tokens


_SP = "[ 　]"
_SPACE_CLOSE = re.compile(f"{_SP}+(</[A-Za-z][^<>\\n]{{0,40}}>)(?={_SP}|$)")
_SPACE_OPEN = re.compile(f"(?<={_SP})(<(?!/|sprite\\b|br\\b|space\\b)[A-Za-z][^<>\\n]{{0,80}}>){_SP}+")


def tidy_spaces(text: str) -> str:
    """No double space where the model put one on both sides of a formatting tag: "the
    <style=…>Anvil </style> for" shows as "Anvil  for" (two spaces) in the game. Icons and line
    breaks keep their spacing."""
    if "<" not in text:
        return text
    return _SPACE_OPEN.sub(r"\1", _SPACE_CLOSE.sub(r"\1", text))


def _is_tag(tok: str) -> bool:
    return tok.startswith("<")


ITEM_RE = re.compile(r"<(/?)([A-Za-z][\w-]*)")
VOID_TAGS = {"br", "sprite", "space", "page"}


def _items(tok):
    return [(c == "/", n.lower()) for c, n in ITEM_RE.findall(tok) if n.lower() not in VOID_TAGS]


def _pairs(tokens):
    """Marker pairs (open, close): a marker of only opening tags matched with the next marker of
    only closing tags whose first tag closes the opener's innermost tag. Stray/void tags ignored."""
    stack, pairs = [], []
    for i, tok in enumerate(tokens):
        items = _items(tok) if _is_tag(tok) else []
        if not items:
            continue
        if all(not closing for closing, _ in items):
            stack.append((i, items[-1][1]))
        elif all(closing for closing, _ in items):
            first = items[0][1]
            for k in range(len(stack) - 1, -1, -1):
                if stack[k][1] == first:
                    pairs.append((stack[k][0], i))
                    del stack[k:]
                    break
    return pairs


def _inner(masked: str, i: int, j: int, tokens) -> str:
    """What a tag pair wraps, without its tags. A placeholder ({0}) counts as content: a highlight
    around just a number is still a highlight."""
    a, b = masked.find(TOKEN.format(i)), masked.find(TOKEN.format(j))
    if a < 0 or b < 0 or b < a:
        return ""
    return TOKEN_RE.sub(lambda m: "#" if int(m.group(1)) < len(tokens) and not _is_tag(tokens[int(m.group(1))])
                        else "", masked[a + len(TOKEN.format(i)):b])


def outer_markup(text: str):
    """(head, core, tail) when one tag pair wraps the whole text ('<style="RD_01">…</style>', a web
    page's '<x1>…</x1>'), else ('', text, ''). Such a wrapper is set aside during translation: small
    models tend to move its markers to the end, and it changes nothing about the words inside."""
    masked, tokens = protect(text)
    last = len(tokens) - 1
    if last < 1 or not masked.startswith(TOKEN.format(0)) or not masked.endswith(TOKEN.format(last)):
        return "", text, ""
    if (0, last) not in _pairs(tokens):
        return "", text, ""
    return tokens[0], text[len(tokens[0]):len(text) - len(tokens[last])], tokens[last]


def restore(source: str, translated: str, tokens):
    """Return (text, errors, warnings). errors => do not use the translation."""
    errors, warnings = [], []
    for i, tok in enumerate(tokens):
        n = translated.count(TOKEN.format(i))
        if n != 1:
            errors.append(f"token {i} {tok!r} appears {n}x")
    unknown = sorted({int(m) for m in TOKEN_RE.findall(translated)} - set(range(len(tokens))))
    if unknown:
        errors.append(f"invented tokens {unknown}")
    # Tags must keep their relative order (placeholders may move with English word order).
    tag_ids = [i for i, t in enumerate(tokens) if _is_tag(t)]
    seen_order = [int(m) for m in TOKEN_RE.findall(translated) if int(m) in tag_ids]
    if not errors and seen_order != tag_ids:
        errors.append(f"tag order changed: {seen_order} != {tag_ids}")
    # A tag pair that wrapped text in the source must still wrap text (e.g. a red highlight).
    if not errors:
        masked_src, _ = protect(source)
        for i, j in _pairs(tokens):
            if _inner(masked_src, i, j, tokens).strip() and not _inner(translated, i, j, tokens).strip():
                errors.append(f"tags {tokens[i]!r}...{tokens[j]!r} now wrap no text")
    out = translated
    for i, tok in enumerate(tokens):
        out = out.replace(TOKEN.format(i), tok)
    if source.count("\n") != out.count("\n"):
        warnings.append(f"line breaks {source.count(chr(10))} -> {out.count(chr(10))}")
    return out, errors, warnings
