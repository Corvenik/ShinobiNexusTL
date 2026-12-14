"""Headless launcher (testing and automation). Same Controller as the GUI.

  python -I launcher_cli.py --play [--mode dmm|dmm-official|custom|direct] [--model KEY]
  python -I launcher_cli.py --play --mode custom --game-args "-screen-width 1280 -screen-height 720"
  python -I launcher_cli.py --prepare
  python -I launcher_cli.py --play --mode direct --seconds 60 --shots 15 30 55   (test: stops the game after N s)
"""
import argparse
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tlsvc import game  # noqa: E402
from tlsvc.launcher import Controller  # noqa: E402
from tlsvc.paths import DATA, ROOT  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")


def main():
    from tlsvc import net
    net.install()
    ap = argparse.ArgumentParser()
    ap.add_argument("--play", action="store_true")
    ap.add_argument("--prepare", action="store_true")
    ap.add_argument("--mode", choices=["dmm", "dmm-official", "custom", "direct"])
    ap.add_argument("--game-args", default="", help="custom mode: parameters for the game's ShinoviNexus.exe")
    ap.add_argument("--model")
    ap.add_argument("--engine", choices=["local", "cloud", "dictionary"])
    ap.add_argument("--lang")
    ap.add_argument("--seconds", type=int, help="test only: end the game after N seconds")
    ap.add_argument("--shots", type=int, nargs="*", default=[])
    ap.add_argument("--wait", type=int, default=120,
                    help="without --seconds: stay attached this many seconds (the game keeps running)")
    ap.add_argument("--force-live", nargs="*", default=[], help="test only: withhold these texts from dictionary and memory")
    ap.add_argument("--simulate-dmm", action="store_true",
                    help="test only: start the sandbox exe like DMM would (no Frida spawn), then attach")
    a = ap.parse_args()

    done = threading.Event()
    last_stats = {}

    def emit(kind, payload=None):
        if kind == "stats":
            last_stats.update(payload)
            return
        if kind == "progress":
            what, d, t = payload
            if t and d in (t,) or (t and d % max(1, t // 10) == 0):
                print(f"[progress] {what} {d}/{t}", flush=True)
            return
        print(f"[{kind}] {payload}", flush=True)
        if kind == "finished":
            done.set()

    c = Controller(emit)
    if a.mode:
        c.settings["launch_mode"] = a.mode
    if a.game_args:
        c.settings["custom_args"] = a.game_args
    if a.model:
        c.settings["model"] = a.model
    if a.engine:
        c.settings["engine"] = a.engine
    if a.lang:
        c.settings["target_lang"] = a.lang
    c.test_force_live = set(a.force_live)
    if a.simulate_dmm:
        c.settings["launch_mode"] = "dmm-official"
        c.test_launch_cmd = [c.settings["direct_exe"], "-logFile", str(DATA / "logs" / "game-direct.log")]
    started = c.play() if a.play else c.prepare() if a.prepare else False
    if not started:
        ap.error("choose --play or --prepare")

    if a.seconds:
        t0 = time.time()
        shots = sorted(a.shots)
        out = DATA / "test-shots"
        out.mkdir(parents=True, exist_ok=True)
        while not done.is_set() and time.time() - t0 < a.seconds:
            if shots and time.time() - t0 >= shots[0]:
                t = shots.pop(0)
                procs = game.processes()
                if procs:
                    png = out / f"shot_{t:03d}s.png"
                    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                        str(ROOT / "tools" / "screenshot_window.ps1"), "-ProcessId", str(procs[0][0]),
                                        "-Out", str(png)], capture_output=True, text=True)
                    print(f"[shot] {t}s {r.stdout.strip()} {png} stats={last_stats}", flush=True)
            time.sleep(0.5)
        for pid, _ in game.processes():
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
    if not done.wait(120 if a.seconds else a.wait):
        c.stop()                     # detach; the game keeps running untranslated
        done.wait(30)
    print(f"[final stats] {last_stats}")


if __name__ == "__main__":
    main()
