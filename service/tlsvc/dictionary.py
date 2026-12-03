"""Everything the app already knows how to say, as one exact-text table, in the order that wins:

  1. the model's translations in the dictionary (live, news, pictures, earlier sessions)
  2. a ready-made translation downloaded in the app
  3. the glossary, for texts that are exactly a term or label (names, stat labels)
  4. the user's own translation files (imported or put in the translations folder), by name
  5. the dictionary's lines made in the translation workshop: checked or written by the player,
     or redone there on request (workshop.py). A person's choice beats every file. A redone line
     replaced one particular file line: when a newer file (a ready-made update) has another line
     there, that one wins again.

Used for the game hook, the news pages and the text in pictures, so all three agree and nothing that
is already known is sent to the engine again.
"""
import json

from . import packs
from .db import RANK, TM
from .glossary import Glossary
from .paths import GLOSSARY, TM_PATH
from .protect import polish

CHOSEN = ("final", "locked")       # the workshop's statuses: they win over the files


def replaced(checks):
    """The file line a redone translation replaced (stored in its checks), or None."""
    try:
        value = json.loads(checks).get("replaces") if checks else None
    except (ValueError, AttributeError):
        return None
    return value if isinstance(value, str) else None


def chosen_wins(status, checks, file_line):
    """Whether a workshop line beats what the files say for that text (file_line: None if none)."""
    if status == "locked":
        return True
    if status != "final":
        return False
    was = replaced(checks)
    return was is None or file_line is None or was == file_line


def table(lang: str = "en", skip_pictures: bool = False) -> dict:
    """skip_pictures: leave out texts only ever read from pictures (text in pictures uses those only
    for readings it's sure of, through its own exact lookup: a misread must never match them)."""
    tm = TM(TM_PATH, lang)
    try:
        rows = tm.translated(RANK["provisional"])
        only_pictures = set()
        if skip_pictures:
            only_pictures = {r[0] for r in tm.con.execute(
                "SELECT e.source FROM entries e WHERE NOT EXISTS "
                "(SELECT 1 FROM occurrences o WHERE o.entry_id = e.id AND o.origin != 'image')")}
        rows = [r for r in rows if r["source"] not in only_pictures]
    finally:
        tm.close()
    ready = packs.merged(lang, ready_made=True)
    files = dict(ready)                    # as written: what a redone line replaced is compared with it
    files.update(Glossary(GLOSSARY).exact_pairs(lang))
    files.update(packs.merged(lang, ready_made=False))
    # machine lines (the dictionary's, the ready-made file's) get their spacing tidied; a person's
    # lines and their files are used as written
    out = {r["source"]: polish(r["source"], r["translation"]) for r in rows if r["status"] not in CHOSEN}
    out.update({k: (polish(k, v) if ready.get(k) == v else v) for k, v in files.items()})
    for r in rows:
        if r["status"] in CHOSEN and chosen_wins(r["status"], r["checks"], files.get(r["source"])):
            out[r["source"]] = r["translation"]
    return out
