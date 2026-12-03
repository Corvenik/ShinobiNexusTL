"""Machine translations that disagree with the glossary as it is now.

A glossary fix (蛇女 = Hebijo, (陰) = (Yin), the name 閃光 = Senko) only reaches text translated after
it: everything the model translated before keeps the old wording ("Strong Enemy Medal (Dark)"). This
finds those: model translations (provisional) made with another glossary version, whose Japanese
uses a term while the translation lacks the term's form. They're redone in the background during
play (live.py), with the local model only: a cloud engine would make requests nobody asked for.

Manual, checked and locked translations are never touched. Text a translation file covers (the
ready-made one, the player's own) is skipped: the file's line is what the game shows anyway.
"""
from .db import TM
from .glossary import Glossary


def disagreeing(tm: TM, gl: Glossary, skip=()):
    """[(entry_id, source, origin, ref)] for provisional translations to redo, oldest first."""
    lang = tm.lang
    rows = tm.con.execute(
        "SELECT e.id, e.source, t.translation FROM entries e JOIN translations t "
        "ON t.entry_id = e.id AND t.lang = ? WHERE t.status = 'provisional' AND t.translation IS NOT NULL "
        "AND (t.glossary_version IS NULL OR t.glossary_version != ?) ORDER BY e.id",
        (lang, gl.version)).fetchall()
    out = []
    for r in rows:
        source = r["source"]
        if source in skip:
            continue
        origin, ref = where(tm, r["id"])
        terms = gl.matches(source, origin)
        if terms and Glossary.check(r["translation"], terms, lang):
            out.append((r["id"], source, origin, ref))
    return out


def where(tm: TM, entry_id):
    """(origin, ref) the text was first recorded with: how the pipeline should treat it (a story
    line, a sheet entry, live text)."""
    occ = tm.con.execute("SELECT origin, ref FROM occurrences WHERE entry_id=? "
                         "ORDER BY origin = 'image', first_seen LIMIT 1", (entry_id,)).fetchone()
    return (occ["origin"], occ["ref"]) if occ else ("runtime", "")
