"""Shinobi NEXUS Translator. Double-click (runs with the app's own pythonw, no console)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "service"))
from tlsvc.ui import main  # noqa: E402

sys.exit(main())
