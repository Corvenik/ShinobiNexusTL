"""Local model catalogue: pinned downloads (parallel, resumable) with SHA-256 verification."""
import hashlib
import json
import threading
import time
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


# Parallel pieces: over VPNs and tunnels (Cloudflare WARP, …) a single long download stream is often
# throttled after a fast start (measured: 1.8 MB/s on one stream, 40 MB/s on four). Hugging Face's own
# tools download in parallel for the same reason.
PIECE = 32 << 20       # bytes per piece: the unit of resuming and retrying
STREAMS = 6
RETRIES = 4
# A stream that slows to a crawl is reconnected and continues where it was: on throttled links a new
# connection starts fast again (seen in the 1.2.0 test: one piece of 154 dragged at 0.2 MB/s).
MIN_RATE = 1 << 20     # bytes per second, measured over SLOW_WINDOW
SLOW_WINDOW = 10.0
SLOW_MIN_LEFT = 2 << 20   # not worth a new connection for less than this
SLOW_RESTARTS = 30


class _NoRanges(Exception):
    """The server ignores Range requests: download in one stream instead."""


class _Slow(Exception):
    """This stream is crawling: reconnect and continue from where it got to."""


def _state_path(part: Path) -> Path:
    return part.with_name(part.name + ".json")


def _load_done(part: Path, size: int, pieces: int) -> set:
    """Pieces already on disk: from the state file, or (an older one-stream download) every piece
    that the partial file covers completely."""
    try:
        s = json.loads(_state_path(part).read_text(encoding="utf-8"))
        if s.get("size") == size and s.get("piece") == PIECE and part.exists():
            return {i for i in s.get("done", []) if 0 <= i < pieces}
    except (OSError, ValueError):
        pass
    have = part.stat().st_size if part.exists() else 0
    return {i for i in range(pieces) if min(size, (i + 1) * PIECE) <= have}


def _save_done(part: Path, size: int, done: set):
    tmp = _state_path(part).with_suffix(".tmp")
    tmp.write_text(json.dumps({"size": size, "piece": PIECE, "done": sorted(done)}), encoding="utf-8")
    tmp.replace(_state_path(part))


def _fetch(url, start, end, f, cancel, add, at):
    """Write bytes start..end (inclusive) of url at the same offsets of the open file f.
    at["pos"] follows the next byte to write, so a retry can continue from there."""
    at["pos"] = start
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Range": f"bytes={start}-{end}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        if r.status != 206:
            raise _NoRanges()
        f.seek(start)
        pos, window_start, window_bytes = start, time.monotonic(), 0
        while pos <= end:
            _check(cancel)
            data = r.read(min(CHUNK, end - pos + 1))
            if not data:
                break
            f.write(data)
            pos += len(data)
            at["pos"] = pos
            add(len(data))
            window_bytes += len(data)
            now = time.monotonic()
            if now - window_start >= SLOW_WINDOW:
                if window_bytes / (now - window_start) < MIN_RATE and end - pos > SLOW_MIN_LEFT:
                    raise _Slow()
                window_start, window_bytes = now, 0
    if pos != end + 1:
        raise IOError(f"connection closed early ({pos - start} of {end - start + 1} bytes)")


def _download_pieces(m: Model, part: Path, progress, cancel):
    pieces = (m.size + PIECE - 1) // PIECE
    done = _load_done(part, m.size, pieces)
    todo = [i for i in range(pieces) if i not in done]
    lock = threading.Lock()
    errors = []
    got = {"bytes": sum(min(m.size, (i + 1) * PIECE) - i * PIECE for i in done), "shown": 0.0}
    if not part.exists():
        part.touch()

    def add(n):
        with lock:
            got["bytes"] += n
            if progress and time.monotonic() - got["shown"] > 0.25:
                got["shown"] = time.monotonic()
                progress("downloading", got["bytes"], m.size)

    def worker():
        with open(part, "r+b") as f:                 # each stream writes through its own handle
            while True:
                with lock:
                    if errors or not todo or (cancel is not None and cancel.is_set()):
                        return
                    i = todo.pop(0)
                start, end = i * PIECE, min(m.size, (i + 1) * PIECE) - 1
                pos, failures, restarts = start, 0, 0
                while True:
                    at = {"pos": pos}
                    try:
                        _fetch(m.url, pos, end, f, cancel, add, at)
                        break
                    except (Cancelled, _NoRanges) as e:
                        with lock:
                            errors.append(e)
                        return
                    except _Slow:                   # crawling: a new connection, from where it got to
                        pos, restarts = at["pos"], restarts + 1
                        if restarts > SLOW_RESTARTS:
                            failures += 1
                    except Exception as e:          # a stalled or dropped stream: retry from where it got to
                        pos, failures = at["pos"], failures + 1
                        if failures >= RETRIES:
                            with lock:
                                errors.append(e)
                            return
                        if cancel is not None and cancel.wait(2.0 * failures):
                            return
                with lock:
                    done.add(i)
                    _save_done(part, m.size, done)

    if progress:
        progress("connecting", got["bytes"], m.size)
    threads = [threading.Thread(target=worker, name=f"download-{m.key}-{k}", daemon=True)
               for k in range(min(STREAMS, max(1, len(todo))))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    _check(cancel)
    if errors:
        raise errors[0]
    if len(done) != pieces:
        raise IOError(f"incomplete download: {len(done)} of {pieces} pieces")
    with open(part, "r+b") as f:
        f.truncate(m.size)
    if progress:
        progress("downloading", m.size, m.size)


def _download_stream(m: Model, part: Path, progress, cancel):
    """One stream, for servers that ignore Range requests."""
    if progress:
        progress("connecting", 0, m.size)
    req = urllib.request.Request(m.url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
        done = 0
        while True:
            _check(cancel)
            data = r.read(CHUNK)
            if not data:
                break
            f.write(data)
            done += len(data)
            if progress:
                progress("downloading", done, m.size)


def download(m: Model, progress=None, cancel=None):
    """Download in parallel pieces to <file>.part (resumable piece by piece; a stalled piece is retried
    on its own), check the SHA-256, then rename it into place."""
    m.path.parent.mkdir(parents=True, exist_ok=True)
    part = m.path.with_name(m.path.name + ".part")
    try:
        _download_pieces(m, part, progress, cancel)
    except _NoRanges:
        _state_path(part).unlink(missing_ok=True)
        _download_stream(m, part, progress, cancel)
    if part.stat().st_size != m.size:
        raise IOError(f"incomplete download: {part.stat().st_size} of {m.size} bytes")
    part.replace(m.path)
    _state_path(part).unlink(missing_ok=True)
    if not verify(m, progress, cancel):
        m.path.unlink(missing_ok=True)
        raise IOError("SHA-256 mismatch: the downloaded file was deleted")


def delete(m: Model):
    part = m.path.with_name(m.path.name + ".part")
    for p in (m.path, m.marker, part, _state_path(part)):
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
