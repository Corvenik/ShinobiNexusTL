"""All locations.

Running from source: everything lives in the repository folder (it can be moved).
Built app (PyInstaller): read-only files come from the bundle; user data lives
  - next to the exe when a `portable.txt` file sits beside it (portable zip), or
  - in %LOCALAPPDATA%\\ShinobiNexusTL (single-file exe).
"""
import os
import shutil
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
PACKAGE = Path(__file__).resolve().parent                 # tlsvc/ (inside the bundle when frozen)
BUNDLE = Path(getattr(sys, "_MEIPASS", PACKAGE.parents[1]))

if FROZEN:
    _exe_dir = Path(sys.executable).resolve().parent
    PORTABLE = (_exe_dir / "portable.txt").exists()
    if os.environ.get("SNTL_DATA_DIR"):                   # build checks use a throwaway folder
        ROOT = Path(os.environ["SNTL_DATA_DIR"])
    elif PORTABLE:
        ROOT = _exe_dir
    else:
        ROOT = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ShinobiNexusTL"
else:
    PORTABLE = False
    ROOT = PACKAGE.parents[1]

SERVICE = ROOT / "service"
DATA = ROOT / "data"
LOGS = DATA / "logs"
SESSIONS = DATA / "sessions"
MODELS = ROOT / "models"
VENDOR = ROOT / "vendor"
TM_PATH = DATA / "tm.sqlite"
GLOSSARY = ROOT / "glossary" / "glossary.tsv"
SETTINGS = DATA / "settings.json"
VALIDATED = DATA / "validated_builds.json"
BUILD_CACHE = DATA / "build_cache.json"
EXPORT_DIR = DATA / "export"
EXPORT = EXPORT_DIR / "en" / "Text" / "tm_export.txt"
AGENT = PACKAGE / "agent" / "hook.js"
MODEL_CATALOG = PACKAGE / "models.json"
DEFAULTS = PACKAGE / "defaults"
SANDBOX_EXE = ROOT / "sandbox" / "game" / "ShinoviNexus.exe"   # developer test copy (direct mode)


def export_path(lang: str) -> Path:
    return EXPORT_DIR / lang / "Text" / "tm_export.txt"


def _seed():
    """First run: copy the shipped glossary and validated-build list where the app can update them."""
    for default, target in ((DEFAULTS / "glossary.tsv", GLOSSARY), (DEFAULTS / "validated_builds.json", VALIDATED)):
        try:
            if default.exists() and not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(default, target)
        except OSError:
            pass


_seed()
