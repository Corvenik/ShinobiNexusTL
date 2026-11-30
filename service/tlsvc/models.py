"""Local model catalogue: pinned downloads with resume and SHA-256 verification."""
import hashlib
import json
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .paths import MODEL_CATALOG, MODELS

USER_AGENT = "ShinobiNexusTL-launcher"
CHUNK = 1 << 20


class Cancelled(Exception):
    pass


@dataclass(frozen=True)
class Model:
    key: str
    name: str
    note: str
    repo: str
    revision: str
    file: str
    size: int
    sha256: str
    style: str
    dir: str

    @property
    def path(self) -> Path:
        return MODELS / self.dir / self.file

    @property
    def marker(self) -> Path:
        return self.path.with_name(self.path.name + ".verified")

    @property
    def url(self) -> str:
        return f"https://huggingface.co/{self.repo}/resolve/{self.revision}/{self.file}"


def catalog():
    data = json.loads(MODEL_CATALOG.read_text(encoding="utf-8-sig"))
    return [Model(**m) for m in data["models"]]


def by_key(key):
    return next((m for m in catalog() if m.key == key), None)


def status(m: Model) -> str:
    """installed (verified) | unverified (right size, never hashed) | partial | missing"""
    if m.path.exists() and m.path.stat().st_size == m.size:
        ok = m.marker.exists() and m.marker.read_text(encoding="utf-8").strip() == m.sha256
        return "installed" if ok else "unverified"
    part = m.path.with_name(m.path.name + ".part")
    return "partial" if part.exists() else "missing"


def _check(cancel):
    if cancel is not None and cancel.is_set():
        raise Cancelled()


def verify(m: Model, progress=None, cancel=None) -> bool:
    h, done = hashlib.sha256(), 0
    with open(m.path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK * 8), b""):
            _check(cancel)
            h.update(chunk)
            done += len(chunk)
            if progress:
                progress("verifying", done, m.size)
    ok = h.hexdigest() == m.sha256
    if ok:
        m.marker.write_text(m.sha256, encoding="utf-8")
    return ok


def download(m: Model, progress=None, cancel=None):
    """Resumable download to <file>.part, verified, then renamed into place."""
    m.path.parent.mkdir(parents=True, exist_ok=True)
    part = m.path.with_name(m.path.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    if progress:
        progress("connecting", have, m.size)
    req = urllib.request.Request(m.url, headers={"User-Agent": USER_AGENT})
    if have:
        req.add_header("Range", f"bytes={have}-")
    with urllib.request.urlopen(req, timeout=60) as r:
        if have and r.status != 206:  # server ignored the range: start over
            have = 0
        with open(part, "ab" if have else "wb") as f:
            done = have
            while True:
                _check(cancel)
                chunk = r.read(CHUNK)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if progress:
                    progress("downloading", done, m.size)
    if part.stat().st_size != m.size:
        raise IOError(f"incomplete download: {part.stat().st_size} of {m.size} bytes")
    part.replace(m.path)
    if not verify(m, progress, cancel):
        m.path.unlink(missing_ok=True)
        raise IOError("SHA-256 mismatch: the downloaded file was deleted")


def delete(m: Model):
    for p in (m.path, m.marker, m.path.with_name(m.path.name + ".part")):
        p.unlink(missing_ok=True)


def download_async(m, progress, done):
    """Run download in a thread; done(error_or_None). Returns the cancel event."""
    cancel = threading.Event()

    def run():
        try:
            download(m, progress, cancel)
            done(None)
        except Exception as e:  # reported to the UI
            done(e)

    threading.Thread(target=run, name=f"download-{m.key}", daemon=True).start()
    return cancel
