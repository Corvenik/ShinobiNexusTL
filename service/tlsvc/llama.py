"""llama.cpp runtime (pinned Vulkan build) and llama-server process management.

Vulkan runs on NVIDIA, AMD and Intel GPUs with their normal drivers, so one runtime serves all.
Layers are placed with llama.cpp's automatic fitting (`-ngl auto`, `--fit on`): everything on the
GPU when it fits, a GPU/CPU split on smaller cards. CPU-only is the fallback when no GPU works.
"""
import ctypes
import hashlib
import json
import re
import socket
import subprocess
import time
import urllib.request
import zipfile
from ctypes import wintypes
from pathlib import Path

from .paths import LOGS, VENDOR

RUNTIME = {
    "tag": "b12864",
    "file": "llama-b12864-bin-win-vulkan-x64.zip",
    "url": "https://github.com/ggml-org/llama.cpp/releases/download/b12864/llama-b12864-bin-win-vulkan-x64.zip",
    "sha256": "9d2ceff2e3c27cea02e6ccdacce21519e18487dd72c973d0737c386df7188e85",
}
CREATE_NO_WINDOW = 0x08000000


def runtime_dir() -> Path:
    return VENDOR / f"llama.cpp-{RUNTIME['tag']}" / "bin"


def server_exe() -> Path:
    return runtime_dir() / "llama-server.exe"


def ensure_runtime(progress=None):
    if server_exe().exists():
        return
    base = runtime_dir().parent
    base.mkdir(parents=True, exist_ok=True)
    zpath = base / RUNTIME["file"]
    req = urllib.request.Request(RUNTIME["url"], headers={"User-Agent": "ShinobiNexusTL-launcher"})
    with urllib.request.urlopen(req, timeout=60) as r, open(zpath, "wb") as f:
        total, done = int(r.headers.get("Content-Length") or 0), 0
        for chunk in iter(lambda: r.read(1 << 20), b""):
            f.write(chunk)
            done += len(chunk)
            if progress:
                progress("runtime", done, total)
    if hashlib.sha256(zpath.read_bytes()).hexdigest() != RUNTIME["sha256"]:
        zpath.unlink()
        raise IOError("llama.cpp download failed its SHA-256 check")
    with zipfile.ZipFile(zpath) as z:
        for name in z.namelist():
            if name.startswith(("/", "\\")) or ".." in Path(name).parts or ":" in name:
                raise IOError(f"unsafe path in archive: {name}")
        z.extractall(runtime_dir())


_DEVICE = re.compile(r"^\s*(\w+\d+):\s*(.+?)\s*\((\d+)\s*MiB,\s*(\d+)\s*MiB free\)")


def parse_devices(text: str):
    """[(id, name, total MiB, free MiB)] from `llama-server --list-devices` output."""
    return [(m.group(1), m.group(2), int(m.group(3)), int(m.group(4)))
            for m in map(_DEVICE.match, text.splitlines()) if m]


def list_devices():
    """GPUs llama.cpp can use (empty: none, so the model runs on the CPU)."""
    try:
        r = subprocess.run([str(server_exe()), "--list-devices"], capture_output=True, timeout=30,
                           creationflags=CREATE_NO_WINDOW, cwd=str(runtime_dir()))
        return parse_devices(r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace"))
    except (OSError, subprocess.TimeoutExpired):
        return []


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Job:
    """Windows job object with KILL_ON_JOB_CLOSE: children die with the launcher."""

    def __init__(self):
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        self.k32 = k32
        self.handle = k32.CreateJobObjectW(None, None)

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rb", "wb", "ob")]

        class EXTENDED(ctypes.Structure):
            _fields_ = [("Basic", BASIC), ("Io", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        info = EXTENDED()
        info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        k32.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info))

    def add(self, popen):
        self.k32.AssignProcessToJobObject(self.handle, wintypes.HANDLE(int(popen._handle)))


_JOB = None


SLOTS = 3


class Server:
    def __init__(self, model, gpu_layers="auto", ctx=8192, cpu_only=False):
        self.model = model
        # 99 was the old fixed default ("all layers"); auto fits the layers to the free VRAM instead
        self.gpu_layers = "auto" if gpu_layers in (None, 99, "99") else gpu_layers
        self.ctx = ctx
        self.cpu_only = cpu_only
        self.port = None
        self.proc = None
        self.log_path = LOGS / "llama-server.log"

    @property
    def base_url(self):
        return f"http://127.0.0.1:{self.port}"

    def start(self):
        global _JOB
        if not server_exe().exists():
            raise FileNotFoundError("llama.cpp runtime missing")
        LOGS.mkdir(parents=True, exist_ok=True)
        self.port = free_port()
        # Three slots on a GPU: game text, news pages and text in pictures are translated side by side
        # instead of queueing behind each other. The context is shared, so it grows to keep 4096
        # tokens per request.
        slots = 1 if self.cpu_only else SLOTS
        ctx = max(int(self.ctx), 4096 * slots)
        cmd = [str(server_exe()), "-m", str(self.model.path), "--host", "127.0.0.1", "--port", str(self.port),
               "-c", str(ctx), "-np", str(slots), "--jinja"]
        cmd += ["-dev", "none", "-ngl", "0"] if self.cpu_only else ["-ngl", str(self.gpu_layers)]
        log = open(self.log_path, "w", encoding="utf-8", errors="replace")
        self.proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     creationflags=CREATE_NO_WINDOW, cwd=str(runtime_dir()))
        log.close()
        try:
            _JOB = _JOB or _Job()
            _JOB.add(self.proc)
        except OSError:
            pass  # still stopped explicitly on exit

    def log_tail(self, n=15):
        try:
            return "\n".join(self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-n:])
        except OSError:
            return ""

    def wait_ready(self, timeout=300, cancel=None):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if cancel is not None and cancel.is_set():
                raise InterruptedError("cancelled")
            if self.proc.poll() is not None:
                raise RuntimeError(f"llama-server exited ({self.proc.returncode}):\n{self.log_tail()}")
            try:
                with urllib.request.urlopen(self.base_url + "/health", timeout=2) as r:
                    if json.loads(r.read()).get("status") == "ok":
                        return
            except OSError:
                pass
            time.sleep(0.5)
        raise TimeoutError(f"llama-server not ready after {timeout}s:\n{self.log_tail()}")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None
