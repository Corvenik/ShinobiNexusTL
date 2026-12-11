"""English pictures: the game's menu pictures (buttons, tabs, badges) with the Japanese drawn in them
replaced by English. While the game runs, the hook shows them instead of the game's own (hook.js,
"pictures"); the game's files never change.

The folder: `pictures\\<language>` in the installation (from source: data\\pictures\\<language>).
  <name>.png   replaces the game's picture of that name (its sprite) when its size in pixels matches
               too; otherwise the game's own picture shows (the log says so when only the size differs)
  <name>.json  optional: {"match": [w, h]} the game picture's size when ours is wider (a 2-letter tab);
               {"file": "<name>.bundle.<version>"} used only while the game has that version of the file
               it was made from (an event's card: the next event reuses the name)
Anyone can add or change pictures there, by hand or with Add a picture (add()).

The ready-made set is published on GitHub as one zip on the release tagged `pictures` of REPO (a
repository of its own: the pictures are made from the game's art), listed in that release's index.json.
The app downloads it when the player turns English pictures on, and updates it when the window opens.
A picture added or changed on this PC is never replaced or removed: downloaded.json keeps the SHA-256 of
every file the app put in the folder, and an update only touches files still exactly as downloaded (a
picture and its .json go together).

index.json:
  {"format": 1, "packs": [{"language": "en", "file": "ShinobiNexus-pictures-en.zip", "size": 123,
    "sha256": "…", "count": 102, "updated": "2026-12-10", "note": "…"}]}
"""
import hashlib
import io
import json
import os
import re
import shutil
import struct
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .languages import BY_CODE
from .paths import PICTURES
from .ready import _get, describe   # noqa: F401  (same download rules and wording as ready-made translations)

REPO = "Newangel105/ShinobiNexusTL-pictures"
# SNTL_PICTURES_BASE (testing only): another place to read the list and the zip from, e.g. a local
# folder as file:///D:/folder/ to try a set of pictures before it's published.
BASE = os.environ.get("SNTL_PICTURES_BASE") or f"https://github.com/{REPO}/releases/download/pictures/"
RECORD = "downloaded.json"     # in PICTURES: {"packs": {lang: {...}}, "files": {lang: {file: sha256}}}
MAX_ZIP = 64 << 20
MAX_FILES = 5000
MAX_FILE = 16 << 20            # one file in the zip, unpacked
MAX_TOTAL = 512 << 20          # all of them, unpacked
MAX_SIDE = 8192                # a picture's width or height
_ZIP = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.zip")
_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._() -]{0,150}\.(?:png|json)")   # a plain file name, never a path
_SHA = re.compile(r"[0-9a-f]{64}")
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_PNG = b"\x89PNG\r\n\x1a\n"


class Refused(ValueError):
    """add() didn't take the picture: the message says why, in the player's words."""


@dataclass(frozen=True)
class Pack:
    language: str
    file: str
    size: int
    sha256: str
    count: int = 0
    note: str = ""
    updated: str = ""

    @property
    def url(self) -> str:
        return BASE + self.file


def folder(lang: str = "en") -> Path:
    return PICTURES / lang


def files(lang: str = "en") -> list:
    """What the game gets: every PNG in the folder."""
    d = folder(lang)
    try:
        return sorted(d.glob("*.png")) if d.is_dir() else []
    except OSError:
        return []


def valid_name(name: str) -> bool:
    """A game picture's name that can be a file name here (never a path)."""
    return (0 < len(name) <= 150 and not _BAD.search(name) and name == name.strip() and not name.endswith(".")
            and name.split(".")[0].upper() not in _RESERVED)


def png_size(src):
    """(width, height) from a PNG's header (a path or the file's bytes), or None if it isn't one."""
    try:
        if isinstance(src, (bytes, bytearray)):
            head = bytes(src[:24])
        else:
            with open(src, "rb") as f:
                head = f.read(24)
    except OSError:
        return None
    if len(head) < 24 or head[:8] != _PNG or head[12:16] != b"IHDR":
        return None
    w, h = struct.unpack(">II", head[16:24])
    return (w, h) if 0 < w <= MAX_SIDE and 0 < h <= MAX_SIDE else None


