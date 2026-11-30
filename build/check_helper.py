"""Build check: start the Fast launch helper exactly as the app does (piped, windowless) with DMM's
folder pointed at an empty directory, so it answers "not installed" without contacting DMM.
Usage: python -I build/check_helper.py <helper exe> <scratch dir>"""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "service"))
from tlsvc.dmm import LaunchUnavailable, parse_helper_output  # noqa: E402

helper, scratch = Path(sys.argv[1]), Path(sys.argv[2])
empty = scratch / "empty-appdata"
empty.mkdir(parents=True, exist_ok=True)
env = dict(os.environ, APPDATA=str(empty), SNTL_DATA_DIR=str(scratch / "helper-data"))
r = subprocess.run([str(helper), "--fast-launch-plan", ""], stdin=subprocess.DEVNULL, capture_output=True,
                   timeout=60, env=env, creationflags=0x08000000)
try:
    parse_helper_output(r.stdout)
    sys.exit("helper check failed: it reported a launch plan with no DMM install")
except LaunchUnavailable as e:
    if "isn't installed" not in str(e):
        sys.exit(f"helper check failed: {e}")
    print(f"helper ok: answered '{e}'")
