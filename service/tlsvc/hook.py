"""Frida session that runs agent/hook.js inside the game process."""
import json
from pathlib import Path

import frida

from .paths import AGENT

# where the game keeps the files it downloads, "<name>.bundle.<version>": an update replaces the file (one version
# of each is kept)
RESOURCE = Path("ShinoviNexus_Data") / "com.unity.addressables" / "Prd" / "Resource"


def guard_ok(game_dir, file):
    """True while `file` ("<name>.bundle.<version>") is the game's only version of that downloaded file. A picture
    made from one version of it (an event's card: the next event brings new art under the same sprite name) is
    shown only while it is."""
    name = Path(str(file or "")).name
    head, sep, _ = name.partition(".bundle.")
    if not game_dir or not sep or not head.isalnum():
        return False
    try:
        found = [p.name for p in (Path(game_dir) / RESOURCE).glob(head + ".bundle.*")]
    except OSError:
        return False
    return found == [name]


def picture_pixels(path):
    """A PNG as a Unity RGBA32 texture's raw data: (width, height, bytes), rows from the bottom up.
    None if the file can't be read."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    im = QImage(str(path))
    if im.isNull():
        return None
    im = im.convertToFormat(QImage.Format.Format_RGBA8888).flipped(Qt.Orientation.Vertical)
    w, h = im.width(), im.height()
    raw = bytes(im.constBits())[:w * h * 4]     # RGBA8888 rows are w*4 bytes: no padding
    return (w, h, raw) if len(raw) == w * h * 4 else None


class HookSession:
    def __init__(self, on_message):
        self.on_message = on_message
        self.device = frida.get_local_device()
        self.session = None
        self.script = None
        self.pid = None

    def _load(self, pid):
        self.session = self.device.attach(pid)
        self.session.on("detached", self._detached)
        self.script = self.session.create_script(AGENT.read_text(encoding="utf-8"))
        self.script.on("message", self._message)
        self.script.load()
        self.pid = pid

    def attach(self, pid):
        self._load(pid)

    def spawn(self, argv, cwd, env=None):
        """Start suspended (hooks go in before IL2CPP initialises); call resume() after the dictionary.
        env: variables added to the game's inherited environment."""
        pid = self.device.spawn(argv, cwd=cwd, env=env) if env else self.device.spawn(argv, cwd=cwd)
        self._load(pid)
        return pid

    def resume(self):
        self.device.resume(self.pid)

    def post(self, message):
        if self.script is not None:
            try:
                self.script.post(message)
            except (frida.InvalidOperationError, frida.TransportError):
                pass

    def send_pictures(self, files, game_dir=None):
        """The English pictures (PNG files named after the game's sprites), in one message, as raw
        pixels: the game's code has no PNG decoder left in it.
        A picture's <sprite>.json beside it (optional): {"match": [w, h]} the game sprite's size when the
        picture is wider; {"file": "<name>.bundle.<version>"} the game file it was made from: sent only while
        that version is the game's (see guard_ok).
        Returns {"sent": n, "names": [sprites sent], "guarded": {sprite: file},
                 "stale": [sprites left out: newer game file]}."""
        items, blobs, guarded, stale = [], [], {}, []
        for f in files:
            item, guard = {}, None
            side = f.with_suffix(".json")
            if side.exists():
                try:
                    meta = json.loads(side.read_text(encoding="utf-8"))
                    if "match" in meta:
                        mw, mh = meta["match"]
                        item.update(mw=int(mw), mh=int(mh))
                    guard = meta.get("file")
                    if guard is not None and not isinstance(guard, str):
                        raise ValueError("file")
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    continue                    # unreadable: the picture couldn't be recognised in the game
            if guard is not None:
                if not guard_ok(game_dir, guard):
                    stale.append(f.stem)
                    continue
                guarded[f.stem] = guard
            px = picture_pixels(f)
            if px is None:
                guarded.pop(f.stem, None)
                continue
            w, h, raw = px
            item.update(name=f.stem, w=w, h=h, size=len(raw))
            items.append(item)
            blobs.append(raw)
        if self.script is not None and items:
            try:
                self.script.post({"type": "pictures", "items": items}, b"".join(blobs))
            except (frida.InvalidOperationError, frida.TransportError):
                pass
        return {"sent": len(items), "names": [i["name"] for i in items], "guarded": guarded, "stale": stale}

    def send_dictionary(self, pairs, chunk=2000):
        for i in range(0, len(pairs), chunk):
            self.post({"type": "dict", "entries": pairs[i:i + chunk]})

    def detach(self):
        try:
            if self.script is not None:
                self.script.unload()
        except (frida.InvalidOperationError, frida.TransportError):
            pass
        try:
            if self.session is not None:
                self.session.detach()
        except (frida.InvalidOperationError, frida.TransportError):
            pass
        self.script = self.session = None

    def _message(self, message, data):
        if message.get("type") == "send":
            self.on_message(message["payload"])
        else:
            self.on_message({"kind": "error", "where": "frida", "message": message.get("description") or str(message)})

    def _detached(self, reason, crash):
        self.on_message({"kind": "detached", "reason": str(reason), "crash": str(crash) if crash else None})
