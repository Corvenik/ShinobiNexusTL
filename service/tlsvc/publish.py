"""Publishing a ready-made translation from the workshop: for whoever maintains the translations
(the window shows it only with the setting "maintainer": true in settings.json).

  path = write_file(out_dir, lang, pairs, title, note)      the translation file (packs.write)
  index = merged_index(current, path, title, note)          the published list with this language's
                                                            entry replaced (other languages kept)
  upload(repo, out_dir, [path], index, token)               to the release tagged `translations`

The release is created if missing and never marked "latest" (that stays the app). The translation
file goes up first and index.json last, so the published list never names a file that isn't there.
The token is the one Git Credential Manager holds for github.com; it's never shown or written down.
"""
import hashlib
import json
import os
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

from . import packs, ready

API = "https://api.github.com"
UPLOADS = "https://uploads.github.com"
TAG = "translations"


def file_name(lang):
    return f"ShinobiNexus-translation-{lang}.txt"


def write_file(out_dir, lang, pairs, title, note="", author="", sections=None):
    path = Path(out_dir) / file_name(lang)
    packs.write(path, lang, pairs, title=title, author=author, note=note, sections=sections)
    return path


def entry(path, title, note):
    raw = Path(path).read_bytes()
    pack = packs.read(path)
    if not pack.entries or pack.bad_lines:
        raise ValueError(f"{Path(path).name}: {len(pack.entries)} lines, {pack.bad_lines} unreadable")
    return {"language": pack.language, "file": Path(path).name, "size": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(), "lines": len(pack.entries), "title": title or pack.title,
            "note": note, "updated": date.today().isoformat()}


def merged_index(current_offers, path, title, note):
    """index.json with this file's language replaced; every other published language kept."""
    new = entry(path, title, note)
    files = [{"language": o.language, "file": o.file, "size": o.size, "sha256": o.sha256, "lines": o.lines,
              "title": o.title, "note": o.note, "updated": o.updated}
             for o in current_offers or [] if o.language != new["language"]]
    index = {"format": 1, "files": sorted(files + [new], key=lambda f: f["language"])}
    if len(ready.parse_index(index)) != len(index["files"]):
        raise ValueError("the app would reject this list (file name, language, size or SHA-256)")
    return index


def token(owner):
    """The github.com token Git Credential Manager has for `owner` (None if there's none)."""
    env = dict(os.environ, GCM_INTERACTIVE="never", GIT_TERMINAL_PROMPT="0")
    try:
        p = subprocess.run(["git", "credential", "fill"], input=f"protocol=https\nhost=github.com\nusername={owner}\n\n",
                           capture_output=True, text=True, timeout=30, env=env,
                           creationflags=0x08000000 if os.name == "nt" else 0)
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in p.stdout.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1] or None
    return None


class _GitHub:
    def __init__(self, repo, tok, api=API, uploads=UPLOADS):
        self.repo, self.tok, self.api, self.uploads = repo, tok, api.rstrip("/"), uploads.rstrip("/")

    def call(self, method, url, body=None, ctype="application/json", timeout=60):
        req = urllib.request.Request(url, data=body, method=method, headers={
            "Authorization": f"Bearer {self.tok}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "ShinobiNexusTL-publisher",
            **({"Content-Type": ctype} if body is not None else {})})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
        return json.loads(data) if data else None

    def release(self):
        try:
            return self.call("GET", f"{self.api}/repos/{self.repo}/releases/tags/{TAG}")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
        body = json.dumps({"tag_name": TAG, "target_commitish": "main", "name": "Ready-made translations",
                           "body": "", "draft": False, "prerelease": False, "make_latest": "false"}).encode()
        return self.call("POST", f"{self.api}/repos/{self.repo}/releases", body)

    def put(self, rel, name, data, ctype):
        for a in rel.get("assets") or []:
            if a.get("name") == name:
                self.call("DELETE", f"{self.api}/repos/{self.repo}/releases/assets/{a['id']}")
        url = f"{self.uploads}/repos/{self.repo}/releases/{rel['id']}/assets?name={urllib.parse.quote(name)}"
        return self.call("POST", url, data, ctype, timeout=600)


def upload(repo, files, index, tok, api=API, uploads=UPLOADS, log=print):
    """Upload the translation files, then index.json. Returns the release page's URL."""
    gh = _GitHub(repo, tok, api, uploads)
    rel = gh.release()
    for f in files:
        a = gh.put(rel, Path(f).name, Path(f).read_bytes(), "text/plain; charset=utf-8")
        log(f"uploaded {a.get('name')} ({a.get('size', 0):,} bytes)")
    body = (json.dumps(index, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    a = gh.put(rel, "index.json", body, "application/json")
    log(f"uploaded {a.get('name')}")
    return rel.get("html_url", "")
