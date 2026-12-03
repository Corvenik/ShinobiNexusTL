"""The phone app (Android, Shizuku patcher) over adb, for the translation workshop.

  pull_texts(device)        the game's text as the phone app found it in the game's files
                            (its state/texts.txt: `japanese=` lines)
  push_file(device, path)   a translation file into the phone app's own files (own/), where it wins
                            over the ready-made one; the player then taps Translate in the app

Only the phone app's folder on shared storage is read or written (Android/data/<app>/files): adb's
normal rights, no root, nothing of the game's. adb comes from the PATH, the Android SDK or an
emulator's own copy; the device must have USB or wireless debugging on and this PC allowed.
"""
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

APP = "io.github.newangel105.shinobinexustl"
FILES = f"/sdcard/Android/data/{APP}/files"
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
# emulators' own adb and their usual local ports
_EMULATOR_ADB = (r"Netease\MuMuPlayer\nx_main\adb.exe", r"Netease\MuMuPlayer-12.0\shell\adb.exe",
                 r"BlueStacks_nxt\HD-Adb.exe", r"LDPlayer\LDPlayer9\adb.exe", r"Nox\bin\nox_adb.exe",
                 r"Microvirt\MEmu\adb.exe")
EMULATOR_PORTS = (16384, 5555, 62001, 21503)
_NAME = re.compile(r"[^\w .()-]")


class PhoneError(RuntimeError):
    pass


def find_adb():
    found = shutil.which("adb")
    if found:
        return found
    candidates = [Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk" / "platform-tools" / "adb.exe",
                  Path(r"C:\Android\sdk\platform-tools\adb.exe")]
    if os.environ.get("ANDROID_HOME"):
        candidates.insert(0, Path(os.environ["ANDROID_HOME"]) / "platform-tools" / "adb.exe")
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", "")):
        if base:
            candidates += [Path(base) / rel for rel in _EMULATOR_ADB]
    return next((str(p) for p in candidates if p.is_file()), None)


class Adb:
    def __init__(self, path=None, runner=None):
        self.path = path or find_adb()
        if not self.path:
            raise PhoneError("adb wasn't found. Install Google's Android platform-tools (or an emulator that "
                             "comes with adb), or use the file route: export from the phone app and import here.")
        self._run = runner or self._subprocess

    def _subprocess(self, args, timeout):
        p = subprocess.run([self.path, *args], capture_output=True, timeout=timeout, creationflags=_NO_WINDOW)
        return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")

    def run(self, *args, timeout=60):
        try:
            return self._run(list(args), timeout)
        except subprocess.TimeoutExpired:
            raise PhoneError(f"adb didn't answer in time ({' '.join(args[:3])})")

    def devices(self):
        """[(serial, description)] of devices that allowed this PC."""
        _, out, _ = self.run("devices", "-l", timeout=20)
        found = []
        for line in out.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2 and parts[1] == "device":
                model = next((p.split(":", 1)[1] for p in parts[2:] if p.startswith("model:")), "")
                found.append((parts[0], model.replace("_", " ") or parts[0]))
        return found

    def connect_emulators(self):
        """Emulators listen on a local port without showing up in `adb devices` until connected."""
        for port in EMULATOR_PORTS:
            try:
                self.run("connect", f"127.0.0.1:{port}", timeout=5)
            except PhoneError:
                pass

    def has_app(self, serial):
        code, out, _ = self.run("-s", serial, "shell", "pm", "path", APP, timeout=20)
        return code == 0 and "package:" in out

    def pick(self):
        """The device with the phone app: (serial, description). Connects to local emulators if none
        is listed yet."""
        devs = self.devices()
        if not devs:
            self.connect_emulators()
            devs = self.devices()
        if not devs:
            raise PhoneError("No phone or emulator is connected. Turn on USB or wireless debugging and allow "
                             "this PC, or start the emulator.")
        with_app = [d for d in devs if self.has_app(d[0])]
        if not with_app:
            raise PhoneError("The Shinobi NEXUS Translator app isn't installed on " +
                             ", ".join(d[1] for d in devs) + ".")
        return with_app[0]

    def pull_texts(self, serial):
        """Path of a local copy of the phone app's list of the game's text."""
        tmp = Path(tempfile.mkdtemp(prefix="sntl-phone-")) / "texts.txt"
        code, out, err = self.run("-s", serial, "pull", f"{FILES}/state/texts.txt", str(tmp), timeout=120)
        if code != 0 or not tmp.exists():
            raise PhoneError("The phone app has no list of the game's text yet: open it and tap Translate once. "
                             + (err or out).strip()[:200])
        return tmp

    def push_file(self, serial, path, name):
        """Copy a translation file into the phone app's own files as `name`."""
        name = _NAME.sub("_", name)
        if not name.endswith(".txt"):
            name += ".txt"
        self.run("-s", serial, "shell", "mkdir", "-p", f"{FILES}/own", timeout=20)
        code, out, err = self.run("-s", serial, "push", str(path), f"{FILES}/own/{name}", timeout=120)
        if code != 0:
            raise PhoneError(f"Couldn't copy the file to the phone: {(err or out).strip()[:200]}")
        return f"{FILES}/own/{name}"
