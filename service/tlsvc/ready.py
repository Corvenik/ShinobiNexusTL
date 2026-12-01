"""Ready-made translations: full translation files published on GitHub, on the release tagged
`translations`, and listed in its index.json. The app downloads one only when the user clicks
Download.

- The list is checked when the window opens, so a newer version shows up as "Update available".
  Nothing is updated on its own.
- Each file is checked against the SHA-256 in the list, then kept in the data folder (like models).
- A downloaded file that was changed on this PC is only replaced after asking, and the changed copy
  is kept as <name>.bak.
- Files in the translations folder (imported, or a friend's) win over a ready-made one (packs.py).

index.json:
  {"format": 1, "files": [{"language": "en", "file": "ShinobiNexus-translation-en.txt",
    "size": 123, "sha256": "…", "lines": 7415, "title": "…", "note": "…", "updated": "2026-12-01"}]}
"""
import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .languages import BY_CODE
from .paths import READY

REPO = "Newangel105/ShinobiNexusTL"
# SNTL_READY_BASE (testing only): another place to read the list and files from, e.g. a local
# folder as file:///D:/folder/ to try new translation files before they're published.
BASE = os.environ.get("SNTL_READY_BASE") or f"https://github.com/{REPO}/releases/download/translations/"
USER_AGENT = "ShinobiNexusTL-launcher"
RECORD = "downloaded.json"            # what was downloaded: file -> {language, sha256, title, …}
MAX_SIZE = 64 << 20
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.txt")   # a plain file name, never a path
_SHA = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Offer:
    language: str
    file: str
    size: int
    sha256: str
    lines: int = 0
    title: str = ""
    note: str = ""
    updated: str = ""

    @property
    def path(self) -> Path:
        return READY / self.file

    @property
    def url(self) -> str:
        return BASE + self.file


def parse_index(data) -> list:
    """The offers in an index.json document. Malformed entries are skipped."""
    out = []
    files = data.get("files") if isinstance(data, dict) else None
    for f in files if isinstance(files, list) else []:
        try:
            o = Offer(language=str(f["language"]), file=str(f["file"]), size=int(f["size"]),
                      sha256=str(f["sha256"]).lower(), lines=int(f.get("lines") or 0),
                      title=str(f.get("title") or ""), note=str(f.get("note") or ""),
                      updated=str(f.get("updated") or ""))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if o.language in BY_CODE and _NAME.fullmatch(o.file) and _SHA.fullmatch(o.sha256) and 0 < o.size <= MAX_SIZE:
            out.append(o)
    return out


def _get(url, limit, timeout) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise IOError("the file is larger than the list says")
    return data


def fetch_index(timeout=15) -> list:
    return parse_index(json.loads(_get(BASE + "index.json", 1 << 20, timeout).decode("utf-8-sig")))


def describe(e) -> str:
    """A short reason for the UI."""
    if isinstance(e, urllib.error.HTTPError):
        return f"GitHub answered HTTP {e.code}"
    if isinstance(e, urllib.error.URLError):
        return "no connection to GitHub"
    if isinstance(e, TimeoutError):
        return "GitHub didn't answer in time"
    return str(e) or type(e).__name__


def _records() -> dict:
    try:
        data = json.loads((READY / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(records):
    READY.mkdir(parents=True, exist_ok=True)
    tmp = READY / (RECORD + ".tmp")
    tmp.write_text(json.dumps(records, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(READY / RECORD)


def _sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def status(o: Offer) -> str:
    """missing | current | update (a newer version is published) | edited (changed on this PC)"""
    if not o.path.exists():
        return "missing"
    have = _sha(o.path)
    if have == o.sha256:
        return "current"
    return "update" if _records().get(o.file, {}).get("sha256") == have else "edited"


def installed(lang=None) -> list:
    """Downloaded files as (file name, record), from the local record, so it works offline."""
    return [(name, rec) for name, rec in sorted(_records().items())
            if isinstance(rec, dict) and (READY / name).exists() and (lang is None or rec.get("language") == lang)]


def download(o: Offer, timeout=60):
    """Download, verify, then put it in place. Returns the backup's path when a copy changed on
    this PC was set aside, else None."""
    data = _get(o.url, o.size, timeout)
    if len(data) != o.size:
        raise IOError(f"incomplete download ({len(data):,} of {o.size:,} bytes)")
    if hashlib.sha256(data).hexdigest() != o.sha256:
        raise IOError("the download doesn't match the published SHA-256")
    READY.mkdir(parents=True, exist_ok=True)
    backup = None
    if o.path.exists() and status(o) == "edited":
        backup = o.path.with_name(o.path.name + ".bak")     # not *.txt, so it's never loaded
        o.path.replace(backup)
    part = o.path.with_name(o.path.name + ".part")
    part.write_bytes(data)
    part.replace(o.path)
    records = _records()
    records[o.file] = {"language": o.language, "sha256": o.sha256, "title": o.title, "lines": o.lines,
                       "updated": o.updated}
    _save(records)
    return backup


def remove(name: str):
    if not _NAME.fullmatch(name):
        raise ValueError(f"not a translation file name: {name!r}")
    (READY / name).unlink(missing_ok=True)
    records = _records()
    if records.pop(name, None) is not None:
        _save(records)
