"""Translation files: plain text, one `Japanese=translation` per line (the XUnity.AutoTranslator
format), that anyone can edit or share. Their lines override the app's own translations. They come
from two places, applied in this order (a later file wins where both have a line):
  1. ready-made translations downloaded in the app (ready.py), kept in the data folder;
  2. the `translations` folder of the installation (imported files, a friend's file), by name.

  // language: en
  // title: Full English translation
  // author: someone
  閉じる=Close
  先生、おかえりなさい。=Welcome back, Sensei.

Escapes: `\\n` line break, `\\=` an equals sign, `\\\\` a backslash. Lines starting with `//` are
comments. The language comes from the `// language:` line, otherwise from the file name
(`en.txt`, `my-translation-en.txt`, `story.pt-BR.txt`); without either, the file is English.
"""
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from . import xunity
from .languages import BY_CODE
from .paths import READY, TRANSLATIONS

_HEADER = re.compile(r"^//\s*([A-Za-z][\w -]{0,30}?)\s*:\s*(.*?)\s*$")


@dataclass
class Pack:
    path: Path
    language: str
    title: str = ""
    author: str = ""
    entries: dict = field(default_factory=dict)
    bad_lines: int = 0
    ready_made: bool = False


def _language_from_name(stem: str):
    low = stem.lower()
    for code in sorted(BY_CODE, key=len, reverse=True):
        c = code.lower()
        if low == c or any(low.endswith(sep + c) for sep in ".-_ "):
            return code
    return None


def read(path) -> Pack:
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    header, entries, bad = {}, {}, 0
    for raw in text.splitlines():
        line = raw.strip("﻿")
        if not line.strip():
            continue
        if line.lstrip().startswith("//"):
            m = _HEADER.match(line.strip())
            if m and not entries:
                header.setdefault(m.group(1).strip().lower(), m.group(2))
            continue
        try:
            kv = xunity.decode(line)
        except (ValueError, IndexError):
            kv = None
        if kv and kv[0] and kv[1]:
            entries[kv[0]] = kv[1]
        else:
            bad += 1
    lang = header.get("language", "").strip()
    match = next((c for c in BY_CODE if c.lower() == lang.lower()), None)
    language = match or _language_from_name(path.stem) or "en"
    return Pack(path, language, header.get("title", ""), header.get("author", ""), entries, bad)


def folder() -> Path:
    return TRANSLATIONS


def _scan(folder: Path, lang, ready_made: bool):
    if not folder.is_dir():
        return []
    out = []
    for p in sorted(folder.glob("*.txt"), key=lambda p: p.name.lower()):
        try:
            pack = read(p)
        except OSError:
            continue
        pack.ready_made = ready_made
        if lang is None or pack.language == lang:
            out.append(pack)
    return out


def packs(lang=None):
    """All translation files (or those for one language) in the order they apply: ready-made
    downloads first, then the translations folder in name order."""
    return _scan(READY, lang, True) + _scan(TRANSLATIONS, lang, False)


def merged(lang, ready_made=None) -> dict:
    """Entries of every file for this language; a later file wins over an earlier one.
    ready_made=True/False: only the downloaded ready-made files, or only the user's own."""
    table = {}
    for pack in packs(lang):
        if ready_made is None or pack.ready_made == ready_made:
            table.update(pack.entries)
    return table


def write(path, language, pairs, title="", author="", note=""):
    """Write a translation file (sorted, one line per text). pairs: iterable of (ja, translation)."""
    path = Path(path)
    lines = ["// Shinobi NEXUS Translator translation file",
             f"// language: {language}"]
    if title:
        lines.append(f"// title: {title}")
    if author:
        lines.append(f"// author: {author}")
    lines.append(f"// date: {date.today().isoformat()}")
    if note:
        lines += [f"// {n}" for n in note.splitlines()]
    lines.append("// One text per line: Japanese=translation. Escapes: \\n line break, \\= equals sign, \\\\ backslash.")
    body = sorted({ja: tr for ja, tr in pairs if ja and tr}.items())
    lines += [xunity.line(ja, tr) for ja, tr in body]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(path)
    return len(body)