def _sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ---------------------------------------------------------------- the published set
def parse_index(data) -> list:
    """The packs in an index.json document. Malformed entries are skipped."""
    out = []
    packs = data.get("packs") if isinstance(data, dict) else None
    for p in packs if isinstance(packs, list) else []:
        try:
            o = Pack(language=str(p["language"]), file=str(p["file"]), size=int(p["size"]),
                     sha256=str(p["sha256"]).lower(), count=int(p.get("count") or 0),
                     note=str(p.get("note") or ""), updated=str(p.get("updated") or ""))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if o.language in BY_CODE and _ZIP.fullmatch(o.file) and _SHA.fullmatch(o.sha256) and 0 < o.size <= MAX_ZIP:
            out.append(o)
    return out


def fetch_index(timeout=15) -> list:
    return parse_index(json.loads(_get(BASE + "index.json", 1 << 20, timeout).decode("utf-8-sig")))


def _records() -> dict:
    try:
        data = json.loads((PICTURES / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    data = data if isinstance(data, dict) else {}
    packs, fl = data.get("packs"), data.get("files")
    return {"packs": packs if isinstance(packs, dict) else {}, "files": fl if isinstance(fl, dict) else {}}


def _save(rec):
    PICTURES.mkdir(parents=True, exist_ok=True)
    tmp = PICTURES / (RECORD + ".tmp")
    tmp.write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(PICTURES / RECORD)


def installed(lang: str = "en"):
    """The downloaded set for `lang` ({sha256, count, updated}), from the local record (works offline);
    None if it was never downloaded or its pictures are all gone."""
    rec = _records()
    pack, fl = rec["packs"].get(lang), rec["files"].get(lang)
    if not isinstance(pack, dict) or not isinstance(fl, dict):
        return None
    d = folder(lang)
    return pack if any((d / n).is_file() for n in fl) else None


def status(p: Pack) -> str:
    """missing | current | update (a newer set is published)"""
    rec = installed(p.language)
    if rec is None:
        return "missing"
    return "current" if rec.get("sha256") == p.sha256 else "update"


def _unzip(data: bytes) -> dict:
    """The pack's files, {name: bytes}. A file that isn't a plain picture or .json name refuses it all."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise IOError("the download isn't a zip file") from e
    out, lower, total = {}, set(), 0
    with z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        if len(infos) > MAX_FILES:
            raise IOError("too many files in the download")
        for i in infos:
            name = i.filename
            stem = name.rsplit(".", 1)[0]
            if not _FILE.fullmatch(name) or not valid_name(stem):
                raise IOError(f"unexpected file in the download: {name!r}")
            if name.lower() in lower:                 # one file on Windows
                raise IOError(f"{name} is in the download twice")
            total += i.file_size
            if i.file_size > MAX_FILE or total > MAX_TOTAL:
                raise IOError("the download is larger than expected")
            try:
                body = z.read(i)                      # checked against the zip's CRC
            except (zipfile.BadZipFile, OSError, ValueError) as e:
                raise IOError(f"{name} is damaged in the download") from e
            if name.lower().endswith(".png"):
                if png_size(body) is None:
                    raise IOError(f"{name} isn't a PNG picture")
            else:
                try:
                    ok = isinstance(json.loads(body.decode("utf-8-sig")), dict)
                except ValueError:
                    ok = False
                if not ok:
                    raise IOError(f"{name} isn't readable")
            lower.add(name.lower())
            out[name] = body
    if not any(n.lower().endswith(".png") for n in out):
        raise IOError("no pictures in the download")
    return out


def _install(p: Pack, members: dict) -> dict:
    """Put a downloaded set in the folder. A picture added or changed on this PC is left as it is (with
    its .json). Returns {"added", "updated", "removed": counts of pictures, "kept": [names left alone]}."""
    d = folder(p.language)
    d.mkdir(parents=True, exist_ok=True)
    rec = _records()
    had = rec["files"].get(p.language)
    had = {str(k): str(v) for k, v in had.items()} if isinstance(had, dict) else {}
    new = {n: hashlib.sha256(b).hexdigest() for n, b in members.items()}
    units = {}
    for n in list(new) + list(had):
        units.setdefault(n.rsplit(".", 1)[0], set()).add(n)
    now, added, updated, removed, kept = {}, 0, 0, 0, []
    for stem, names in sorted(units.items()):
        names = names | {stem + ".png", stem + ".json"}
        disk = {n: _sha(d / n) for n in names if (d / n).is_file()}
        if any(sha not in (had.get(n), new.get(n)) for n, sha in disk.items()):
            # added or changed on this PC: theirs wins (and stays theirs: only what we put there is recorded)
            now.update({n: had[n] for n in names if n in had and disk.get(n) == had[n]})
            if any(new.get(n) not in (None, disk.get(n)) for n in names):
                kept.append(stem)
            continue
        changed = False
        for n in sorted(names):
            path = d / n
            if n in new:
                if disk.get(n) != new[n]:
                    part = path.with_name(n + ".part")
                    part.write_bytes(members[n])
                    part.replace(path)
                    changed = True
                now[n] = new[n]
            elif n in disk:                           # as we put it there, and no longer published
                path.unlink()
                changed = True
        if stem + ".png" in new and stem + ".png" not in disk:
            added += 1
        elif stem + ".png" not in new and stem + ".png" in disk:
            removed += 1
        elif changed:
            updated += 1
    rec["files"][p.language] = now
    rec["packs"][p.language] = {"file": p.file, "sha256": p.sha256, "count": p.count, "updated": p.updated}
    _save(rec)
    return {"added": added, "updated": updated, "removed": removed, "kept": kept}


def download(p: Pack, timeout=60) -> dict:
    """Download, verify, then put the pictures in the folder (see _install)."""
    data = _get(p.url, p.size, timeout)
    if len(data) != p.size:
        raise IOError(f"incomplete download ({len(data):,} of {p.size:,} bytes)")
    if hashlib.sha256(data).hexdigest() != p.sha256:
        raise IOError("the download doesn't match the published SHA-256")
    return _install(p, _unzip(data))


# ---------------------------------------------------------------- the player's own pictures
def game_size(name: str, lang: str = "en"):
    """The size of the game's picture `name` as far as the folder knows it (our picture, or its .json
    when ours is wider), or None."""
    d = folder(lang)
    try:
        meta = json.loads((d / (name + ".json")).read_text(encoding="utf-8"))
        mw, mh = meta["match"]
        return int(mw), int(mh)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return png_size(d / (name + ".png"))


def known(lang: str = "en") -> list:
    """The names of the pictures in the folder."""
    return [f.stem for f in files(lang)]


def add(src, name: str, lang: str = "en") -> dict:
    """Put the player's own picture in as the game picture `name`. Returns {"path", "backup" (the picture
    it replaced, kept as <name>.png.bak: never sent to the game), "checked" (the size could be checked)}."""
    name = name.strip()
    if name.lower().endswith(".png"):
        name = name[:-4].strip()
    if not valid_name(name):
        raise Refused("That isn't a picture name the game could use (no \\ / : * ? \" < > | in it).")
    size = png_size(src)
    if size is None:
        raise Refused("That file isn't a PNG picture.")
    d = folder(lang)
    dest = d / (name + ".png")
    gs, ours = game_size(name, lang), png_size(dest)
    if gs is not None and size not in (gs, ours):
        raise Refused(f"That picture is {size[0]}×{size[1]} pixels, but the game's {name} is {gs[0]}×{gs[1]}. "
                      "It has to be the same size, or the game keeps its own picture.")
    d.mkdir(parents=True, exist_ok=True)
    if dest.exists() and Path(src).resolve() == dest.resolve():
        return {"path": dest, "backup": None, "checked": gs is not None}
    backup = None
    if dest.exists():
        backup = dest.with_name(dest.name + ".bak")
        shutil.copyfile(dest, backup)
    part = dest.with_name(dest.name + ".part")
    shutil.copyfile(src, part)
    part.replace(dest)
    return {"path": dest, "backup": backup, "checked": gs is not None}
