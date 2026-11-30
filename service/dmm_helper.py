"""ShinobiNexusTranslator.exe: the Fast launch request, in its own small process.

DMM's launch server only answers Japanese connections. A VPN split tunnel matches apps by process
name (WireSock: by name prefix), so users add "ShinobiNexusTranslator" to the tunnel and only this
request goes through Japan. The app itself is "Shinobi NEXUS Translator.exe" (with spaces, which
that rule doesn't match), so model downloads, cloud providers and the game keep the normal connection.

  ShinobiNexusTranslator.exe --fast-launch-plan [game folder]
      prints one JSON line on stdout for the app:
        {"ok": true, "argv": [...], "cwd": "...", "exe": "...", "version": "..."}
        {"ok": false, "reason": "..."}
      The arguments are session data: they only go to the app through the pipe, never to a file or log.
  ShinobiNexusTranslator.exe   (anything else, e.g. an old shortcut from 1.0.1)
      opens the app.
"""
import json
import subprocess
import sys
from pathlib import Path

FLAG = "--fast-launch-plan"
APP_EXE = "Shinobi NEXUS Translator.exe"


def plan(game_dir):
    from tlsvc import net
    from tlsvc.dmm import LaunchUnavailable, plan_launch
    net.install()
    try:
        p = plan_launch(Path(game_dir) if game_dir else None)
        return {"ok": True, "argv": p.argv, "cwd": p.cwd, "exe": p.exe, "version": p.version}
    except LaunchUnavailable as e:
        return {"ok": False, "reason": str(e)}
    except Exception as e:   # never a traceback with request details
        return {"ok": False, "reason": f"the launch helper failed ({type(e).__name__})"}


def main():
    if FLAG in sys.argv:
        i = sys.argv.index(FLAG)
        out = plan(sys.argv[i + 1] if len(sys.argv) > i + 1 else "")
        if sys.stdout is not None:
            sys.stdout.write(json.dumps(out) + "\n")
            sys.stdout.flush()
        return 0
    app = Path(sys.executable).with_name(APP_EXE)
    if getattr(sys, "frozen", False) and app.exists():
        subprocess.Popen([str(app), *sys.argv[1:]], cwd=str(app.parent), close_fds=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
