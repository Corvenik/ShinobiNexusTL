"""Build helper: writes build/out/app.ico (the game's icon, from the installed game) and the Windows
version resource. Usage: python -I build/prepare.py <out dir>"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "service"))
from tlsvc import __version__, game  # noqa: E402
from tlsvc.launcher import game_dir, load_settings  # noqa: E402

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
ico = out / "app.ico"
gdir = game_dir(load_settings())
exe = gdir / game.EXE if gdir else None
if exe and exe.exists() and game.extract_icon(exe, ico):
    print(f"icon: the game's icon from {exe}")
else:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from tlsvc.ui import make_icon
    app = QApplication([])
    make_icon().pixmap(256, 256).save(str(ico), "ICO")
    print("icon: game not installed here, using the app's own icon")

v = tuple(int(x) for x in __version__.split(".")) + (0,)
(out / "version_info.txt").write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={v}, prodvers={v}, mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'Newangel105'),
      StringStruct('FileDescription', 'Shinobi NEXUS Translator'),
      StringStruct('FileVersion', '{__version__}'),
      StringStruct('InternalName', 'ShinobiNexusTranslator'),
      StringStruct('LegalCopyright', 'Unofficial fan tool. Not affiliated with the game or its publisher.'),
      StringStruct('OriginalFilename', 'ShinobiNexusTranslator.exe'),
      StringStruct('ProductName', 'Shinobi NEXUS Translator'),
      StringStruct('ProductVersion', '{__version__}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""", encoding="utf-8")
print(f"version: {__version__}")
