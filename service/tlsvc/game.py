"""Game install, build validation, official launch and process watching."""
import ctypes
import hashlib
import json
import os
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

from .paths import BUILD_CACHE, VALIDATED

PRODUCT = "shinonex"
EXE = "ShinoviNexus.exe"
DMM_URL = "dmmgameplayer://play/GCL/shinonex/cl/win"
METADATA = "ShinoviNexus_Data/il2cpp_data/Metadata/global-metadata.dat"
CODE_FILES = ["GameAssembly.dll", METADATA, "UnityPlayer.dll"]   # same order as tools/fingerprint.py


def dmm_install_dir():
    cnf = Path(os.environ.get("APPDATA", "")) / "dmmgameplayer5" / "dmmgame.cnf"
    try:
        for c in json.loads(cnf.read_text(encoding="utf-8")).get("contents", []):
            if c.get("productId") == PRODUCT:
                return Path(c["detail"]["path"])
    except (OSError, ValueError, KeyError):
        pass
    return None


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _unity_version(dll: Path) -> str:
    try:
        import pefile
        pe = pefile.PE(str(dll), fast_load=True)
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
        for group in getattr(pe, "FileInfo", None) or []:
            for entry in group if isinstance(group, list) else [group]:
                for table in getattr(entry, "StringTable", []) or []:
                    v = table.entries.get(b"ProductVersion")
                    if v:
                        return v.decode(errors="replace")
    except Exception:
        pass
    return "unknown"


def build_info(game_dir: Path) -> dict:
    """Code fingerprint of the install; hashes are cached by (size, mtime)."""
    try:
        cache = json.loads(BUILD_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    hashes = []
    for rel in CODE_FILES:
        p = game_dir / rel
        st = p.stat()
        key = f"{p}|{st.st_size}|{int(st.st_mtime)}"
        if key not in cache:
            cache[key] = _sha(p)
        hashes.append(cache[key])
    BUILD_CACHE.parent.mkdir(parents=True, exist_ok=True)
    BUILD_CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    with open(game_dir / METADATA, "rb") as f:
        head = f.read(8)
    meta = int.from_bytes(head[4:8], "little") if head[:4] == bytes.fromhex("AF1BB1FA") else None
    return {"dir": str(game_dir), "unity": _unity_version(game_dir / "UnityPlayer.dll"), "metadata": meta,
            "code_fingerprint": hashlib.sha256("".join(hashes).encode()).hexdigest()}


def extract_icon(exe: Path, out: Path) -> bool:
    """Write the exe's main icon (its first RT_GROUP_ICON, as Explorer shows it) to an .ico file."""
    import struct

    import pefile
    pe = pefile.PE(str(exe), fast_load=True)
    pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
    images, group = {}, None
    root = getattr(pe, "DIRECTORY_ENTRY_RESOURCE", None)
    for rtype in (root.entries if root else []):
        if rtype.id not in (3, 14):          # RT_ICON, RT_GROUP_ICON
            continue
        for name in rtype.directory.entries:
            for lang in name.directory.entries:
                s = lang.data.struct
                data = pe.get_data(s.OffsetToData, s.Size)
                if rtype.id == 3:
                    images.setdefault(name.id, data)
                elif group is None:
                    group = data
    if not group:
        return False
    count = struct.unpack_from("<H", group, 4)[0]
    entries, blobs = [], []
    for i in range(count):
        w, h, colors, _, planes, bits, size, nid = struct.unpack_from("<BBBBHHIH", group, 6 + i * 14)
        if nid in images:
            entries.append((w, h, colors, planes, bits, images[nid]))
    if not entries:
        return False
    offset = 6 + 16 * len(entries)
    head = struct.pack("<HHH", 0, 1, len(entries))
    for w, h, colors, planes, bits, data in entries:
        head += struct.pack("<BBBBHHII", w, h, colors, 0, planes, bits, len(data), offset)
        offset += len(data)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_bytes(head + b"".join(e[5] for e in entries))
    tmp.replace(out)
    return True


def _validated():
    try:
        return json.loads(VALIDATED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def check_build(info) -> str:
    """validated | new-code (same Unity + metadata as a validated build) | new-engine"""
    reg = _validated()
    if info["code_fingerprint"] in reg:
        return "validated"
    engines = {(v.get("unity"), v.get("metadata")) for v in reg.values()}
    return "new-code" if (info["unity"], info["metadata"]) in engines else "new-engine"


def mark_validated(info, note):
    reg = _validated()
    reg[info["code_fingerprint"]] = {"unity": info["unity"], "metadata": info["metadata"],
                                    "validated_at": datetime.now().isoformat(timespec="seconds"), "note": note}
    VALIDATED.parent.mkdir(parents=True, exist_ok=True)
    VALIDATED.write_text(json.dumps(reg, indent=1), encoding="utf-8")


# ---------- processes ----------
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_k32.OpenProcess.restype = wintypes.HANDLE


class _PE32(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]


def _image_path(pid):
    h = _k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        return buf.value if _k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else None
    finally:
        _k32.CloseHandle(h)


def processes(name=EXE):
    snap = _k32.CreateToolhelp32Snapshot(0x2, 0)
    out = []
    try:
        e = _PE32()
        e.dwSize = ctypes.sizeof(e)
        ok = _k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            if e.szExeFile.lower() == name.lower():
                out.append((e.th32ProcessID, _image_path(e.th32ProcessID)))
            ok = _k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        _k32.CloseHandle(snap)
    return out


def is_alive(pid) -> bool:
    h = _k32.OpenProcess(0x1000, False, pid)
    if not h:
        return False
    try:
        code = wintypes.DWORD()
        return bool(_k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
    finally:
        _k32.CloseHandle(h)


def wait_for_process(timeout, cancel=None, exclude=()):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if cancel is not None and cancel.is_set():
            return None
        for pid, path in processes():
            if pid not in exclude:
                return pid, path
        time.sleep(0.05)
    return None


def launch_dmm():
    os.startfile(DMM_URL)
