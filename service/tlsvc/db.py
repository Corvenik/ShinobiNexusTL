"""Translation memory (SQLite), one translation per (Japanese string, target language).

entries       one row per exact Japanese source string (the key the hook looks up)
translations  translation + status per entry and language
occurrences   where each string was seen: sheet/prefab/runtime/... + reference + context
history       every change to a translation, with language and who/what made it

Status ladder (a lower rank never overwrites a higher one):
  new (0) -> provisional (1, model) -> final (2, reviewed) -> locked (3, manual)
Only a manual edit may change a locked entry.

Schema v1 (single language) is migrated once to v2, after a full backup copy.
"""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

RANK = {"new": 0, "provisional": 1, "final": 2, "locked": 3}
VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
  id INTEGER PRIMARY KEY,
  source TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS translations (
  entry_id INTEGER NOT NULL REFERENCES entries(id),
  lang TEXT NOT NULL,
  translation TEXT,
  status TEXT NOT NULL DEFAULT 'new',
  provider TEXT, model TEXT, glossary_version TEXT, checks TEXT,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (entry_id, lang)
);
CREATE TABLE IF NOT EXISTS occurrences (
  entry_id INTEGER NOT NULL REFERENCES entries(id),
  origin TEXT NOT NULL, ref TEXT NOT NULL, context TEXT, client_version TEXT,
  first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
  UNIQUE(entry_id, origin, ref)
);
CREATE TABLE IF NOT EXISTS history (
  id INTEGER PRIMARY KEY,
  entry_id INTEGER NOT NULL REFERENCES entries(id),
  lang TEXT NOT NULL DEFAULT 'en',
  old_translation TEXT, new_translation TEXT, old_status TEXT, new_status TEXT,
  actor TEXT NOT NULL, note TEXT, at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_translations_lang ON translations(lang, status);
"""

ROW = ("SELECT e.id, e.source, e.created_at, t.translation, COALESCE(t.status, 'new') AS status, "
       "t.provider, t.model, t.glossary_version, t.checks, t.updated_at "
       "FROM entries e LEFT JOIN translations t ON t.entry_id = e.id AND t.lang = ?")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _columns(con, table):
    return {r[1] for r in con.execute(f"PRAGMA table_info({table})")}


def _migrate(con, path: Path):
    version = con.execute("PRAGMA user_version").fetchone()[0]
    if version >= VERSION:
        return
    legacy = "translation" in _columns(con, "entries")
    if legacy:
        backup = path.with_name(path.stem + ".v1-backup.sqlite")
        if not backup.exists():
            dst = sqlite3.connect(backup)
            con.backup(dst)
            dst.close()
        con.executescript("""
            CREATE TABLE IF NOT EXISTS translations (
              entry_id INTEGER NOT NULL REFERENCES entries(id), lang TEXT NOT NULL, translation TEXT,
              status TEXT NOT NULL DEFAULT 'new', provider TEXT, model TEXT, glossary_version TEXT,
              checks TEXT, updated_at TEXT NOT NULL, PRIMARY KEY (entry_id, lang));
        """)
        con.execute("INSERT OR IGNORE INTO translations(entry_id, lang, translation, status, provider, model, "
                    "glossary_version, checks, updated_at) SELECT id, 'en', translation, status, provider, model, "
                    "glossary_version, checks, updated_at FROM entries WHERE translation IS NOT NULL OR checks IS NOT NULL")
        if "lang" not in _columns(con, "history"):
            con.execute("ALTER TABLE history ADD COLUMN lang TEXT NOT NULL DEFAULT 'en'")
        con.execute("DROP INDEX IF EXISTS ix_entries_status")
        for col in ("translation", "status", "provider", "model", "glossary_version", "checks"):
            con.execute(f"ALTER TABLE entries DROP COLUMN {col}")
    con.execute(f"PRAGMA user_version = {VERSION}")
    con.commit()


class TM:
    def __init__(self, path, lang="en"):
        self.path = Path(path)
        self.lang = lang
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Several parts of the app use the memory at once (live translation, web pages, the window):
        # wait for a busy writer instead of failing, and only write the schema when it isn't current,
        # so opening a connection never needs the write lock.
        self.con = sqlite3.connect(self.path, timeout=30)
        self.con.row_factory = sqlite3.Row
        if self.con.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
            self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("PRAGMA foreign_keys=ON")
        tables = {r[0] for r in self.con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        current = self.con.execute("PRAGMA user_version").fetchone()[0] >= VERSION and \
            {"entries", "translations", "occurrences", "history"} <= tables
        if not current:
            if "entries" in tables:
                _migrate(self.con, self.path)
            self.con.executescript(SCHEMA)
            self.con.execute(f"PRAGMA user_version = {VERSION}")
            self.con.commit()

    def commit(self):
        self.con.commit()

    def close(self):
        self.con.commit()
        self.con.close()

    def add_source(self, source, origin, ref, context=None, client_version=None) -> int:
        t = now()
        self.con.execute("INSERT INTO entries(source, created_at, updated_at) VALUES (?, ?, ?) "
                         "ON CONFLICT(source) DO NOTHING", (source, t, t))
        eid = self.con.execute("SELECT id FROM entries WHERE source=?", (source,)).fetchone()[0]
        self.con.execute(
            "INSERT INTO occurrences(entry_id, origin, ref, context, client_version, first_seen, last_seen) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(entry_id, origin, ref) DO UPDATE SET "
            "last_seen=excluded.last_seen, context=COALESCE(excluded.context, occurrences.context)",
            (eid, origin, ref, json.dumps(context, ensure_ascii=False) if context else None, client_version, t, t))
        return eid

    def get(self, entry_id):
        return self.con.execute(ROW + " WHERE e.id=?", (self.lang, entry_id)).fetchone()

    def lookup(self, source):
        return self.con.execute(ROW + " WHERE e.source=?", (self.lang, source)).fetchone()

    def occurrences(self, entry_id):
        return self.con.execute("SELECT * FROM occurrences WHERE entry_id=? ORDER BY origin, ref", (entry_id,)).fetchall()

    def set_translation(self, entry_id, text, status, actor, provider=None, model=None,
                        checks=None, glossary_version=None, note=None) -> bool:
        if not text or not text.strip():
            raise ValueError("refusing to store an empty translation")
        row = self.get(entry_id)
        old_t, old_s = row["translation"], row["status"]
        if old_s == "locked" and actor != "manual":
            return False
        if actor != "manual" and RANK[status] < RANK[old_s]:
            return False
        t = now()
        self.con.execute(
            "INSERT INTO translations(entry_id, lang, translation, status, provider, model, glossary_version, checks, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(entry_id, lang) DO UPDATE SET translation=excluded.translation, "
            "status=excluded.status, provider=excluded.provider, model=excluded.model, "
            "glossary_version=excluded.glossary_version, checks=excluded.checks, updated_at=excluded.updated_at",
            (entry_id, self.lang, text, status, provider, model, glossary_version,
             json.dumps(checks, ensure_ascii=False) if checks is not None else None, t))
        self.con.execute(
            "INSERT INTO history(entry_id, lang, old_translation, new_translation, old_status, new_status, actor, note, at) "
            "VALUES (?,?,?,?,?,?,?,?,?)", (entry_id, self.lang, old_t, text, old_s, status, actor, note, t))
        return True

    def set_checks(self, entry_id, checks):
        """Record why a translation attempt failed, without touching any existing translation."""
        self.con.execute(
            "INSERT INTO translations(entry_id, lang, status, checks, updated_at) VALUES (?,?, 'new', ?, ?) "
            "ON CONFLICT(entry_id, lang) DO UPDATE SET checks=excluded.checks",
            (entry_id, self.lang, json.dumps(checks, ensure_ascii=False), now()))

    def stamp_glossary(self, entry_id, version):
        """Record that this translation was checked against glossary `version` (a redo that came
        out the same, or failed, isn't tried again until the glossary changes)."""
        self.con.execute("UPDATE translations SET glossary_version=? WHERE entry_id=? AND lang=?",
                         (version, entry_id, self.lang))

    def clear_translation(self, entry_id, actor, note):
        row = self.get(entry_id)
        self.con.execute("DELETE FROM translations WHERE entry_id=? AND lang=?", (entry_id, self.lang))
        self.con.execute(
            "INSERT INTO history(entry_id, lang, old_translation, new_translation, old_status, new_status, actor, note, at) "
            "VALUES (?,?,?,?,?,?,?,?,?)", (entry_id, self.lang, row["translation"], None, row["status"], "new", actor, note, now()))

    def pending(self, limit=None):
        sql = ROW + " WHERE t.translation IS NULL ORDER BY e.id"
        if limit:
            sql += f" LIMIT {int(limit)}"
        return self.con.execute(sql, (self.lang,)).fetchall()

    def translated(self, min_rank=1):
        keep = [s for s, r in RANK.items() if r >= min_rank]
        return self.con.execute(
            ROW + " WHERE t.translation IS NOT NULL AND TRIM(t.translation) <> '' AND t.status IN ({}) ORDER BY e.id".format(
                ",".join("?" * len(keep))), [self.lang, *keep]).fetchall()

    def stats(self):
        out = {r["status"]: r["n"] for r in self.con.execute(
            "SELECT status, COUNT(*) n FROM translations WHERE lang=? AND translation IS NOT NULL GROUP BY status", (self.lang,))}
        total = self.con.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        out["new"] = total - sum(out.values())
        return out

    def history(self, entry_id):
        return self.con.execute("SELECT * FROM history WHERE entry_id=? AND lang=? ORDER BY id",
                                (entry_id, self.lang)).fetchall()
