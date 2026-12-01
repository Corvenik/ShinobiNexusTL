"""Everything the app already knows how to say, as one exact-text table, in the order that wins:

  1. the app's own translations (the dictionary: live, news, pictures, earlier sessions)
  2. a ready-made translation downloaded in the app
  3. the glossary, for texts that are exactly a term or label (names, stat labels)
  4. the user's own translation files (imported or put in the translations folder), by name

Used for the game hook, the news pages and the text in pictures, so all three agree and nothing that
is already known is sent to the engine again.
"""
from . import packs
from .db import RANK, TM
from .glossary import Glossary
from .paths import GLOSSARY, TM_PATH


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
        out = {r["source"]: r["translation"] for r in rows if r["source"] not in only_pictures}
    finally:
        tm.close()
    out.update(packs.merged(lang, ready_made=True))
    out.update(Glossary(GLOSSARY).exact_pairs(lang))
    out.update(packs.merged(lang, ready_made=False))
    return out
