"""Secrets never enter settings files or logs.

  WindowsSecrets   API keys in Windows Credential Manager (CredReadW/CredWriteW).
  ProtectedStore   JSON records encrypted with DPAPI (bound to the Windows user), for OAuth tokens.

Adapted from DanteTL (Apache-2.0, https://github.com/nhmelo/danteTL):
src/dantetl/translation/cloud/credentials.py and protected_store.py.
"""
import ctypes
import json
import os
import re
import tempfile
from ctypes import wintypes
from pathlib import Path


def valid_credential(value, limit=16_384) -> bool:
    """Reject whitespace/control/Unicode before an HTTP library could echo it in an error."""
    return isinstance(value, str) and 1 <= len(value) <= limit and all(33 <= ord(c) <= 126 for c in value)


class _Credential(ctypes.Structure):
    _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
                ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]


class WindowsSecrets:
    def __init__(self, namespace="ShinobiNexusTL/cloud"):
        self._ns = namespace
        api = ctypes.WinDLL("advapi32", use_last_error=True)
        api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(_Credential))]
        api.CredReadW.restype = wintypes.BOOL
        api.CredWriteW.argtypes = [ctypes.POINTER(_Credential), wintypes.DWORD]
        api.CredWriteW.restype = wintypes.BOOL
        api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        api.CredDeleteW.restype = wintypes.BOOL
        api.CredFree.argtypes = [ctypes.c_void_p]
        api.CredFree.restype = None
        self._api = api

    def read(self, key):
        ptr = ctypes.POINTER(_Credential)()
        if not self._api.CredReadW(f"{self._ns}/{key}", 1, 0, ctypes.byref(ptr)):
            if ctypes.get_last_error() == 1168:  # ERROR_NOT_FOUND
                return None
            raise OSError("Windows could not read the saved key")
        try:
            c = ptr.contents
            if c.CredentialBlobSize > 4096:
                raise ValueError("saved key is too large")
            value = ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize).decode("ascii")
            if not valid_credential(value, 4096):
                raise ValueError("saved key is malformed: enter it again")
            return value
        finally:
            ctypes.memset(ptr.contents.CredentialBlob, 0, ptr.contents.CredentialBlobSize)
            self._api.CredFree(ptr)

    def write(self, key, secret):
        secret = secret.strip()
        if not valid_credential(secret, 4096):
            raise ValueError("enter a valid key without spaces")
        value = secret.encode("ascii")
        blob = (ctypes.c_ubyte * len(value)).from_buffer_copy(value)
        c = _Credential()
        c.Type, c.Persist = 1, 2   # CRED_TYPE_GENERIC, CRED_PERSIST_LOCAL_MACHINE
        c.TargetName = f"{self._ns}/{key}"
        c.UserName = "ShinobiNexusTL"
        c.CredentialBlobSize = len(value)
        c.CredentialBlob = blob
        try:
            if not self._api.CredWriteW(ctypes.byref(c), 0):
                raise OSError("Windows could not save the key")
        finally:
            ctypes.memset(blob, 0, len(value))

    def delete(self, key):
        if not self._api.CredDeleteW(f"{self._ns}/{key}", 1, 0) and ctypes.get_last_error() != 1168:
            raise OSError("Windows could not remove the saved key")


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def dpapi(data: bytes, decrypt=False) -> bytes:
    raw = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    src, out = _Blob(len(data), raw), _Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    call = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    call.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                     ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    call.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    try:
        if not call(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):  # CRYPTPROTECT_UI_FORBIDDEN
            raise OSError("Windows could not " + ("unlock" if decrypt else "protect") + " the data")
        return ctypes.string_at(out.data, out.size)
    finally:
        ctypes.memset(raw, 0, len(data))
        if out.data:
            if decrypt:
                ctypes.memset(out.data, 0, out.size)
            kernel.LocalFree(out.data)


class ProtectedStore:
    def __init__(self, directory: Path):
        self.directory = Path(directory)

    def _path(self, key):
        if not re.fullmatch(r"(?:account-[0-9a-f]{32}|host)", key):
            raise ValueError("invalid record id")
        return self.directory / (key + ".dat")

    def read(self, key):
        p = self._path(key)
        if not p.exists():
            return {}
        if p.stat().st_size > 131_072:
            raise ValueError("record too large")
        value = json.loads(dpapi(p.read_bytes(), decrypt=True))
        if not isinstance(value, dict) or value.get("key") != key or not isinstance(value.get("value"), dict):
            raise ValueError("record does not match")
        return value["value"]

    def write(self, key, value):
        self.directory.mkdir(parents=True, exist_ok=True)
        data = json.dumps({"key": key, "value": value}, ensure_ascii=False).encode("utf-8")
        blob = dpapi(data)
        fd, tmp = tempfile.mkstemp(dir=self.directory, suffix=".tmp")
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
        os.replace(tmp, self._path(key))

    def delete(self, key):
        self._path(key).unlink(missing_ok=True)

    def account_keys(self):
        return tuple(sorted(p.stem for p in self.directory.glob("account-*.dat")))[:8]
