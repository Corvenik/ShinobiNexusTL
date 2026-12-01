"""Frida session that runs agent/hook.js inside the game process."""
import frida

from .paths import AGENT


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
