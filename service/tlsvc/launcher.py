"""One play session: translation engine -> live translator -> game launch -> hook -> cleanup.

Events go to emit(kind, payload): log, status, progress, stats, build, error, finished.
Launch modes (settings["launch_mode"]):
  dmm           silent launch with DMM Game Player's saved login (FastLauncher method), falling
                back to the official DMM launch whenever that isn't possible (default)
  dmm-official  always the official launch through DMM Game Player, then attach
  custom        the game's own ShinoviNexus.exe, started directly with the parameters typed in
                settings["custom_args"]; no DMM Game Player
  direct        test copy of the game, no login
"""
import json
import os
import subprocess
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

from . import dmm, game, packs, pictures, pipeline, webview, xunity
from .db import RANK, TM
from .engine import Engine
from .glossary import Glossary
from .hook import HookSession, guard_ok
from .live import LiveTranslator
from .llama import free_port
from .ocr.text import OwnedText
from .webview import WebTranslator
from .window import Resizer
from .paths import GLOSSARY, LOGS, SANDBOX_EXE, SETTINGS, TM_PATH, export_path

DEFAULTS = {
    "engine": "local",               # local | cloud | dictionary
    "model": "gemma-4-e4b",          # local model key (models.json)
    "cloud_provider": "claude",
    "cloud_model": {},               # provider -> model id
    "ollama_url": "http://127.0.0.1:11434",
    "chatgpt_account": "",
    "cloud_limit": 1000,             # cloud requests per play session
    "cloud_rpm": 120,
    "target_lang": "en",
    "game_dir": "",                  # empty = the folder DMM Game Player installed the game in
    "launch_mode": "dmm",
    "custom_args": "",               # "custom" mode: the parameters ShinoviNexus.exe runs with
    "direct_exe": str(SANDBOX_EXE),
    "gpu_layers": "auto",            # llama.cpp fits the layers to the GPU's free memory
    "ctx": 8192,
    "fit_text": True,                # wrap/auto-size translated text that would overflow its box
    "translate_web": True,           # translate the in-game web pages (news, gacha rates) in place
    "ocr": True,                     # translate text drawn in pictures (buttons, banners), as an overlay
    "pictures": False,               # show English versions of menu pictures (pictures.py); text in pictures
                                     # (ocr) is off meanwhile, and "ocr_before_pictures" remembers it
    "resizable_window": False,       # let the player resize the game window (window.py)
    "fps_limit": 0,                  # the frame rate the game is drawn at (the game asks for 30; hook.js):
                                     # 0 = the game's own, 60/120/165 = a cap, "monitor" = the monitor's refresh
                                     # rate (VSync), "unlimited" = no cap. 1.6.0's "fps60" and 1.6.1's
                                     # "fps_monitor" carry over to it
    "close_with_game": True,
    "allow_new_engine": False,       # hook a Unity/IL2CPP version never validated before
}


def load_settings():
    s = dict(DEFAULTS)
    try:
        saved = json.loads(SETTINGS.read_text(encoding="utf-8-sig"))
        if isinstance(saved, dict):
            if "fps60" in saved:                       # 1.6.0's 60 fps option
                saved.setdefault("fps_monitor", bool(saved.pop("fps60")))
            if "fps_monitor" in saved:                 # 1.6.1's monitor-refresh-rate option
                saved.setdefault("fps_limit", "monitor" if saved.pop("fps_monitor") else 0)
        s.update(saved)
    except (OSError, ValueError):
        pass
    return s


def save_settings(s):
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(SETTINGS)


def game_dir(settings):
    """The game folder: the user's choice if it holds the game, else DMM Game Player's install."""
    chosen = settings.get("game_dir")
    if chosen and (Path(chosen) / game.EXE).exists():
        return Path(chosen)
    found = game.dmm_install_dir()
    return found if found and (found / game.EXE).exists() else None


def split_args(text):
    """The parameters typed in the app, split the way a command line is: spaces separate parameters,
    and one can be wrapped in "..." or '...' to keep the spaces inside it."""
    args, cur, quote = [], [], None
    for ch in text or "":
        if quote:
            if ch == quote:
                quote = None
            else:
                cur.append(ch)
        elif ch in "\"'":
            quote = ch
        elif ch.isspace():
            if cur:
                args.append("".join(cur))
                cur = []
        else:
            cur.append(ch)
    if cur:
        args.append("".join(cur))
    return args


