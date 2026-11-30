# PyInstaller spec for Shinobi NEXUS Translator. Run through build\build.ps1, which sets:
#   SNTL_ONEFILE=1|0   single .exe, or a folder (portable zip)
#   SNTL_ICON          .ico baked into the exe
#   SNTL_VERSION_FILE  Windows version resource
import os
from pathlib import Path

ROOT = Path(SPECPATH).parent
SERVICE = ROOT / "service"
TLSVC = SERVICE / "tlsvc"
NAME = "ShinobiNexusTranslator"
ONEFILE = os.environ.get("SNTL_ONEFILE") == "1"

a = Analysis(
    [str(SERVICE / "app_main.py")],
    pathex=[str(SERVICE)],
    datas=[
        (str(TLSVC / "agent" / "hook.js"), "tlsvc/agent"),
        (str(TLSVC / "models.json"), "tlsvc"),
        (str(TLSVC / "defaults"), "tlsvc/defaults"),
    ],
    hiddenimports=[
        "tlsvc.cloud.chatgpt", "tlsvc.cloud.ollama", "tlsvc.cloud.providers", "tlsvc.cloud.secrets",
        "jwt", "cryptography.hazmat.primitives.ciphers.aead", "anthropic",
    ],
    excludes=["tkinter", "_tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)
common = dict(name=NAME, debug=False, strip=False, upx=False, console=False,
              icon=os.environ.get("SNTL_ICON") or None, version=os.environ.get("SNTL_VERSION_FILE") or None)

if ONEFILE:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], runtime_tmpdir=None, **common)
else:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, **common)
    coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name=NAME)
