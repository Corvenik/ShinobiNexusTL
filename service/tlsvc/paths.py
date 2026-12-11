"""All locations.

Running from source: everything lives in the repository folder (it can be moved).
Installed app (PyInstaller): read-only files come from the bundle; user data lives in
%LOCALAPPDATA%\\ShinobiNexusTL (SNTL_DATA_DIR overrides it for build checks).
"""
import os
import shutil
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
PACKAGE = Path(__file__).resolve().parent                 # tlsvc/ (inside the bundle when frozen)
BUNDLE = Path(getattr(sys, "_MEIPASS", PACKAGE.parents[1]))

if FROZEN:
    if os.environ.get("SNTL_DATA_DIR"):                   # build checks use a throwaway folder
        ROOT = Path(os.environ["SNTL_DATA_DIR"])
    else:
        ROOT = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ShinobiNexusTL"
else:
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
# English versions of the game's pictures with Japanese drawn in them, per language (pictures.py): the
# `pictures` folder of the installation, where anyone can put their own; from source: data\pictures.
PICTURES = (Path(sys.executable).resolve().parent / "pictures") if FROZEN else DATA / "pictures"
EXPORT = EXPORT_DIR / "en" / "Text" / "tm_export.txt"
AGENT = PACKAGE / "agent" / "hook.js"
MODEL_CATALOG = PACKAGE / "models.json"
DEFAULTS = PACKAGE / "defaults"
SANDBOX_EXE = ROOT / "sandbox" / "game" / "ShinoviNexus.exe"   # developer test copy (direct mode)
# Translation files people share: the `translations` folder of the installation (from source: of
# the repository). Replacing a file there is all it takes to use someone else's translation.
TRANSLATIONS = (Path(sys.executable).resolve().parent if FROZEN else ROOT) / "translations"
# Ready-made translations downloaded in the app (ready.py): kept with the user's data, like models.
READY = DATA / "translations"


def export_path(lang: str) -> Path:
    return EXPORT_DIR / lang / "Text" / "tm_export.txt"


def _sha(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


# Files shipped by earlier versions without a .shipped marker (1.0.0): recognised by content.
_EARLIER_SHIPPED = {"glossary.tsv": {"9a07459757ebba9c660000c0ba0228cc0e1a136afd93aa4878f8a5e8869f2062"}}


def _seed():
    """Copy the shipped glossary and validated-build list where the app can update them. A copy
    the user never edited follows newer shipped versions; an edited one is left alone. The hash
    of the last shipped copy is kept in <file>.shipped."""
    for default, target in ((DEFAULTS / "glossary.tsv", GLOSSARY), (DEFAULTS / "validated_builds.json", VALIDATED)):
        marker = target.with_name(target.name + ".shipped")
        try:
            if not default.exists():
                continue
            new = _sha(default)
            if target.exists():
                current = _sha(target)
                old = marker.read_text(encoding="utf-8").strip() if marker.exists() else ""
                if current == new:          # already current: remember it as shipped
                    if old != new:
                        marker.write_text(new, encoding="utf-8")
                    continue
                unedited = current == old if old else current in _EARLIER_SHIPPED.get(target.name, ())
                if not unedited:
                    continue   # edited by the user (or of unknown origin): never overwrite
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(default, target)
            marker.write_text(new, encoding="utf-8")
        except OSError:
            pass


_seed()