def dictionary_pairs(lang="en"):
    """What the hook gets: everything already known (see dictionary.py for what wins)."""
    from .dictionary import table
    return [[s, t] for s, t in table(lang).items()]


def picture_files(lang="en"):
    """English versions of the game's pictures with Japanese drawn in them: pictures/<lang>/<sprite>.png."""
    return pictures.files(lang)


def export_dictionary(lang="en"):
    tm = TM(TM_PATH, lang)
    try:
        rows = tm.translated(RANK["provisional"])
        out = export_path(lang)
        out.parent.mkdir(parents=True, exist_ok=True)
        body = [f"// Exported {datetime.now():%Y-%m-%d %H:%M} ({len(rows)} entries, {lang}). "
                "Edit via the translation memory, not here."]
        body += [xunity.line(r["source"], r["translation"]) for r in rows]
        out.write_text("\n".join(body) + "\n", encoding="utf-8")
        return len(rows)
    finally:
        tm.close()


def memory_counts(lang="en"):
    tm = TM(TM_PATH, lang)
    try:
        return tm.stats()
    finally:
        tm.close()


class Controller:
    def __init__(self, emit):
        self._emit = emit
        self.settings = load_settings()
        self.cancel = threading.Event()
        self.thread = None
        self.test_force_live = set()   # test only: withheld from dictionary and memory
        self.test_launch_cmd = None    # test only: replaces the DMM launch (simulates "someone else starts the game")
        self.live_hook = None          # while a session runs: the hook (workshop changes go to the game at once)
        self.live_provider = None      # while a session runs with the local model: shared with the workshop
        self._gdir = None              # while a session runs: the game's folder
        self._guarded = {}             # pictures sent that were made from one version of a game file: sprite -> file
        self._sent_pictures = set()    # the pictures the running session's hook has (names)
        LOGS.mkdir(parents=True, exist_ok=True)
        self._logf = open(LOGS / "launcher.log", "a", encoding="utf-8")

    # ---------- plumbing ----------
    def emit(self, kind, payload=None):
        if kind in ("log", "error", "status"):
            self._logf.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} [{kind}] {payload}\n")
            self._logf.flush()
        self._emit(kind, payload)

    def busy(self):
        return self.thread is not None and self.thread.is_alive()

    def _run(self, target):
        if self.busy():
            return False
        self.cancel.clear()
        self.thread = threading.Thread(target=target, name=target.__name__, daemon=True)
        self.thread.start()
        return True

    def play(self):
        return self._run(self._play)

    def prepare(self):
        return self._run(self._prepare)

    def stop(self):
        self.cancel.set()

    def send_translation(self, source, translation):
        """A change made in the workshop while the game runs: the game uses it the next time it
        shows that text. False when no game session is running."""
        hook = self.live_hook
        if hook is None or not translation:
            return False
        try:
            hook.post({"type": "tr", "source": source, "translation": translation})
            return True
        except Exception:
            return False

    def _progress(self, what, done, total):
        self.emit("progress", (what, done, total))

    # ---------- play ----------
    def _play(self):
        s = self.settings
        lang = s.get("target_lang", "en")
        engine = live = hook = prov = web = resizer = None
        pid, closed = None, False
        agent = {}
        owned = OwnedText()   # Japanese the game showed as text (hook, news pages): never read by OCR
        self._web_port = None
        try:
            mode = s["launch_mode"]
            gdir = Path(s["direct_exe"]).parent if mode == "direct" or self.test_launch_cmd else game_dir(s)
            if not gdir or not (gdir / game.EXE).exists():
                raise RuntimeError("Shinobi NEXUS isn't installed (or choose its folder under Game)")
            self._gdir, self._guarded = gdir, {}
            self.emit("status", "Checking the game version...")
            info = game.build_info(gdir)
            verdict = game.check_build(info)
            self.emit("build", {"info": info, "verdict": verdict})
            hook_allowed = verdict != "new-engine" or s["allow_new_engine"]
            if not hook_allowed:
                self.emit("error", f"The game moved to a new engine version ({info['unity']}, metadata "
                                   f"v{info['metadata']}). Translation is off for safety until it's checked.")

            pairs = []
            if hook_allowed:
                engine = Engine(s, self.emit, self._progress, self.cancel)
                prov = engine.start()

                def reply(source, translation):
                    owned.discard(source)      # English on screen now: Japanese like it is a picture
                    if hook is not None:
                        hook.post({"type": "tr", "source": source, "translation": translation})

                # a text the engine can't translate is no longer the hook's: text in pictures may read it
                live = LiveTranslator(prov, reply, self.emit, skip_memory=self.test_force_live, lang=lang,
                                      gave_up=owned.discard)
                live.start()
                if prov is not None and engine.kind == "local":
                    self.live_provider = prov
                    threading.Thread(target=self._glossary_refresh, args=(live, lang), name="glossary-refresh",
                                     daemon=True).start()

                def on_message(p):
                    kind = p.get("kind")
                    if kind == "miss":
                        owned.add(p["text"])
                        if live is not None:
                            live.miss(p["text"], p.get("via", ""), p.get("comp", ""))
                    elif kind == "stats":
                        agent.update(p)
                    elif kind == "ready":
                        self.emit("log", f"Hook ready: {len(p.get('kinds', []))} text systems, dictionary {p.get('dict')}")
                        if verdict != "validated":
                            game.mark_validated(info, "hooks installed by launcher")
                            self.emit("log", "This game build is now marked as validated.")
                    elif kind == "disabled":
                        self.emit("error", f"Translation disabled inside the game: {p.get('reason')}")
                    elif kind == "error":
                        self.emit("log", f"hook error ({p.get('where')}): {p.get('message', '')[:300]}")
                    elif kind in ("hooked", "hook-missing"):
                        self.emit("log", f"{kind}: {p.get('label')}")
                    elif kind == "resolution":
                        self.emit("log", f"Game drawn at {p.get('width')}x{p.get('height')}"
                                         + (" (full screen)" if p.get("fullscreen") else ""))
                    elif kind == "window" and p.get("call"):     # the engine's own calls on its window
                        kept = p.get("kept")
                        self.emit("log", f"Game window: {'the engine' if p.get('engine') else 'other code'} "
                                         + (f"ShowWindow {p.get('cmd')}" if p["call"] == "ShowWindow" else
                                            f"SetWindowPos {p.get('x')},{p.get('y')} {p.get('w')}x{p.get('h')} "
                                            f"flags 0x{int(p.get('flags') or 0):x}")
                                         + (" (maximized)" if p.get("maximized") else "")
                                         + (f", kept its {kept}" if isinstance(kept, str) else
                                            ", kept maximized" if kept else ""))
                    elif kind == "window":
                        self.emit("log", "Game window: maximizes like any window")
                    elif kind == "fps":
                        if p.get("target") == "monitor":
                            hz = p.get("monitorHz") or 0
                            self.emit("log", "Frame rate: the monitor's refresh rate"
                                             + (f", {hz} fps on this {hz} Hz monitor" if hz else "")
                                             + f" (VSync); the game still counts its own {p.get('game')} fps steps")
                        elif p.get("target") == "unlimited":
                            self.emit("log", f"Frame rate: unlimited (no cap, no VSync; the picture can tear);"
                                             f" the game still counts its own {p.get('game')} fps steps")
                        elif p.get("target"):
                            hz, vs = p.get("monitorHz") or 0, p.get("vSync") or 0
                            self.emit("log", f"Frame rate: {p['target']} fps"
                                             + (f" (VSync on the {hz} Hz monitor)" if vs else
                                                f" (frame cap; the monitor runs at {hz} Hz)" if hz else "")
                                             + f"; the game still counts its own {p.get('game')} fps steps")
                        else:
                            self.emit("log", f"Frame rate: back to the game's own {p.get('game')} fps")
                    elif kind == "detached":
                        self.emit("log", f"hook detached: {p.get('reason')}")
                    elif kind == "pictures":
                        self.emit("log", f"Pictures: {p.get('count')} English versions ready in the game"
                                         + (f" ({p['unreadable']} unreadable files left out)" if p.get("unreadable") else ""))
                    elif kind == "pictures-shown":
                        self.emit("log", f"Pictures: {p.get('count')} already on screen switched to English")
                    elif kind == "picture-failed":
                        self.emit("log", f"Picture {p.get('name')} left as it is: {p.get('message')}")
                    elif kind == "picture-size":
                        size = lambda v: "×".join(str(round(float(x))) for x in (v or [])[:2]) or "?"
                        made = (f" (made for {size(p.get('match'))})" if p.get("match") else "")
                        self.emit("log", f"Picture {p.get('name')}.png is {size(p.get('ours'))}{made}, but the game "
                                         f"shows its {p.get('name')} at {size(p.get('game'))}: that one stays the "
                                         "game's own (a picture has to be the same size)")
                    elif kind == "pictures-off":
                        self.emit("log", f"English pictures switched off for this session ({p.get('reason')}); "
                                         "the translation carries on")

                hook = HookSession(on_message)
                pairs = [p for p in dictionary_pairs(lang) if p[0] not in self.test_force_live]
                files = packs.packs(lang)
                self.emit("log", f"Dictionary ({lang}): {len(pairs)} entries"
                          + (f", including {len(files)} translation file(s)" if files else ""))
                if s.get("translate_web", True):
                    self._web_port = free_port()

            pid = self._launch(mode, gdir, hook, pairs)
            if pid is None:
                return
            self.live_hook = hook
            if hook and self._web_port:
                web = WebTranslator(self._web_port, lang, prov, live, self.emit, owned)
                web.start()
            if hook:   # the window starts reading text in pictures (OCR) if that's on
                self.emit("session", {"pid": pid, "lang": lang, "provider": prov, "owned": owned, "live": live})
            if hook and s.get("resizable_window"):
                resizer = Resizer(pid, hook.post, self.emit)
                resizer.start()

            if not hook:
                state = "translation off"
            elif live is not None and live.provider is None:
                state = "dictionary only"
            else:
                state = "translating"
            self.emit("status", f"Playing — {state}")
            started = time.monotonic()
            next_guard = started + 5
            while True:
                if game.is_alive(pid):
                    if self.cancel.is_set():
                        self.emit("log", "Stopped by user; the game keeps running untranslated")
                        break
                    stats = dict(agent)
                    if live:
                        stats.update(live.stats)
                    self.emit("stats", stats)
                    if hook and self._guarded and time.monotonic() >= next_guard:
                        next_guard = time.monotonic() + 5
                        self._check_guards(hook)
                    time.sleep(1)
                    continue
                # FastLauncher's observation: some launches end the first process quickly and
                # start the real one. Follow it once instead of treating it as "game closed".
                if time.monotonic() - started < 15:
                    found = game.wait_for_process(15, self.cancel, exclude={pid})
                    if found:
                        pid = found[0]
                        self.emit("log", f"The game restarted itself (pid {pid}); following it")
                        if hook:
                            hook.detach()
                            self._attach(hook, pid, pairs)
                            self.emit("session", {"pid": pid, "lang": lang, "provider": prov, "owned": owned,
                                                  "live": live})
                        if resizer:
                            resizer.pid = pid
                        started = 0
                        continue
                closed = True
                self.emit("log", "Game closed")
                break
        except Exception as e:
            self.emit("error", f"{e}")
            self._logf.write(traceback.format_exc() + "\n")
        finally:
            self.live_hook = self.live_provider = None
            if resizer:
                resizer.stop()
            if agent:
                self.emit("log", f"Game text: {agent.get('hit', 0)} shown from the dictionary, {agent.get('applied', 0)} "
                                 f"translated live, {agent.get('fitted', 0)} fitted to their box, "
                                 f"{agent.get('refitShown', 0) + agent.get('refitLate', 0)} fitted again when shown"
                                 + (f" ({agent['refitLate']} a frame late)" if agent.get("refitLate") else "")
                                 + f", {agent.get('story', 0)} story lines typed out in English by the game, "
                                 f"{agent.get('revealed', 0)} typed-out steps lengthened"
                                 + (f", {agent.get('picturesMade', 0)} pictures shown in English"
                                    if agent.get("pictures") else ""))
            if live:
                st = live.stats
                self.emit("log", f"Live translation: {st.get('translated', 0)} new, {st.get('from_memory', 0)} from "
                                 f"memory, {st.get('failed', 0)} failed, {st.get('queued', 0)} still queued"
                                 + (f", {st['errors']} errors" if st.get("errors") else ""))
            if web:
                web.stop()
                self.emit("log", f"Web pages: {web.stats['pages']} opened, {web.stats['translated']} paragraphs "
                                 f"translated, {web.stats['from_dictionary']} from the dictionary")
            if hook:
                hook.detach()
            if live:
                live.stop()
            if engine:
                engine.stop()
            try:
                n = export_dictionary(lang)
                self.emit("log", f"Dictionary saved ({n} entries)")
            except Exception as e:
                self.emit("log", f"export failed: {e}")
            self.emit("status", "Idle")
            self.emit("finished", {"game_closed": closed})

    def _glossary_refresh(self, live, lang):
        """Queue the machine translations that disagree with the glossary as it is now (a glossary
        update, the player's own edits): redone in the background, local model only (refresh.py)."""
        from . import refresh
        try:
            tm, gl = TM(TM_PATH, lang), Glossary(GLOSSARY)
            try:
                items = refresh.disagreeing(tm, gl, skip=set(packs.merged(lang)))
            finally:
                tm.close()
            if items:
                self.emit("log", f"Glossary: {len(items)} earlier translations don't use its terms yet; "
                                 "redoing them in the background")
                live.refresh(items)
        except Exception as e:   # never in the way of playing
            self.emit("log", f"glossary refresh skipped: {type(e).__name__}: {e}")

    def _web_env(self):
        return {webview.ENV: webview.browser_args(self._web_port)} if self._web_port else None

    def _send_setup(self, hook, pairs):
        config = {"type": "config", "fit": bool(self.settings.get("fit_text", True))}
        if self._web_port:   # games we attach to: set before their web browser starts
            config["webviewArgs"] = webview.browser_args(self._web_port)
        hook.post(config)
        self.apply_fps(hook)
        self._sent_pictures, self._guarded = set(), {}      # a new hook: it has none yet
        self.apply_pictures(hook)
        hook.send_dictionary(pairs)

    def apply_fps(self, hook=None):
        """The frame rate limit (at the start of a session, and at once while the game runs): 0 the game's own,
        a number a cap, "monitor" the monitor's refresh rate (VSync), "unlimited" no cap and no VSync. 0: a hook
        that never had a limit on does nothing; one that had it gives the game its own frame rate back."""
        hook = hook or self.live_hook
        if hook:
            hook.post({"type": "fps", "target": self.settings.get("fps_limit", 0)})

    def apply_pictures(self, hook=None, only=None):
        """Give the hook the English pictures if they're switched on (at the start of a session, and while
        it runs when they're switched on, downloaded or added: `only` those files); switched off, it gets rid
        of them: the game's own pictures come back as it builds its screens again."""
        hook = hook or self.live_hook
        if not hook:
            return
        if not self.settings.get("pictures", False):
            if self._sent_pictures:
                hook.post({"type": "pictures-drop", "names": sorted(self._sent_pictures)})
                self.emit("log", "Pictures: switched off; the game's own pictures come back as its screens change")
            self._sent_pictures, self._guarded = set(), {}
            return
        files = list(only) if only is not None else picture_files(self.settings.get("target_lang", "en"))
        if not files:
            return
        res = hook.send_pictures(files, self._gdir)
        self._sent_pictures |= set(res.get("names", ()))
        self._guarded = {**self._guarded, **res["guarded"]} if only is not None else res["guarded"]
        if res["stale"]:
            self.emit("log", f"Pictures: {len(res['stale'])} left in Japanese: the game has a newer version "
                             f"of them (an event's picture with new art): {', '.join(res['stale'])}")

    def _check_guards(self, hook):
        """A picture made from one version of a game file goes back to the game's own once the game downloads a
        new version (the next event's card under the same name), usually at its title screen."""
        gone = [n for n, f in self._guarded.items() if not guard_ok(self._gdir, f)]
        if not gone:
            return
        for n in gone:
            del self._guarded[n]
        hook.post({"type": "pictures-drop", "names": gone})
        self.emit("log", f"Pictures: the game downloaded a new version of {', '.join(gone)}; "
                         "its own picture shows from now on")

    def _launch(self, mode, gdir, hook, pairs):
        """Start (or find) the game and put the hook in. Returns its pid, or None if cancelled."""
        running = game.processes()
        if running:
            pid = running[0][0]
            self.emit("log", f"The game is already running (pid {pid}); attaching")
            if hook:
                self._attach(hook, pid, pairs)
            return pid

        if mode == "direct":
            exe = Path(self.settings["direct_exe"])
            argv = [str(exe), "-logFile", str(LOGS / "game-direct.log")]
            self.emit("status", "Starting the test copy of the game (no login)...")
            return self._spawn(hook, argv, str(exe.parent), pairs)

        if mode == "custom":
            argv = [str(gdir / game.EXE)] + split_args(self.settings.get("custom_args", ""))
            self.emit("status", "Starting the game directly with your parameters...")
            return self._spawn(hook, argv, str(gdir), pairs)

        if mode == "dmm" and not self.test_launch_cmd:
            self.emit("status", "Starting the game with your DMM login...")
            try:
                plan = dmm.plan_launch_isolated(gdir)
            except dmm.LaunchUnavailable as e:
                self.emit("log", f"Silent launch not possible ({e}); using DMM Game Player instead")
            else:
                try:
                    pid = self._spawn(hook, plan.argv, plan.cwd, pairs)
                    self.emit("log", f"Game started silently (pid {pid})")
                    return pid
                except Exception as e:   # never retry with the same one-time arguments
                    self.emit("log", f"Silent start failed ({type(e).__name__}); using DMM Game Player instead")
                finally:
                    plan.argv.clear()

        self.emit("status", "Launching through DMM Game Player...")
        if self.test_launch_cmd:
            subprocess.Popen(self.test_launch_cmd, cwd=str(Path(self.test_launch_cmd[0]).parent))
        else:
            game.launch_dmm()
        found = game.wait_for_process(300, self.cancel)
        if not found:
            if self.cancel.is_set():
                self.emit("log", "Launch cancelled")
                return None
            raise RuntimeError("the game didn't start within 5 minutes (is DMM Game Player logged in?)")
        pid = found[0]
        if hook:
            self._attach(hook, pid, pairs)
        return pid

    def _spawn(self, hook, argv, cwd, pairs):
        env = self._web_env()
        if hook:
            pid = hook.spawn(argv, cwd, env)
            self._send_setup(hook, pairs)
            hook.resume()
            return pid
        return subprocess.Popen(argv, cwd=cwd, env={**os.environ, **env} if env else None).pid

    def _attach(self, hook, pid, pairs):
        for attempt in range(1, 6):
            try:
                hook.attach(pid)
                self._send_setup(hook, pairs)
                self.emit("log", f"Hook attached to pid {pid}")
                return
            except Exception as e:
                if attempt == 5:
                    hint = (" The game may be running as administrator: start this app as administrator too."
                            if "denied" in str(e).lower() or "permission" in str(e).lower() else "")
                    raise RuntimeError(f"could not attach to the game: {e}.{hint}") from e
                time.sleep(0.2)

    # ---------- prepare (command line only: translates the extracted game text ahead of time) ----------
    def _prepare(self):
        engine = None
        lang = self.settings.get("target_lang", "en")
        try:
            if self.settings.get("engine") != "local":
                raise RuntimeError("preparing the whole game text is only offered with a local model (no cost)")
            engine = Engine(self.settings, self.emit, self._progress, self.cancel)
            prov = engine.start()
            tm, gl = TM(TM_PATH, lang), Glossary(GLOSSARY)
            rows = tm.pending()
            label = f"{prov.name}:{prov.model}"
            done = ok = 0
            for r in rows:
                if self.cancel.is_set():
                    break
                occ = tm.occurrences(r["id"])
                origin, ref = (occ[0]["origin"], occ[0]["ref"]) if occ else ("runtime", "")
                text, checks = pipeline.translate(prov, gl, r["source"], origin, ref)
                if text:
                    tm.set_translation(r["id"], text, "provisional", label, prov.name, prov.model, checks, gl.version)
                    ok += 1
                else:
                    tm.set_checks(r["id"], checks)
                done += 1
                self.emit("progress", ("preparing", done, len(rows)))
                if done % 20 == 0:
                    tm.commit()
            tm.close()
            self.emit("log", f"Prepared {ok} of {done} strings ({done - ok} need review)")
        except Exception as e:
            self.emit("error", str(e))
            self._logf.write(traceback.format_exc() + "\n")
        finally:
            if engine:
                engine.stop()
            try:
                export_dictionary(lang)
            except Exception:
                pass
            self.emit("status", "Idle")
            self.emit("finished", {"game_closed": False})
