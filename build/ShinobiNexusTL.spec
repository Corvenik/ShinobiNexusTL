# PyInstaller spec for Shinobi NEXUS Translator. Run through build\build.ps1, which sets:
#   SNTL_ICON          .ico baked into the executables
#   SNTL_VERSION_FILE  Windows version resource
# Output: one folder "Shinobi NEXUS Translator" with
#   Shinobi NEXUS Translator.exe  the app
#   ShinobiNexusTranslator.exe    only the Fast launch request (service/dmm_helper.py). VPN split
#                                 tunnels match this name, so only DMM's request goes through the VPN;
#                                 opened directly, it just opens the app.
import os
from pathlib import Path

ROOT = Path(SPECPATH).parent
SERVICE = ROOT / "service"
TLSVC = SERVICE / "tlsvc"
APP_NAME = "Shinobi NEXUS Translator"
HELPER_NAME = "ShinobiNexusTranslator"
ICON = os.environ.get("SNTL_ICON") or None
VERSION = os.environ.get("SNTL_VERSION_FILE") or None

app = Analysis(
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
        # text in pictures (imported when a session starts)
        "tlsvc.ocr.session", "tlsvc.ocr.overlay", "tlsvc.ocr.meiki", "tlsvc.ocr.capture", "tlsvc.ocr.models",
        "numpy", "onnxruntime",
    ],
    excludes=["tkinter", "_tkinter"],
)
helper = Analysis(
    [str(SERVICE / "dmm_helper.py")],
    pathex=[str(SERVICE)],
    datas=[(str(TLSVC / "defaults"), "tlsvc/defaults")],
    hiddenimports=["cryptography.hazmat.primitives.ciphers.aead"],
    excludes=["tkinter", "_tkinter", "PySide6", "shiboken6", "frida", "anthropic", "jwt", "numpy", "onnxruntime"],
)

app_exe = EXE(PYZ(app.pure), app.scripts, [], exclude_binaries=True, name=APP_NAME, debug=False, strip=False,
              upx=False, console=False, icon=ICON, version=VERSION)
helper_exe = EXE(PYZ(helper.pure), helper.scripts, [], exclude_binaries=True, name=HELPER_NAME, debug=False,
                 strip=False, upx=False, console=False, icon=ICON, version=VERSION)
coll = COLLECT(app_exe, app.binaries, app.datas, helper_exe, helper.binaries, helper.datas,
               strip=False, upx=False, name=APP_NAME)
