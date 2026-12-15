""".venv\\Scripts\\python.exe -I service\\run_tests.py"""
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from tlsvc import xunity  # noqa: E402
from tlsvc.db import TM  # noqa: E402
from tlsvc.glossary import Glossary  # noqa: E402
from tlsvc.protect import protect, restore  # noqa: E402
from tlsvc.providers import unwrap_quotes  # noqa: E402

TRICKY = [
    "閉じる",
    "ID または トークン を正しく設定できないため、\nDMM GAME PLAYER からゲームを再起動してください。",
    "a=b\\c",
    "see https://example.com//x",
    "100%3D off",
    "<size=60><style=\"OR_01\">ご注意</style></size>\n本文",
    "残り{0}回 / {1:N0}pt {{literal}}",
    "\u3000全角スペース\r\nCRLF",
]


class XUnityFormat(unittest.TestCase):
    def test_round_trip(self):
        for s in TRICKY:
            self.assertEqual(xunity.decode(xunity.line(s, s + " EN")), [s, s + " EN"], s)

    def test_comment_and_invalid(self):
        self.assertIsNone(xunity.decode("// comment"))
        self.assertIsNone(xunity.decode("a=b=c"))
        self.assertEqual(xunity.decode("key=value // trailing"), ["key", "value "])

    def test_matches_probe_parser(self):
        probe_py = HERE.parent / "tools" / "native_hook_probe" / "probe.py"
        if not probe_py.exists():
            self.skipTest("research tools not in this checkout")
        spec = importlib.util.spec_from_file_location("probe", probe_py)
        probe = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(probe)
        for s in TRICKY:
            ln = xunity.line(s, "x")
            self.assertEqual(probe.decode_xunity_line(ln), xunity.decode(ln), s)


class Protect(unittest.TestCase):
    SRC = "<size=60><style=\"OR_01\">ご注意</style></size>\n残り{0}回</voffset>"

    def test_mask_and_restore(self):
        masked, toks = protect(self.SRC)
        # adjacent tags merge into one marker; format items stay separate
        self.assertEqual(toks, ["<size=60><style=\"OR_01\">", "</style></size>", "{0}", "</voffset>"])
        self.assertEqual(masked, "⟦0⟧ご注意⟦1⟧\n残り⟦2⟧回⟦3⟧")
        out, errors, warnings = restore(self.SRC, "⟦0⟧Caution⟦1⟧\n⟦2⟧ left⟦3⟧", toks)
        self.assertEqual(errors, [])
        self.assertEqual(out, "<size=60><style=\"OR_01\">Caution</style></size>\n{0} left</voffset>")

    def test_detects_damage(self):
        _, toks = protect(self.SRC)
        _, errors, _ = restore(self.SRC, "⟦0⟧Caution\n⟦2⟧ left⟦3⟧", toks)  # dropped ⟦1⟧
        self.assertTrue(errors)
        _, errors, _ = restore(self.SRC, "⟦1⟧Caution⟦0⟧\n⟦2⟧ left⟦3⟧", toks)  # tags reordered
        self.assertTrue(any("order" in e for e in errors))
        _, errors, warnings = restore(self.SRC, "⟦0⟧Caution⟦1⟧ ⟦2⟧ left⟦3⟧", toks)  # newline lost
        self.assertEqual(errors, [])
        self.assertTrue(warnings)

    def test_merged_heading_pair(self):
        # Real Gemma output from the launcher test: heading placed outside its (merged) style tags.
        _, toks = protect(self.SRC)
        _, errors, _ = restore(self.SRC, "⟦0⟧ ⟦1⟧Important Notice\n⟦2⟧ left⟦3⟧", toks)
        self.assertTrue(any("wrap no text" in e for e in errors))

    def test_highlight_must_keep_wrapping_text(self):
        # Real Gemma output from the first quality check: the red highlight ended up wrapping a space.
        src = '<style="RD_01">数字／アルファベット大文字／小文字のいずれかが不足しています</style>'
        _, toks = protect(src)
        _, errors, _ = restore(src, "A number, uppercase letter, or lowercase letter is missing ⟦0⟧ ⟦1⟧", toks)
        self.assertTrue(any("wrap no text" in e for e in errors))
        _, errors, _ = restore(src, "⟦0⟧A number, uppercase or lowercase letter is missing⟦1⟧", toks)
        self.assertEqual(errors, [])
        _, errors, _ = restore(self.SRC, "⟦0⟧Caution⟦1⟧\n⟦2⟧ left⟦3⟧", protect(self.SRC)[1])  # stray </voffset>: fine
        self.assertEqual(errors, [])

    def test_placeholders_may_move(self):
        src = "{0}は{1}を手に入れた"
        _, toks = protect(src)
        _, errors, _ = restore(src, "⟦1⟧ obtained by ⟦0⟧", toks)
        self.assertEqual(errors, [])

    def test_quotes(self):
        self.assertEqual(unwrap_quotes("閉じる", '"Close"'), "Close")
        self.assertEqual(unwrap_quotes("「行くよ！」", "“Let's go!”"), "“Let's go!”")


class Memory(unittest.TestCase):
    def test_status_ladder_and_history(self):
        with tempfile.TemporaryDirectory() as d:
            tm = TM(Path(d) / "t.sqlite")
            e = tm.add_source("閉じる", "sheet", "Common/1")
            self.assertTrue(tm.set_translation(e, "Close", "final", "claude:x"))
            self.assertFalse(tm.set_translation(e, "Shut", "provisional", "llamacpp:y"))   # no downgrade
            self.assertTrue(tm.set_translation(e, "Close!", "locked", "manual"))
            self.assertFalse(tm.set_translation(e, "Close", "final", "claude:x"))         # locked
            self.assertTrue(tm.set_translation(e, "Close", "locked", "manual"))           # manual may edit
            self.assertEqual([h["new_translation"] for h in tm.history(e)], ["Close", "Close!", "Close"])
            tm.add_source("閉じる", "prefab", "bundleA")                                  # same key, new place
            self.assertEqual(len(tm.occurrences(e)), 2)
            with self.assertRaises(ValueError):                                            # empty is never stored
                tm.set_translation(e, "  ", "final", "claude:x")
            tm.con.close()


class Templates(unittest.TestCase):
    def test_numbers_and_tags(self):
        from tlsvc.templating import fill, templatize
        self.assertEqual(templatize("残り3回"), ("残り{0}回", ["3"]))
        self.assertEqual(templatize("12/25 18:00まで"), ("{0}/{1} {2}:{3}まで", ["12", "25", "18", "00"]))
        self.assertIsNone(templatize("閉じる"))
        self.assertIsNone(templatize("残り{0}回"))                    # already a format string
        # digits inside tags are attributes (real bug from the first end-to-end test)
        tpl = templatize('<size=60><style="OR_01">ご注意</style></size>3回')
        self.assertEqual(tpl, ('<size=60><style="OR_01">ご注意</style></size>{0}回', ["3"]))
        self.assertIsNone(templatize('<size=60><style="OR_01">ご注意</style></size>'))
        self.assertEqual(fill("{0} left", ["１２"]), "12 left")       # full-width digits -> ASCII


class GlossaryTests(unittest.TestCase):
    def test_longest_first_and_check(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "g.tsv"
            p.write_text("ja\ten\n忍法\tNinja Art\n秘伝忍法\tSecret Ninja Art\n", encoding="utf-8")
            g = Glossary(p)
            m = g.matches("秘伝忍法を使う")
            self.assertEqual([t.en for t in m], ["Secret Ninja Art"])
            self.assertEqual(Glossary.check("Use the secret ninja art", m), [])
            self.assertTrue(Glossary.check("Use the hidden technique", m))


LEGACY_V1 = """
CREATE TABLE entries (id INTEGER PRIMARY KEY, source TEXT NOT NULL UNIQUE, translation TEXT,
  status TEXT NOT NULL DEFAULT 'new', provider TEXT, model TEXT, glossary_version TEXT, checks TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE occurrences (entry_id INTEGER NOT NULL, origin TEXT NOT NULL, ref TEXT NOT NULL, context TEXT,
  client_version TEXT, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, UNIQUE(entry_id, origin, ref));
CREATE TABLE history (id INTEGER PRIMARY KEY, entry_id INTEGER NOT NULL, old_translation TEXT, new_translation TEXT,
  old_status TEXT, new_status TEXT, actor TEXT NOT NULL, note TEXT, at TEXT NOT NULL);
CREATE INDEX ix_entries_status ON entries(status);
INSERT INTO entries VALUES (1, '閉じる', 'Close', 'locked', NULL, NULL, NULL, NULL, 't', 't');
INSERT INTO entries VALUES (2, '開く', 'Open', 'provisional', 'llamacpp', 'gemma', 'g1', '{"seconds": 1}', 't', 't');
INSERT INTO entries VALUES (3, '戻る', NULL, 'new', NULL, NULL, NULL, '{"errors": ["x"]}', 't', 't');
INSERT INTO entries VALUES (4, '進む', NULL, 'new', NULL, NULL, NULL, NULL, 't', 't');
INSERT INTO history VALUES (1, 1, NULL, 'Close', 'new', 'locked', 'manual', NULL, 't');
"""


class MemoryV2(unittest.TestCase):
    def test_migration_keeps_everything_and_backs_up(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "tm.sqlite"
            con = sqlite3.connect(p)
            con.executescript(LEGACY_V1)
            con.commit()
            con.close()
            tm = TM(p)
            self.assertTrue((Path(d) / "tm.v1-backup.sqlite").exists())
            self.assertEqual(tm.lookup("閉じる")["translation"], "Close")
            self.assertEqual(tm.lookup("閉じる")["status"], "locked")
            self.assertEqual(tm.lookup("開く")["model"], "gemma")
            self.assertEqual(tm.lookup("戻る")["status"], "new")            # failed checks kept, still untranslated
            self.assertEqual(tm.stats(), {"locked": 1, "provisional": 1, "new": 2})
            self.assertEqual([r["source"] for r in tm.pending()], ["戻る", "進む"])
            self.assertEqual(tm.history(1)[0]["lang"], "en")
            self.assertFalse(tm.set_translation(1, "Shut", "final", "claude:x"))   # lock survives migration
            tm.close()
            tm = TM(p)                                                         # second open: no-op
            self.assertEqual(tm.stats()["locked"], 1)
            tm.close()

    def test_languages_are_independent(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "tm.sqlite"
            en, fr = TM(p, "en"), TM(p, "fr")
            e = en.add_source("閉じる", "sheet", "Common/1")
            en.set_translation(e, "Close", "locked", "manual")
            en.commit()
            self.assertEqual(fr.lookup("閉じる")["status"], "new")
            self.assertTrue(fr.set_translation(e, "Fermer", "provisional", "llamacpp:g"))
            fr.commit()
            self.assertEqual(en.lookup("閉じる")["translation"], "Close")
            self.assertEqual([r["source"] for r in fr.translated()], ["閉じる"])
            fr.set_checks(e, {"errors": ["later failure"]})                   # never clears a translation
            self.assertEqual(fr.lookup("閉じる")["translation"], "Fermer")
            en.close()
            fr.close()


class Languages(unittest.TestCase):
    def test_only_renderable_and_plamo_codes(self):
        from tlsvc import prompts
        from tlsvc.languages import LANGUAGES, get
        codes = [l.code for l in LANGUAGES]
        for missing in ("ko", "zh-hans", "vi", "th", "ar"):
            self.assertNotIn(missing, codes)
        self.assertEqual(get("pt-BR").plamo, "")
        self.assertEqual(get("xx").code, "en")
        self.assertIn("Japanese-to-French", prompts.system(get("fr")))
        msg = prompts.user_message("⟦0⟧閉じる⟦1⟧", "sheet", "Common/1", [], get("de"), source="<b>閉じる</b>")
        self.assertIn("about 6 German characters", msg)                       # visible text only: tags take no space
        self.assertIn("about 16 English", prompts.length_hint("アイテムを使用する", get("en")) or "")
        self.assertIsNone(prompts.length_hint("<size=60></size>", get("en")))
        self.assertIsNone(prompts.length_hint("一行目\n二行目", get("en")))


class FakeProvider:
    def __init__(self, code, answer):
        from tlsvc.languages import get
        self.target, self.answer, self.calls = get(code), answer, []
        self.name, self.model = "fake", "m"

    def translate_masked(self, masked, origin, ref, terms, max_tokens=512, temperature=None, reminder=None, source=None):
        self.calls.append({"masked": masked, "source": source, "max_tokens": max_tokens})
        return self.answer


class PipelineLanguages(unittest.TestCase):
    def test_glossary_check_only_for_english(self):
        from tlsvc import pipeline
        with tempfile.TemporaryDirectory() as d:
            g = Path(d) / "g.tsv"
            g.write_text("ja\ten\n忍法\tNinja Art\n", encoding="utf-8")
            gl = Glossary(g)
            fr = FakeProvider("fr", "Utiliser l'art ninja")
            text, checks = pipeline.translate(fr, gl, "忍法を使う", "sheet", "x")
            self.assertEqual((text, checks["warnings"]), ("Utiliser l'art ninja", []))
            self.assertEqual(fr.calls[0]["source"], "忍法を使う")
            en = FakeProvider("en", "Use the hidden technique")
            _, checks = pipeline.translate(en, gl, "忍法を使う", "sheet", "x")
            self.assertTrue(checks["warnings"])


class CloudProviders(unittest.TestCase):
    def test_claude_decoding(self):
        from tlsvc.cloud.providers import _claude_fallbacks, claude_decoding
        self.assertEqual(claude_decoding("claude-opus-5-5"), {"output_config": {"effort": "low"}})
        self.assertEqual(claude_decoding("claude-sonnet-5-5")["thinking"], {"type": "between_tools"})
        self.assertEqual(claude_decoding("claude-haiku-5-5")["thinking"], {"type": "disabled"})
        caps = {"thinking": {"types": {"disabled": {"supported": True}}}, "effort": {"low": {"supported": True}}}
        self.assertEqual(claude_decoding("claude-future", caps), {"thinking": {"type": "disabled"}, "output_config": {"effort": "low"}})
        self.assertTrue(_claude_fallbacks("claude-opus-5-5"))
        self.assertFalse(_claude_fallbacks("claude-haiku-5-5"))

    def test_completion_parsing(self):
        from tlsvc.cloud.providers import _completion_text
        from tlsvc.providers import EmptyOutput
        ok = {"choices": [{"finish_reason": "stop", "message": {"content": "Close"}}]}
        self.assertEqual(_completion_text(ok), "Close")
        for bad in ({"choices": [{"finish_reason": "length", "message": {"content": "Clo"}}]},
                    {"choices": [{"finish_reason": "stop", "message": {"content": "", "refusal": "no"}}]}):
            with self.assertRaises(EmptyOutput):
                _completion_text(bad)

    def test_budget_limit(self):
        from tlsvc.cloud.providers import Budget
        from tlsvc.providers import ProviderError
        b = Budget(per_minute=100, limit=2)
        b.admit()
        b.admit()
        with self.assertRaises(ProviderError):
            b.admit()

    def test_chatgpt_stream_and_callback(self):
        import json
        from tlsvc.cloud.chatgpt import _SSE, _callback
        from tlsvc.providers import EmptyOutput
        done = {"type": "response.completed", "response": {"status": "completed", "output": [
            {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "Close"}]}]}}
        s = _SSE()
        raw = b"event: x\ndata: " + json.dumps({"type": "response.output_text.delta"}).encode() + b"\n\n"
        raw += b"data: " + json.dumps(done).encode() + b"\n\n"
        s.feed(raw[:17])
        s.feed(raw[17:])
        self.assertEqual(s.finish(), "Close")
        with self.assertRaises(EmptyOutput):
            _SSE().finish()                                                    # partial stream is never used
        self.assertEqual(_callback("/auth/callback?code=c&state=abc", "abc")["code"], "c")
        for bad in ("/auth/callback?code=c&state=abd", "/other?state=abc", "/auth/callback?state=abc&state=abc"):
            with self.assertRaises(ValueError):
                _callback(bad, "abc")

    def test_ollama_urls(self):
        from tlsvc.cloud.ollama import is_remote, normalize_url
        self.assertEqual(normalize_url(""), "http://127.0.0.1:11434")
        self.assertEqual(normalize_url("192.168.1.5:11434/"), "http://192.168.1.5:11434")
        self.assertFalse(is_remote("http://localhost:11434"))
        self.assertTrue(is_remote("http://192.168.1.5:11434"))
        with self.assertRaises(ValueError):
            normalize_url("http://user:pw@host")

    def test_disclosure(self):
        from tlsvc.engine import disclosure
        self.assertIsNone(disclosure({"engine": "local"}))
        self.assertIsNone(disclosure({"engine": "cloud", "cloud_provider": "ollama", "ollama_url": "127.0.0.1:11434"}))
        self.assertIn("Billed", disclosure({"engine": "cloud", "cloud_provider": "claude"}))
        self.assertIn("server at", disclosure({"engine": "cloud", "cloud_provider": "ollama", "ollama_url": "10.0.0.2"}))


class DmmLaunch(unittest.TestCase):
    def test_token_file_round_trip(self):
        import json
        import os
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from tlsvc.dmm import LaunchUnavailable, decrypt_token_file
        key, nonce = os.urandom(32), os.urandom(12)
        blob = b"v10" + nonce + AESGCM(key).encrypt(nonce, json.dumps({"accessToken": "t"}).encode(), None)
        self.assertEqual(decrypt_token_file(blob, key), {"accessToken": "t"})
        with self.assertRaises(LaunchUnavailable):
            decrypt_token_file(blob, os.urandom(32))
        with self.assertRaises(LaunchUnavailable):
            decrypt_token_file(b"v11" + blob[3:], key)

    def test_response_checks(self):
        from tlsvc.dmm import LaunchUnavailable, check_response
        with tempfile.TemporaryDirectory() as d:
            gdir = Path(d)
            (gdir / "ShinoviNexus.exe").write_bytes(b"")
            good = {"result_code": 100, "data": {"exec_file_name": "ShinoviNexus.exe", "execute_args": "/a=1 /b=2",
                                                 "latest_version": "1.0.2", "is_administrator": False}}
            plan = check_response(good, gdir, "1.0.2", admin=False)
            self.assertEqual(plan.argv[1:], ["/a=1", "/b=2"])
            self.assertNotIn("/a=1", repr(plan))                               # session args never in reprs/logs
            cases = [({"result_code": 203}, "refused"),
                     ({**good, "data": {**good["data"], "latest_version": "1.0.3"}}, "update"),
                     ({**good, "data": {**good["data"], "is_administrator": True}}, "administrator"),
                     ({**good, "data": {**good["data"], "drm_auth_token": "x"}}, "DRM"),
                     ({**good, "data": {**good["data"], "exec_file_name": "..\\evil.exe"}}, "file name")]
            for value, why in cases:
                with self.assertRaises(LaunchUnavailable) as cm:
                    check_response(value, gdir, "1.0.2", admin=False)
                self.assertIn(why, str(cm.exception))


class CustomLaunch(unittest.TestCase):
    """Custom launch: the parameters typed in the app go to the game's own ShinoviNexus.exe."""

    def test_split_args(self):
        from tlsvc.launcher import DEFAULTS, split_args
        self.assertEqual(DEFAULTS["custom_args"], "")
        self.assertEqual(split_args(""), [])
        self.assertEqual(split_args("   "), [])
        self.assertEqual(split_args("-screen-width 1280 -screen-height 720"),
                         ["-screen-width", "1280", "-screen-height", "720"])
        self.assertEqual(split_args("-a=1   -b=2"), ["-a=1", "-b=2"])
        self.assertEqual(split_args('"two words" tail'), ["two words", "tail"])
        self.assertEqual(split_args("-file=\"C:\\My Games\\save.dat\""), ["-file=C:\\My Games\\save.dat"])
        self.assertEqual(split_args("'single quoted'"), ["single quoted"])
        self.assertEqual(split_args('-file="unclosed'), ["-file=unclosed"])   # an unclosed quote: the rest is one parameter


class HappyEyeballs(unittest.TestCase):
    def test_black_holed_first_address_does_not_stall(self):
        # Real bug (v1.0.1): a VPN-tunneled app's IPv6 SYNs went nowhere, and the model download sat at 0%
        # while Python waited the full timeout on each of 8 IPv6 addresses before trying IPv4.
        import socket
        import time
        from tlsvc import net
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(4)
        port = server.getsockname()[1]
        real = socket.getaddrinfo
        socket.getaddrinfo = lambda *a, **k: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.1", port)),   # TEST-NET-1: never answers
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]
        try:
            t = time.perf_counter()
            s = net.create_connection(("example.invalid", port), timeout=20)
            elapsed = time.perf_counter() - t
            self.assertEqual(s.getpeername()[0], "127.0.0.1")
            self.assertLess(elapsed, 3)
            self.assertEqual(s.gettimeout(), 20)                                 # caller's timeout kept for reads
            s.close()
            s = net.create_connection(("example.invalid", port), timeout=object())  # urllib3's sentinel
            s.close()
        finally:
            socket.getaddrinfo = real
            server.close()

    def test_all_addresses_failing_raises(self):
        import socket
        from tlsvc import net
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()                                                            # nothing listens there now
        with self.assertRaises(OSError):
            net.create_connection(("127.0.0.1", port), timeout=3)


class DmmHelperAnswer(unittest.TestCase):
    def test_parse(self):
        import json
        from tlsvc.dmm import LaunchUnavailable, parse_helper_output
        good = json.dumps({"ok": True, "argv": ["C:/g/ShinoviNexus.exe", "/a=1"], "cwd": "C:/g", "exe": "ShinoviNexus.exe"})
        plan = parse_helper_output(b"noise\n" + good.encode() + b"\n")
        self.assertEqual(plan.argv[1:], ["/a=1"])
        self.assertNotIn("/a=1", repr(plan))
        for bad, why in ((b"", "no answer"), (b'{"ok": false, "reason": "login expired"}', "login expired"),
                         (b'{"ok": true, "argv": []}', "unexpected"), (b"\xff\xfe", "no answer")):
            with self.assertRaises(LaunchUnavailable) as cm:
                parse_helper_output(bad)
            self.assertIn(why, str(cm.exception))


class UiProgress(unittest.TestCase):
    def test_multi_gigabyte_progress(self):
        # Real bug (v1.0.2): QProgressBar.setMaximum(5_154_941_280) raised OverflowError on every
        # download update (Qt takes 32-bit ints) and each error opened a dialog.
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QProgressBar
        from tlsvc.ui import set_progress
        app = QApplication.instance() or QApplication([])
        bar = QProgressBar()
        set_progress(bar, 3_000_000_000, 5_154_941_280)
        self.assertEqual((bar.maximum(), bar.value()), (1000, 581))
        set_progress(bar, 6_000_000_000, 5_154_941_280)
        self.assertEqual(bar.value(), 1000)
        set_progress(bar, 5, 0)
        self.assertEqual(bar.value(), 0)
        del app


class GpuDevices(unittest.TestCase):
    def test_parse_list_devices(self):
        from tlsvc.llama import Server, parse_devices
        text = ("load_backend: loaded Vulkan backend\nAvailable devices:\n"
                "  Vulkan0: NVIDIA GeForce RTX 3060 (12288 MiB, 11020 MiB free)\n"
                "  Vulkan1: Intel(R) UHD Graphics 770 (8044 MiB, 8000 MiB free)\n")
        self.assertEqual(parse_devices(text), [("Vulkan0", "NVIDIA GeForce RTX 3060", 12288, 11020),
                                               ("Vulkan1", "Intel(R) UHD Graphics 770", 8044, 8000)])
        self.assertEqual(parse_devices("Available devices:\n"), [])
        self.assertEqual(Server(None, 99).gpu_layers, "auto")      # old fixed default now fits to VRAM


class TranslationFiles(unittest.TestCase):
    def test_read_write_language_and_override(self):
        from tlsvc import packs, paths
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / "translations"
            old, old_ready = paths.TRANSLATIONS, packs.READY
            packs.TRANSLATIONS, packs.READY = folder, Path(d) / "ready"
            try:
                n = packs.write(folder / "a-base.txt", "en", [("閉じる", "Close"), ("開く", "Open"), ("a=b", "x\ny")],
                                title="Base")
                self.assertEqual(n, 3)
                (folder / "b-friend-en.txt").write_text("閉じる=Shut\nnot a translation line\n戻る=Back\n", encoding="utf-8")
                (folder / "story.fr.txt").write_text("閉じる=Fermer\n", encoding="utf-8")
                base = packs.read(folder / "a-base.txt")
                self.assertEqual((base.language, base.title, base.entries["a=b"]), ("en", "Base", "x\ny"))
                friend = packs.read(folder / "b-friend-en.txt")
                self.assertEqual((friend.language, friend.bad_lines), ("en", 1))      # bad line skipped, counted
                self.assertEqual(packs.read(folder / "story.fr.txt").language, "fr")  # language from the file name
                merged = packs.merged("en")
                self.assertEqual(merged, {"閉じる": "Shut", "開く": "Open", "a=b": "x\ny", "戻る": "Back"})
                self.assertEqual(packs.merged("fr"), {"閉じる": "Fermer"})
            finally:
                packs.TRANSLATIONS, packs.READY = old, old_ready

    def test_section_headings(self):
        """`// == … ==` headings: written in the given order, read back per line, never taken for
        the file's header (language, title) or for a line."""
        from tlsvc import packs
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.txt"
            n = packs.write(p, "pt-BR", [("開く", "Abrir"), ("閉じる", "Fechar"), ("おはよう。", "Bom dia."), ("決定", "OK"),
                                         ("未訳", "")],
                            title="T", sections=[("História · Episódio 1", ["おはよう。", "未訳"]),
                                                 ("Menus · Common", ["閉じる", "開く", "おはよう。"])],
                            rest="Outras linhas")
            text = p.read_text(encoding="utf-8")
            pack = packs.read(p)
            plain = Path(d) / "plain.txt"
            packs.write(plain, "en", [("開く", "Open"), ("閉じる", "Close")])
            plain_text = plain.read_text(encoding="utf-8")
        self.assertEqual(n, 4)
        self.assertEqual(text.split("// One text per line", 1)[1].split("\n", 1)[1],
                         "\n// == História · Episódio 1 ==\nおはよう。=Bom dia.\n"
                         "\n// == Menus · Common ==\n閉じる=Fechar\n開く=Abrir\n"
                         "\n// == Outras linhas ==\n決定=OK\n")
        self.assertEqual((pack.language, pack.title, pack.bad_lines, list(pack.entries)),
                         ("pt-BR", "T", 0, ["おはよう。", "閉じる", "開く", "決定"]))
        self.assertEqual(pack.sections, {"おはよう。": "História · Episódio 1", "閉じる": "Menus · Common",
                                         "開く": "Menus · Common", "決定": "Outras linhas"})
        self.assertNotIn("// ==", plain_text)                     # no sections: sorted, as before
        self.assertTrue(plain_text.endswith("// One text per line: Japanese=translation. Escapes: \\n line break, "
                                            "\\= equals sign, \\\\ backslash.\n閉じる=Close\n開く=Open\n"))


class ReadyMade(unittest.TestCase):
    """Ready-made translations from a stand-in for the GitHub release (a local web server)."""

    def test_download_update_changed_copy_and_precedence(self):
        import hashlib
        import http.server
        import json
        import threading
        from functools import partial
        from tlsvc import packs, ready

        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass

        with tempfile.TemporaryDirectory() as d:
            site, data, folder = Path(d) / "site", Path(d) / "data", Path(d) / "translations"
            site.mkdir()
            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(site)))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            old = ready.BASE, ready.READY, packs.READY, packs.TRANSLATIONS
            ready.BASE = f"http://127.0.0.1:{server.server_address[1]}/"
            ready.READY = packs.READY = data
            packs.TRANSLATIONS = folder

            def publish(body):
                raw = body.encode("utf-8")
                (site / "full-en.txt").write_bytes(raw)
                (site / "index.json").write_text(json.dumps({"format": 1, "files": [
                    {"language": "en", "file": "full-en.txt", "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
                     "lines": body.count("="), "title": "Full English translation", "updated": "2026-12-01"},
                    {"language": "en", "file": "../evil.txt", "size": 1, "sha256": "0" * 64},   # a path: refused
                    {"language": "xx", "file": "x-xx.txt", "size": 1, "sha256": "0" * 64},      # unknown language
                    {"language": "en", "file": "bad.txt", "size": 1, "sha256": "not hex"}]}), encoding="utf-8")
                offers = ready.fetch_index(timeout=5)
                self.assertEqual([o.file for o in offers], ["full-en.txt"])
                return offers[0]

            try:
                o = publish("// language: en\n閉じる=Close\n開く=Open\n")
                self.assertEqual(ready.status(o), "missing")
                self.assertIsNone(ready.download(o, timeout=5))
                self.assertEqual(ready.status(o), "current")
                self.assertEqual(packs.merged("en"), {"閉じる": "Close", "開く": "Open"})
                # a newer version is offered, never applied on its own
                o2 = publish("// language: en\n閉じる=Close\n開く=Open (v2)\n")
                self.assertEqual(ready.status(o2), "update")
                self.assertEqual(packs.merged("en")["開く"], "Open")
                ready.download(o2, timeout=5)
                self.assertEqual(packs.merged("en")["開く"], "Open (v2)")
                # a file of the user's own (imported, a friend's) wins over the ready-made one
                packs.write(folder / "a-friend-en.txt", "en", [("開く", "Unfold")])
                self.assertEqual(packs.merged("en")["開く"], "Unfold")
                self.assertEqual([p.ready_made for p in packs.packs("en")], [True, False])
                # changed on this PC: reported, and updating keeps the changed copy (as .bak, never loaded)
                o2.path.write_text("// language: en\n閉じる=Shut\n", encoding="utf-8")
                o3 = publish("// language: en\n閉じる=Close (v3)\n")
                self.assertEqual(ready.status(o3), "edited")
                backup = ready.download(o3, timeout=5)
                self.assertIn("Shut", backup.read_text(encoding="utf-8"))
                self.assertEqual(ready.status(o3), "current")
                self.assertEqual(len(packs.packs("en")), 2)
                # a download that doesn't match the list is refused and the installed file stays
                with self.assertRaises(IOError):
                    ready.download(ready.Offer("en", "full-en.txt", o3.size, "0" * 64), timeout=5)
                self.assertEqual(ready.status(o3), "current")
                self.assertEqual([name for name, _ in ready.installed("en")], ["full-en.txt"])
                ready.remove("full-en.txt")
                self.assertEqual((ready.installed("en"), o3.path.exists()), ([], False))
                with self.assertRaises(ValueError):
                    ready.remove("../x.txt")
            finally:
                ready.BASE, ready.READY, packs.READY, packs.TRANSLATIONS = old
                server.shutdown()
                server.server_close()


def _png(w, h, seed=0):
    """A real w x h PNG (one colour per seed)."""
    import struct
    import zlib

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    rows = b"".join(b"\x00" + bytes([seed % 256, 40, 80, 255]) * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


class EnglishPictures(unittest.TestCase):
    """English pictures (pictures.py): the published set from a stand-in for the GitHub release (a local
    folder, as SNTL_PICTURES_BASE allows), the player's own pictures, and what the game gets."""

    def setUp(self):
        from tlsvc import pictures
        self.tmp = tempfile.TemporaryDirectory()
        self.site, self.root = Path(self.tmp.name) / "site", Path(self.tmp.name) / "pictures"
        self.site.mkdir()
        self.old = pictures.BASE, pictures.PICTURES
        pictures.BASE = self.site.as_uri() + "/"
        pictures.PICTURES = self.root
        self.p = pictures

    def tearDown(self):
        self.p.BASE, self.p.PICTURES = self.old
        self.tmp.cleanup()

    def publish(self, members, extra=()):
        import hashlib
        import io
        import json
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for n, b in members.items():
                z.writestr(n, b)
        data = buf.getvalue()
        (self.site / "pics-en.zip").write_bytes(data)
        (self.site / "index.json").write_text(json.dumps({"format": 1, "packs": [
            {"language": "en", "file": "pics-en.zip", "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
             "count": sum(n.endswith(".png") for n in members), "updated": "2026-12-10"},
            {"language": "en", "file": "../evil.zip", "size": 1, "sha256": "0" * 64},     # a path: refused
            {"language": "xx", "file": "x.zip", "size": 1, "sha256": "0" * 64},           # unknown language
            {"language": "en", "file": "big.zip", "size": 1 << 40, "sha256": "0" * 64},   # too large
            *extra]}), encoding="utf-8")
        listed = self.p.fetch_index(timeout=5)
        self.assertEqual([x.file for x in listed], ["pics-en.zip"])
        return listed[0]

    def test_download_update_and_own_pictures_win(self):
        import json
        d = self.p.folder("en")
        v1 = {"A.png": _png(4, 2, 1), "B.png": _png(6, 2, 1), "B.json": b'{"match": [4, 2]}', "C.png": _png(4, 2, 1)}
        pack = self.publish(v1)
        self.assertEqual(self.p.status(pack), "missing")
        res = self.p.download(pack, timeout=5)
        self.assertEqual((res["added"], res["updated"], res["removed"], res["kept"]), (3, 0, 0, []))
        self.assertEqual(self.p.status(pack), "current")
        self.assertEqual(self.p.installed("en")["count"], 3)
        self.assertEqual([f.name for f in self.p.files("en")], ["A.png", "B.png", "C.png"])
        # the player's own: A changed, D added; then a new set changes A and B, drops C, adds E
        (d / "A.png").write_bytes(_png(4, 2, 7))
        (d / "D.png").write_bytes(_png(4, 2, 7))
        v2 = {"A.png": _png(4, 2, 2), "B.png": _png(6, 2, 2), "B.json": b'{"match": [4, 2]}', "E.png": _png(4, 2, 2)}
        pack2 = self.publish(v2)
        self.assertEqual(self.p.status(pack2), "update")
        res = self.p.download(pack2, timeout=5)
        self.assertEqual((res["added"], res["updated"], res["removed"], res["kept"]), (1, 1, 1, ["A"]))
        self.assertEqual((d / "A.png").read_bytes(), _png(4, 2, 7))          # theirs wins
        self.assertEqual((d / "D.png").read_bytes(), _png(4, 2, 7))          # never touched
        self.assertEqual((d / "B.png").read_bytes(), v2["B.png"])
        self.assertFalse((d / "C.png").exists())
        self.assertEqual([f.name for f in self.p.files("en")], ["A.png", "B.png", "D.png", "E.png"])
        # still theirs at the next update (only what the app put there is recorded)
        pack3 = self.publish({**v2, "A.png": _png(4, 2, 3)})
        self.assertEqual(self.p.download(pack3, timeout=5)["kept"], ["A"])
        self.assertEqual((d / "A.png").read_bytes(), _png(4, 2, 7))
        # a picture whose .json the player changed stays with it
        (d / "B.json").write_text('{"match": [5, 2]}', encoding="utf-8")
        pack4 = self.publish({**v2, "A.png": _png(4, 2, 3), "B.png": _png(6, 2, 4)})
        self.assertIn("B", self.p.download(pack4, timeout=5)["kept"])
        self.assertEqual((d / "B.png").read_bytes(), v2["B.png"])
        self.assertEqual(json.loads((d / "B.json").read_text(encoding="utf-8")), {"match": [5, 2]})
        # all the pictures deleted by hand: missing again, and the next download brings them back
        for f in d.iterdir():
            f.unlink()
        self.assertEqual(self.p.status(pack4), "missing")
        self.assertEqual(self.p.download(pack4, timeout=5)["added"], 3)

    def test_bad_downloads_change_nothing(self):
        import hashlib
        import io
        import zipfile
        good = self.publish({"A.png": _png(4, 2)})
        self.p.download(good, timeout=5)
        before = sorted((f.name, f.read_bytes()) for f in self.p.folder("en").iterdir())
        for members in ({"../A.png": _png(4, 2)}, {"sub/A.png": _png(4, 2)}, {"A.exe": b"MZ"},
                        {"A.png": b"not a picture"}, {"A.png": _png(4, 2), "a.png": _png(4, 2)},
                        {"CON.png": _png(4, 2)}, {"A.json": b"[1]"}, {}):
            pack = self.publish(members) if members else None
            if pack is None:     # an empty zip
                buf = io.BytesIO()
                zipfile.ZipFile(buf, "w").close()
                data = buf.getvalue()
                (self.site / "pics-en.zip").write_bytes(data)
                pack = self.p.Pack("en", "pics-en.zip", len(data), hashlib.sha256(data).hexdigest())
            with self.assertRaises(IOError, msg=str(list(members))):
                self.p.download(pack, timeout=5)
        with self.assertRaises(IOError):            # not the published SHA-256
            self.p.download(self.p.Pack("en", "pics-en.zip", good.size, "0" * 64), timeout=5)
        self.assertEqual(sorted((f.name, f.read_bytes()) for f in self.p.folder("en").iterdir()), before)
        self.assertEqual(self.p.status(good), "current")

    def test_add_checks_name_and_size(self):
        import json
        d = self.p.folder("en")
        d.mkdir(parents=True)
        (d / "X.png").write_bytes(_png(20, 10, 1))
        (d / "W.png").write_bytes(_png(30, 10, 1))                          # wider than the game's 20x10
        (d / "W.json").write_text(json.dumps({"match": [20, 10]}), encoding="utf-8")
        src = Path(self.tmp.name) / "mine.png"

        def mine(w, h):
            src.write_bytes(_png(w, h, 9))
            return src
        self.assertEqual(self.p.known("en"), ["W", "X"])
        self.assertEqual((self.p.game_size("X"), self.p.game_size("W"), self.p.game_size("Q")), ((20, 10), (20, 10), None))
        res = self.p.add(mine(20, 10), "X.png")
        self.assertEqual((res["path"].read_bytes(), res["checked"]), (_png(20, 10, 9), True))
        self.assertEqual(res["backup"].read_bytes(), _png(20, 10, 1))      # the one it replaced, never sent
        self.assertEqual([f.name for f in self.p.files("en")], ["W.png", "X.png"])
        with self.assertRaises(self.p.Refused):
            self.p.add(mine(21, 10), "X")
        self.p.add(mine(30, 10), "W")                                      # our wider size
        self.p.add(mine(20, 10), "W")                                      # the game's size
        with self.assertRaises(self.p.Refused):
            self.p.add(mine(25, 10), "W")
        self.assertFalse(self.p.add(mine(5, 5), "UI_T_Something_New")["checked"])   # unknown: can't check
        for bad in ("../evil", "a\\b", "CON", "x:y", " ", "name."):
            with self.assertRaises(self.p.Refused, msg=bad):
                self.p.add(mine(20, 10), bad)
        src.write_bytes(b"GIF89a")
        with self.assertRaises(self.p.Refused):
            self.p.add(src, "X")

    def test_the_game_gets_the_folder(self):
        from tlsvc import launcher
        d = self.p.folder("en")
        d.mkdir(parents=True)
        (d / "A.png").write_bytes(_png(4, 2))
        (d / "A.json").write_text('{"match": [4, 2]}', encoding="utf-8")
        (d / "A.png.bak").write_bytes(_png(4, 2))
        (d / "B.png.part").write_bytes(b"")
        self.assertEqual([f.name for f in launcher.picture_files("en")], ["A.png"])
        self.assertEqual(launcher.picture_files("pt"), [])
        self.assertFalse(launcher.DEFAULTS["pictures"])                     # only when the player switches them on


class MemoryConcurrency(unittest.TestCase):
    def test_open_while_another_connection_is_writing(self):
        # Real bug (1.1.0 dev): opening the memory always wrote the schema version, so it failed with
        # "database is locked" while live translation held a write transaction.
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "tm.sqlite"
            writer = TM(p)
            writer.add_source("閉じる", "sheet", "x")          # open write transaction, not committed
            reader = TM(p)                                      # must not need the write lock
            self.assertIsNotNone(reader.stats())
            reader.close()
            writer.close()


class WebPages(unittest.TestCase):
    def test_dictionary_first_then_engine_with_previous_paragraph(self):
        import time
        from tlsvc import packs, webview
        from tlsvc.languages import get

        class Engine:
            target, name, model = get("en"), "fake", "m"
            refs = []

            def translate_masked(self, masked, origin, ref, terms, max_tokens=512, temperature=None, reminder=None,
                                 source=None):
                Engine.refs.append(ref)
                return masked.replace("お詫び", "Apology").replace("<", "<")

        class Page:
            closed = False
            applied = {}

            def apply(self, item_id, translation, plain=False):
                Page.applied[item_id] = translation

        from tlsvc import dictionary
        with tempfile.TemporaryDirectory() as d:
            old_tm, old_packs, old_ready = webview.TM_PATH, packs.TRANSLATIONS, packs.READY
            old_dict = dictionary.TM_PATH, dictionary.GLOSSARY
            webview.TM_PATH, packs.TRANSLATIONS, packs.READY = Path(d) / "tm.sqlite", Path(d) / "translations", Path(d) / "ready"
            dictionary.TM_PATH, dictionary.GLOSSARY = Path(d) / "tm.sqlite", Path(d) / "none.tsv"
            try:
                packs.write(packs.TRANSLATIONS / "en.txt", "en", [("お知らせ", "News")])
                web = webview.WebTranslator(0, "en", Engine(), None)
                threading_start = __import__("threading").Thread(target=web._work, daemon=True)
                threading_start.start()
                web.request(Page(), {"url": "https://x/a.html?p=1", "items": [
                    {"id": 1, "text": "お知らせ"},                          # translation file: immediate
                    {"id": 2, "text": "<x1>お詫び</x1>について"}]})         # engine, markers kept
                for _ in range(50):
                    if 2 in Page.applied:
                        break
                    time.sleep(0.05)
                web.stop()
                threading_start.join(5)            # closes its dictionary connection
            finally:
                webview.TM_PATH, packs.TRANSLATIONS, packs.READY = old_tm, old_packs, old_ready
                dictionary.TM_PATH, dictionary.GLOSSARY = old_dict
        self.assertEqual(Page.applied[1], "News")
        self.assertEqual(Page.applied[2], "<x1>Apology</x1>について")
        self.assertIn("Previous paragraph: お知らせ", Engine.refs[0])


class BrFallback(unittest.TestCase):
    def test_br_dropped_twice_becomes_line_break(self):
        from tlsvc import pipeline
        from tlsvc.languages import get

        class Drops:
            target, name, model = get("en"), "fake", "m"

            def translate_masked(self, masked, origin, ref, terms, max_tokens=512, temperature=None, reminder=None,
                                 source=None):
                return "Huh?\nAre you mocking me?" if "⟦" not in masked else "Huh? Are you mocking me?"

        with tempfile.TemporaryDirectory() as d:
            g = Path(d) / "g.tsv"
            g.write_text("ja\ten\n", encoding="utf-8")
            # (story lines no longer carry their Japanese breaks at all; other text keeps them)
            text, checks = pipeline.translate(Drops(), Glossary(g), "ああ？<br>おちょくってんのか？", "sheet", "x")
        self.assertEqual(text, "Huh?\nAre you mocking me?")
        self.assertIn("<br> markers became line breaks", checks["warnings"])


class NoLockDuringModelCalls(unittest.TestCase):
    """Real bug (1.1.0, user's log): 'web page translation failed: database is locked'. Live and web
    translation added the text to the dictionary, then waited for the model with that write still
    open; the other one gave up after 30 s and its paragraph stayed Japanese."""

    def _engine(self, tm_path, seen):
        from tlsvc.languages import get

        class Engine:
            target, name, model = get("en"), "fake", "m"

            def translate_masked(self, masked, origin, ref, terms, max_tokens=512, temperature=None, reminder=None,
                                 source=None):
                other = TM(tm_path)                     # another part of the app writes meanwhile
                other.con.execute("PRAGMA busy_timeout = 200")
                other.add_source("別の画面の文字", "runtime", "other")
                other.commit()
                other.close()
                seen.append(masked)
                return "Translated"
        return Engine()

    def test_live_translation(self):
        from tlsvc import live as live_mod
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "tm.sqlite"
            TM(p).close()
            seen, replies = [], []
            old = live_mod.TM_PATH
            live_mod.TM_PATH = p
            try:
                lt = live_mod.LiveTranslator(self._engine(p, seen), lambda s, t: replies.append((s, t)),
                                             lambda *a: None, debounce=0.0)
                lt.start()
                lt.miss("新しい台詞です", "TMP_Text.set_text", "c1")
                for _ in range(100):
                    if replies:
                        break
                    __import__("time").sleep(0.05)
                lt.stop()
            finally:
                live_mod.TM_PATH = old
            self.assertEqual(replies, [("新しい台詞です", "Translated")])
            self.assertEqual(lt.stats.get("errors", 0), 0)

    def test_web_translation_and_plain_fallback(self):
        from tlsvc import webview
        from tlsvc.languages import get

        class MarkerBreaker:                         # loses markers, translates plain text fine
            target, name, model = get("en"), "fake", "m"

            def translate_masked(self, masked, origin, ref, terms, max_tokens=512, temperature=None, reminder=None,
                                 source=None):
                return "Plain words" + ("" if "⟦" not in masked else " ⟦0⟧")

        class Page:
            closed, applied = False, []

            def apply(self, item_id, translation, plain=False):
                Page.applied.append((item_id, translation, plain))

        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "tm.sqlite"
            TM(p).close()
            old = webview.TM_PATH
            webview.TM_PATH = p
            try:
                web = webview.WebTranslator(0, "en", MarkerBreaker(), None)
                web._dictionary = {}
                state = {"tm": None, "gl": Glossary(Path(d) / "none.tsv")}
                web._translate(state, Page(), 7, "<x1>お知らせ</x1>の<x2>本文</x2>です", "https://x/a.html", "")
                state["tm"].close()
            finally:
                webview.TM_PATH = old
        self.assertEqual(Page.applied, [(7, "Plain words", True)])
        self.assertEqual(webview.flatten("<x1>お知らせ</x1>の<x2/>本文"), "お知らせの 本文")

    def test_dates_are_translated_once(self):
        from tlsvc import webview
        from tlsvc.languages import get

        class Engine:
            target, name, model = get("en"), "fake", "m"
            calls = []

            def translate_masked(self, masked, origin, ref, terms, max_tokens=512, temperature=None, reminder=None,
                                 source=None):
                Engine.calls.append(source)
                return "Until " + masked.replace("まで", "")

        class Page:
            closed, applied = False, []

            def apply(self, item_id, translation, plain=False):
                Page.applied.append((item_id, translation))

        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "tm.sqlite"
            TM(p).close()
            old = webview.TM_PATH
            webview.TM_PATH = p
            try:
                web = webview.WebTranslator(0, "en", Engine(), None)
                web._dictionary = {}
                state = {"tm": None, "gl": Glossary(Path(d) / "none.tsv")}
                web._translate(state, Page(), 1, "2026/12/31 10:59まで", "u", "")
                web.request(Page(), {"url": "u", "items": [{"id": 2, "text": "2027/01/01 03:59まで"}]})
                state["tm"].close()
            finally:
                webview.TM_PATH = old
        self.assertEqual(len(Engine.calls), 1)                                  # one model call for all dates
        self.assertEqual(Page.applied, [(1, "Until 2026/12/31 10:59"), (2, "Until 2027/01/01 03:59")])


class LiveOrder(unittest.TestCase):
    def test_on_screen_first_and_nothing_starves(self):
        import time
        from collections import OrderedDict
        from tlsvc.live import AGING, LiveTranslator
        lt = LiveTranslator(None, lambda *a: None, lambda *a: None, debounce=0.0)
        now = time.monotonic()
        pending = OrderedDict()
        pending["old line"] = {"comp": "a", "t": now - 1, "template": None, "text": "old line"}
        pending["replaced"] = {"comp": "b", "t": now - 1, "template": None, "text": "replaced"}
        pending["new line"] = {"comp": "c", "t": now - 0.5, "template": None, "text": "new line"}
        latest = {"a": "old line", "b": "newer text of b", "c": "new line"}
        self.assertEqual(lt._next(pending, latest)["text"], "new line")      # on screen, newest
        self.assertEqual(lt._next(pending, latest)["text"], "old line")      # still on screen
        self.assertEqual(lt._next(pending, latest)["text"], "replaced")      # replaced: after the screen
        pending["waited"] = {"comp": "d", "t": now - AGING - 1, "template": None, "text": "waited"}
        pending["fresh"] = {"comp": "e", "t": now, "template": None, "text": "fresh"}
        latest.update(d="waited", e="fresh")
        self.assertEqual(lt._next(pending, latest)["text"], "waited")        # waited too long: next


class GlossaryExact(unittest.TestCase):
    def test_whole_text_terms_and_labels(self):
        from tlsvc import pipeline
        from tlsvc.languages import get
        from tlsvc.paths import DEFAULTS
        g = Glossary(DEFAULTS / "glossary.tsv")
        # the school on its own is a UI label (filter checkboxes): the short official name; in a
        # sentence the term gives the full one (it was "Kira-Ryu Academy" before the glossary)
        self.assertEqual(g.exact("輝立天翔学院"), "Kiritsu Tensho")
        self.assertIn("輝立天翔学院", [t.ja for t in g.matches("輝立天翔学院の生徒")])
        self.assertIn("蛇女", [t.ja for t in g.matches("蛇女の忍")])            # the short form 蛇女 = Hebijo
        self.assertEqual(g.exact("物防"), "P.DEF")
        self.assertEqual(g.exact("物防", "pt-BR"), "DEF F.")
        self.assertEqual(g.exact("忍気"), "Energy")                             # the label wins for a whole text
        self.assertEqual(g.exact("紅姫", "pt-BR"), "Benihime")                   # names: same in Latin script
        self.assertIsNone(g.exact("紅姫", "ru"))
        # the short label (P.DEF) stays out of sentences; the sentence form of the stat applies there
        self.assertEqual([(t.kind, t.en) for t in g.matches("物防を20%ダウン")], [("stat", "physical defense")])
        self.assertIn("忍気", [t.ja for t in g.matches("忍気を回復する")])
        # a label the game puts together from labels (a stat and its attribute, Ninja Beast Scroll): the
        # labels' short forms ("physical attack (Yin" ran past its tag), checked as such
        parts = g.matches("物攻 (陰)", "runtime")
        self.assertEqual(sorted((t.kind, t.en) for t in parts), [("label", "P.ATK"), ("label", "Yin")])
        self.assertEqual(Glossary.check("P.ATK (Yin)", parts), [])
        self.assertEqual(Glossary.check("physical attack (Yin)", parts), ["glossary: 物攻 should be 'P.ATK'"])
        self.assertEqual(Glossary.check("ATQ F. (Yin)", g.matches("物攻 (陰)"), "pt-BR"), [])
        self.assertEqual(sorted(t.en for t in g.matches("忍気・会心")), ["CRIT", "Energy"])
        self.assertIsNone(g.label_parts("物攻"))                                 # one whole term: exact()
        self.assertIsNone(g.label_parts("閃光"))                                 # not labels only
        sentence = [(t.kind, t.en) for t in g.matches("物攻 (陰)が上がる")]                # a sentence: not a label
        self.assertIn(("stat", "physical attack"), sentence)
        self.assertNotIn("label", [kind for kind, _ in sentence])

        class Never:
            target, name, model = get("en"), "fake", "m"

            def translate_masked(self, *a, **k):
                raise AssertionError("a glossary term must not reach the model")

        self.assertEqual(pipeline.translate(Never(), g, "物攻", "ui", "")[0], "P.ATK")
        # the gacha screen's dates and countdowns (the model had made "18:Up to 52" and "More62Hours 58Min")
        pairs, pt = g.exact_pairs("en"), g.exact_pairs("pt-BR")
        self.assertEqual(pairs["{0}/{1}/{2} {3}:{4}まで"], "Until {0}/{1}/{2} {3}:{4}")
        self.assertEqual((pairs["あと"], pairs["{0}時間{1}分"]), ("Left:", "{0}h {1}m"))
        self.assertEqual(pt["{0}日{1}回限定！"], "Limite: {1}x a cada {0} dia!")
        self.assertEqual(pairs["交換<space=0.15em>pt"], "Exch. pt")

    def test_furigana_and_story_line_breaks_are_not_sent_to_the_model(self):
        # real line: the model kept 妖魔 and spelled its reading out over the English ("If a 妖魔 youma appears")
        from tlsvc import pipeline
        from tlsvc.languages import get

        class Echo:
            target, name, model = get("en"), "fake", "m"
            seen = []

            def translate_masked(self, masked, *a, **k):
                Echo.seen.append(masked)
                return "If a youma appears, the damage will be immense." if "⟦" not in masked else masked

        g = Glossary(Path(tempfile.gettempdir()) / "no-such-glossary.tsv")
        src = ("<line-height=100%>妖魔<space=-2em><voffset=1em><size=40%><mspace=1.67em>ようま</mspace></size></voffset>"
               "が出現してしまうと<br>周囲への被害は甚大になります。")
        text, _ = pipeline.translate(Echo(), g, src, "story", "")
        self.assertEqual(text, "If a youma appears, the damage will be immense.")
        self.assertEqual(Echo.seen, ["妖魔が出現してしまうと周囲への被害は甚大になります。"])   # one sentence, no markup
        Echo.seen.clear()
        pipeline.translate(Echo(), g, "一行目<br>二行目", "ui", "")
        self.assertIn("⟦0⟧", Echo.seen[0])                                      # elsewhere a <br> stays a marker

    def test_named_placeholder_is_kept(self):
        masked, tokens = protect("{player}さん、<br>お疲れ様でした。")
        self.assertEqual(tokens, ["{player}", "<br>"])
        out, errors, _ = restore("{player}さん、<br>お疲れ様でした。", "Good work, ⟦0⟧.⟦1⟧", tokens)
        self.assertEqual((out, errors), ("Good work, {player}.<br>", []))
        self.assertIn("token 0", restore("x", "Good work.⟦1⟧", tokens)[1][0])     # dropping the name fails


class DictionaryOrder(unittest.TestCase):
    def test_what_wins(self):
        from tlsvc import dictionary, packs
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            tm = TM(d / "tm.sqlite")
            for ja, en in (("閉じる", "Shut (model)"), ("物防", "Physical Defense (model)"), ("開く", "Open (model)")):
                tm.set_translation(tm.add_source(ja, "runtime", "x"), en, "provisional", "fake")
            tm.close()
            (d / "g.tsv").write_text("ja\ten\tkind\n物防\tP.DEF\tlabel\n", encoding="utf-8")
            old = dictionary.TM_PATH, dictionary.GLOSSARY, packs.READY, packs.TRANSLATIONS
            dictionary.TM_PATH, dictionary.GLOSSARY = d / "tm.sqlite", d / "g.tsv"
            packs.READY, packs.TRANSLATIONS = d / "ready", d / "own"
            try:
                packs.write(d / "ready" / "full-en.txt", "en", [("閉じる", "Close (ready-made)"), ("物防", "PDEF (ready-made)")])
                packs.write(d / "own" / "mine-en.txt", "en", [("開く", "Open (mine)")])
                t = dictionary.table("en")
            finally:
                dictionary.TM_PATH, dictionary.GLOSSARY, packs.READY, packs.TRANSLATIONS = old
        self.assertEqual((t["閉じる"], t["物防"], t["開く"]), ("Close (ready-made)", "P.DEF", "Open (mine)"))

    def test_picture_translations_left_out_for_pictures(self):
        from tlsvc import dictionary, packs
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            tm = TM(d / "tm.sqlite")
            tm.set_translation(tm.add_source("氷着ガチや", "image", "ocr"), "Ice Girl Strong", "provisional", "fake")
            tm.set_translation(tm.add_source("ガチャ", "image", "ocr"), "Gacha", "provisional", "fake")
            tm.add_source("ガチャ", "runtime", "x")                       # also seen as game text
            tm.close()
            old = dictionary.TM_PATH, dictionary.GLOSSARY, packs.READY, packs.TRANSLATIONS
            dictionary.TM_PATH, dictionary.GLOSSARY = d / "tm.sqlite", d / "none.tsv"
            packs.READY, packs.TRANSLATIONS = d / "ready", d / "own"
            try:
                full, pictures = dictionary.table("en"), dictionary.table("en", skip_pictures=True)
            finally:
                dictionary.TM_PATH, dictionary.GLOSSARY, packs.READY, packs.TRANSLATIONS = old
        self.assertIn("氷着ガチや", full)
        self.assertEqual(pictures, {"ガチャ": "Gacha"})                    # a misread never matches its old nonsense


class OcrText(unittest.TestCase):
    HOOK = "ID または トークン を正しく設定できないため、\nDMM GAME PLAYER からゲームを再起動してください。"

    def test_hook_text_is_never_ocr_text(self):
        from tlsvc.ocr.text import OwnedText
        owned = OwnedText()
        owned.add(self.HOOK)
        owned.add("ゲームを終了します")
        owned.add("<x1>現在発生している不具合について</x1>")                 # a news paragraph (markers)
        # the exact OCR output of a real screenshot (it misread "ID" as "I")
        for line in ("Iまたはトークンを正しく設定できないため、", "DMMGAMEPLAYERからゲームを再起動してください。",
                     "ゲームを終了します", "現在発生している不具合について"):
            self.assertTrue(owned.owns(line), line)
        for line in ("期間限定イベント開催中！", "新キャラクター登場", "ガチャ確率", "忍商店"):
            self.assertFalse(owned.owns(line), line)

    def test_paragraphs_and_known_text_never_reaches_the_engine(self):
        from tlsvc.ocr.session import OcrSession
        from tlsvc.ocr.text import blocks, lines_from_ocr, normalize
        res = [{"bbox": [100, 100, 700, 130], "text": "本日より新しいイベントが始まりました。詳しくは", "chars": []},
               {"bbox": [100, 136, 520, 166], "text": "お知らせをご確認ください。", "chars": []},
               {"bbox": [900, 600, 1000, 630], "text": "OK", "chars": []},
               {"bbox": [100, 500, 300, 530], "text": "忍商店", "chars": []}]
        found = blocks(lines_from_ocr(res))
        self.assertEqual([b.text for b in found], ["本日より新しいイベントが始まりました。詳しくはお知らせをご確認ください。", "忍商店"])
        from tlsvc.ocr.match import Known
        s = OcrSession(1, "en", provider=object())
        s._known = Known({normalize("忍商店"): "Ninja Shop"})
        s._take(found)
        self.assertEqual(s._cache, {"忍商店": "Ninja Shop"})                     # from the dictionary
        self.assertEqual(list(s._pending), [found[0].key])                     # only the unknown one

    def test_misreads_match_known_text_and_nonsense_is_dropped(self):
        # real readings from the 1.2.0 test (role icons read as characters, a misread kanji)
        from tlsvc.ocr.match import Known
        from tlsvc.ocr.text import normalize
        k = Known({normalize(ja): en for ja, en in (("攻撃", "Attack"), ("妨害", "Disrupt"), ("防御", "Defense"),
                                                    ("消費", "Cost"), ("忍務", "Mission"), ("任務", "Task"),
                                                    ("水着ガチャ", "Swimsuit Gacha"))})
        self.assertEqual(k.find(normalize("口攻撃"))[0], "Attack")
        self.assertEqual(k.find(normalize("五(()妨害"))[0], "Disrupt")
        self.assertEqual(k.find(normalize("3口防御"))[0], "Defense")
        self.assertEqual(k.find(normalize("の消費20"))[0], "Cost 20")
        self.assertIsNone(k.find(normalize("氷着ガチや"))[0])     # two wrong of five: a logo, left alone
        self.assertIsNone(k.find(normalize("超務"))[0])     # one wrong of two: 忍務 or 任務? don't guess
        self.assertIsNone(k.find(normalize("お得な育成アイテムのセット"))[0])
        # two wrong of six is as often another word: the tutorial banner's 引き直し可能 showed "Reroll Confirm"
        self.assertIsNone(Known({normalize("引き直し確認"): "Reroll Confirm"}).find(normalize("引き直し可能"))[0])
        long = Known({normalize("パスレベル報酬一覧"): "Pass Level Rewards"})          # eight or more: two may be wrong
        self.assertEqual(long.find(normalize("パスレベル報洲一賢"))[0], "Pass Level Rewards")
        # the red "new" badge on the Theater button hides its ー: read as シアタ (user's screenshot, 2026-12-02)
        bar = Known({normalize(ja): en for ja, en in (("シアター", "Theater"), ("ガチャ", "Gacha"), ("ホーム", "Home"))})
        self.assertEqual(bar.find(normalize("シアタ"))[0], "Theater")
        self.assertIsNone(bar.find(normalize("ガチ"))[0])                          # two characters: too short to guess
        # more than one known text it could be the start of: no guess
        self.assertIsNone(Known({normalize("シアター1"): "a", normalize("シアター2"): "b"}).find(normalize("シアター"))[0])

    def test_glossary_term_wins_a_tie_and_old_picture_readings_are_not_reused(self):
        # real readings (1.2.0 test): 妨書 for the Disrupt role (妨害) showed "Block", an old misread
        from tlsvc.languages import get
        from tlsvc.ocr.match import Known
        from tlsvc.ocr.session import OcrSession
        from tlsvc.ocr.text import Block, normalize
        table = {"妨害": "Disrupt", "文書": "Document", "遺書": "Will"}
        self.assertIsNone(Known(table).find("妨書")[0])                         # three equally close: no guess
        self.assertEqual(Known(table, {"妨害"}).find("妨書")[0], "Disrupt")     # the game's term wins

        class Engine:
            target, name, model = get("en"), "fake", "m"
            calls = []

            def translate_masked(self, masked, *a, **k):
                Engine.calls.append(masked)
                return "Fresh translation"

        with tempfile.TemporaryDirectory() as d:
            tm = TM(Path(d) / "tm.sqlite")
            tm.set_translation(tm.add_source("確定ガチャ", "image", "ocr"), "Guaranteed Natch", "provisional", "fake")
            s = OcrSession(1, "en", provider=Engine())
            text = s._translate(tm, Glossary(Path(d) / "none.tsv"), Block([], "確定ガチャ", normalize("確定ガチャ"),
                                                                           0, 0, 10, 10, 10))
            tm.close()
        self.assertEqual((text, len(Engine.calls)), ("Fresh translation", 1))

    def test_character_screen_labels_are_left_alone(self):
        # the player's call after testing: boxes over role/skill labels, names and badges only clutter
        from tlsvc.ocr.match import Known
        from tlsvc.ocr.session import OcrSession
        from tlsvc.ocr.text import Block, normalize
        s = OcrSession(1, "en", provider=object())
        s._known = Known({normalize(ja): en for ja, en in (("攻撃", "Attack"), ("回復", "Heal"), ("忍商店", "Ninja Shop"),
                                                           ("回復アイテム", "Healing Items"), ("攻撃力アップ", "ATK Up"))})
        s._skip |= {normalize("橙華")}                                         # names come from the glossary
        found = [Block([], t, normalize(t), 10 + 100 * i, 10, 80, 20, 20) for i, t in
                 enumerate(("口攻撃", "秘伝忍法書解放率100%", "橙華", "同復", "忍商店", "お得な育成アイテムのセット",
                            "回復アイテム", "攻撃力アップ", "橙華ピックアップ召集中です"))]
        s._take(found)
        # texts that merely contain a skipped word are pictures like any other
        self.assertEqual(s._cache, {"忍商店": "Ninja Shop", "回復アイテム": "Healing Items", "攻撃力アップ": "ATK Up"})
        self.assertEqual(list(s._pending), [normalize("お得な育成アイテムのセット"), normalize("橙華ピックアップ召集中です")])

    def test_banner_lettering_is_left_alone_sentences_are_translated(self):
        # real readings of the gacha screen (1.2.0 test): the left banners and the logo got boxes
        from tlsvc.ocr.match import Known
        from tlsvc.ocr.session import OcrSession
        from tlsvc.ocr.text import Block, normalize
        s = OcrSession(1, "en", provider=object())
        s._known = Known({normalize("ガチャ"): "Gacha"})
        texts = ("リリース記念!", "時間限定!\n確定ガチヤ", "氷着ガチン", "正式サービス", "ガチャ",
                 "10連でSR以上1枚確定!", "水着姿のシノビたちが全員参戦!")
        s._take([Block([], t, normalize(t), 10, 10 + 40 * i, 300, 30, 30) for i, t in enumerate(texts)])
        self.assertEqual(s._cache, {"ガチャ": "Gacha"})                         # a known image button
        self.assertEqual(list(s._pending), [normalize(t) for t in texts[-2:]])   # only the sentences
        self.assertTrue({normalize(t) for t in texts[:4]} <= s._failed)

    def test_guesses_on_logos_and_short_uncertain_readings_show_nothing(self):
        # real readings: the tutorial banner's logo read as ガチャン ("Gacha" via the known ガチャ inside it),
        # an uncertain 内聖 on a character screen shown as "Details" (one character from 内容)
        import numpy as np
        from tlsvc.ocr.match import Known
        from tlsvc.ocr.session import OcrSession, over_game
        from tlsvc.ocr.text import Block, normalize
        s = OcrSession(1, "en", provider=object())
        s._known = Known({normalize(ja): en for ja, en in (("ガチャ", "Gacha"), ("忍務", "Mission"), ("内容", "Details"))})
        frame = np.zeros((1080, 1920, 4), np.uint8)
        logo = Block([], "ガチャン", normalize("ガチャン"), 110, 256, 172, 48, 48)
        button = Block([], "忍務", normalize("忍務"), 1611, 767, 209, 87, 87, reliable=False)   # big, read exactly
        nav = Block([], "ガチャ", normalize("ガチャ"), 1587, 961, 106, 32, 32)
        unsure = Block([], "内聖、", normalize("内聖、"), 1550, 464, 50, 19, 19, reliable=False)
        s._take([logo, button, nav, unsure], frame)
        self.assertEqual(s._cache, {"忍務": "Mission", "ガチャ": "Gacha"})
        # the game's browser over the picture pauses reading; one left off-screen doesn't
        self.assertTrue(over_game([(500, 300, 1200, 700)], (200, 100, 1920, 1080)))
        self.assertFalse(over_game([(-3000, 0, 1200, 700)], (200, 100, 1920, 1080)))

    def test_translation_stays_up_exactly_while_its_letters_are_there(self):
        # the gacha banner text sits on a see-through box over an animation: its box came and went
        import numpy as np
        from tlsvc.ocr.session import OcrSession, strokes
        from tlsvc.ocr.text import Block, normalize

        def letters(seed):
            r = np.random.default_rng(seed)
            return [(int(r.integers(0, 380)), int(r.integers(0, 30)), int(r.integers(2, 4)), int(r.integers(6, 14)))
                    for _ in range(60)]

        def frame(bg, marks, wave=0):
            f = np.zeros((200, 600, 4), np.uint8)
            f[:, :, :3] = bg
            if wave:                                              # a soft moving pattern behind
                yy, xx = np.mgrid[0:200, 0:600]
                f[:, :, :3] = np.clip(f[:, :, :3] + (wave * np.sin(xx / 29.0 + yy / 41.0))[..., None], 0, 255)
            for x, y, w, h in marks:                              # white strokes at (100, 80)
                f[80 + y:80 + y + h, 100 + x:100 + x + w, :3] = 255
            return f

        text = "10連でSR以上1枚確定!"
        first = frame((150, 130, 40), letters(1))
        b = Block([], text, normalize(text), 100, 80, 400, 45, 30)
        b.strokes = strokes(first, b)
        s = OcrSession(1, "en", provider=object())
        s._take([b], first)
        s._cache[b.key] = "Guaranteed SR+ in 10 pulls!"
        animated = frame((60, 200, 220), letters(1), wave=25)
        s._hide_changed(animated)
        self.assertEqual([lb[5] for lb in s.labels()], ["Guaranteed SR+ in 10 pulls!"])   # stays up
        s._take([], animated)                                     # a read that missed it: still up
        self.assertEqual(len(s.labels()), 1)
        misread = Block([], "10連でSR以上1枚確走!", normalize("10連でSR以上1枚確走!"), 102, 81, 396, 44, 30)
        s._take([misread], animated)                              # the same letters read differently
        self.assertEqual(s._scene, [b])
        self.assertNotIn(misread.key, s._pending)
        other = frame((60, 200, 220), letters(2), wave=25)        # other text of the same size, same place
        s._hide_changed(other)
        self.assertEqual(s.labels(), [])
        s._take([], other)
        self.assertEqual(s._scene, [])
        s._take([], frame((150, 130, 40), []))                    # gone
        self.assertEqual(s.labels(), [])

    def test_nothing_is_read_inside_the_games_browser(self):
        from tlsvc.ocr.session import outside
        from tlsvc.ocr.text import Line
        lines = [Line("お知らせ一覧", 300, 200, 200, 30), Line("ガチャ", 1500, 950, 120, 40)]
        # the browser window on screen at (500, 300) size 1200x700; the game's client area starts at (200, 100)
        kept = outside(lines, [(500, 300, 1200, 700)], (200, 100, 1920, 1080))
        self.assertEqual([ln.text for ln in kept], ["ガチャ"])

    def test_unreliable_reading_that_matches_nothing_shows_nothing(self):
        from tlsvc.ocr.match import Known
        from tlsvc.ocr.session import OcrSession
        from tlsvc.ocr.text import blocks, lines_from_ocr
        res = [{"bbox": [10, 10, 200, 40], "text": "大目い、閃く",
                "chars": [{"char": c, "conf": v} for c, v in zip("大目い、閃く", (0.27, 0.5, 0.6, 0.9, 0.8, 0.7))]}]
        found = blocks(lines_from_ocr(res))
        self.assertFalse(found[0].reliable)
        s = OcrSession(1, "en", provider=object())
        s._known = Known({})
        s._take(found)
        self.assertEqual((s._pending, s._cache), ({}, {}))                      # not sent to the engine

    def test_same_label_read_differently_keeps_its_translation(self):
        from tlsvc.ocr.match import Known
        from tlsvc.ocr.session import OcrSession
        from tlsvc.ocr.text import Block, normalize
        s = OcrSession(1, "en", provider=object())
        s._known = Known({})
        first = Block([], "お得な育成アイテムのセット", normalize("お得な育成アイテムのセット"), 100, 100, 300, 30, 30)
        s._take([first])
        s._cache[first.key] = "A great set of training items"
        again = Block([], "お得な育成アイテのセット", normalize("お得な育成アイテのセット"), 102, 101, 296, 30, 30)
        s._take([again])
        self.assertEqual(s._cache[again.key], "A great set of training items")

    def test_short_labels_and_released_text(self):
        from tlsvc.ocr.text import OwnedText
        owned = OwnedText()
        owned.add("ガチャ「72時間限定！水着SSR確定ガチャ」開催！")              # a news title, untranslated
        self.assertFalse(owned.owns("ガチャ"))           # the Gacha button is a picture, not that title
        owned.add("お知らせ")
        self.assertTrue(owned.owns("お知らせ"))
        owned.discard("お知らせ")                         # translated: English on screen now
        self.assertFalse(owned.owns("お知らせ"))

    def test_box_colour_follows_the_button(self):
        import numpy as np
        from tlsvc.ocr.session import background
        from tlsvc.ocr.text import Block
        frame = np.zeros((100, 200, 4), np.uint8)
        frame[:, :] = (240, 245, 250, 255)                                     # a light label (BGRA)
        frame[40:60, 50:150] = (20, 20, 20, 255)                               # its text
        b = Block([], "x", "x", 50, 40, 100, 20, 20)
        self.assertEqual(background(frame, b), (250, 245, 240))
        frame[:, :] = np.random.default_rng(1).integers(0, 255, (100, 200, 4), dtype=np.uint8)
        self.assertIsNone(background(frame, b))                                # busy picture: dark box


class ParallelDownload(unittest.TestCase):
    """Real problem (1.2.0 test, Cloudflare WARP): one download stream fell to 0.2 MB/s; four parallel
    streams got 40 MB/s. Models download in parallel pieces, resumable piece by piece."""

    def _serve(self, data, ranges=True, delay=0.0):
        import http.server
        import threading
        import time

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                time.sleep(delay)                     # a slow server, so a pause lands mid-download
                rng = self.headers.get("Range")
                if rng and ranges:
                    a, b = rng.split("=")[1].split("-")
                    a, b = int(a), (int(b) if b else len(data) - 1)
                    body = data[a:b + 1]
                    self.send_response(206)
                    self.send_header("Content-Range", f"bytes {a}-{b}/{len(data)}")
                else:
                    body = data
                    self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}/"

    def _model(self, base, data, folder):
        import hashlib
        from tlsvc import models

        class Local(models.Model):
            url = property(lambda self: base + self.file)

        old = models.MODELS, models.PIECE, models.STREAMS
        models.MODELS, models.PIECE, models.STREAMS = folder, 256 << 10, 3
        self.addCleanup(lambda: setattr(models, "MODELS", old[0]) or setattr(models, "PIECE", old[1])
                        or setattr(models, "STREAMS", old[2]))
        return Local("t", "Test", "", "r", "v", "m.gguf", len(data), hashlib.sha256(data).hexdigest(), "chat", "t")

    def test_parallel_resume_and_fallback(self):
        import os
        import threading
        from tlsvc import models
        data = os.urandom(5 * 1024 * 1024 + 12345)
        with tempfile.TemporaryDirectory() as d:
            m = self._model(self._serve(data, delay=0.1), data, Path(d))
            # pause after ~1 MB, then resume: only the missing pieces are fetched
            cancel = threading.Event()
            with self.assertRaises(models.Cancelled):
                models.download(m, lambda what, done, total: what == "downloading" and done > (1 << 20)
                                and cancel.set(), cancel)
            state = m.path.with_name(m.path.name + ".part.json")
            self.assertTrue(state.exists())
            models.download(m)
            self.assertEqual((m.path.read_bytes() == data, models.status(m), state.exists()), (True, "installed", False))
            # a partial file from the old one-stream download is continued, not restarted
            models.delete(m)
            m.path.with_name(m.path.name + ".part").write_bytes(data[:700_000])
            models.download(m)
            self.assertEqual(m.path.read_bytes(), data)

    def test_crawling_stream_reconnects_and_continues(self):
        import http.server
        import os
        import threading
        import time
        from tlsvc import models
        data = os.urandom(1 << 20)
        starts = []

        class Throttling(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                a, b = self.headers["Range"].split("=")[1].split("-")
                a, b = int(a), int(b)
                starts.append(a)
                body = data[a:b + 1]
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {a}-{b}/{len(data)}")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    if len(starts) == 1:              # the first connection crawls after a fast start
                        self.wfile.write(body[:64 << 10])
                        for k in range(64 << 10, len(body), 4 << 10):
                            time.sleep(0.05)
                            self.wfile.write(body[k:k + (4 << 10)])
                    else:
                        self.wfile.write(body)
                except ConnectionError:               # the client gave up on the crawling stream
                    pass

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Throttling)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with tempfile.TemporaryDirectory() as d:
            m = self._model(f"http://127.0.0.1:{server.server_address[1]}/", data, Path(d))
            old = models.PIECE, models.STREAMS, models.SLOW_WINDOW, models.CHUNK, models.SLOW_MIN_LEFT
            models.PIECE, models.STREAMS, models.SLOW_WINDOW, models.CHUNK, models.SLOW_MIN_LEFT = \
                1 << 20, 1, 0.3, 4 << 10, 64 << 10
            try:
                t0 = time.monotonic()
                models.download(m)
            finally:
                models.PIECE, models.STREAMS, models.SLOW_WINDOW, models.CHUNK, models.SLOW_MIN_LEFT = old
            self.assertEqual(m.path.read_bytes(), data)
        self.assertGreaterEqual(len(starts), 2)
        self.assertGreater(starts[1], 0)                 # continued from where it got to, not from 0
        self.assertLess(time.monotonic() - t0, 5)         # instead of ~12 s at the crawling speed

    def test_server_without_ranges(self):
        import os
        from tlsvc import models
        data = os.urandom(600_000)
        with tempfile.TemporaryDirectory() as d:
            m = self._model(self._serve(data, ranges=False), data, Path(d))
            models.download(m)
            self.assertEqual((m.path.read_bytes() == data, models.status(m)), (True, "installed"))


class WindowShape(unittest.TestCase):
    def test_keeps_aspect_and_follows_the_dragged_side(self):
        from tlsvc.window import fitted
        self.assertEqual(fitted((1600, 700), (1280, 720), 16 / 9), (1600, 900))    # width dragged
        self.assertEqual(fitted((1300, 1000), (1280, 720), 16 / 9), (1778, 1000))  # height dragged
        self.assertEqual(fitted((300, 200), (1280, 720), 16 / 9), (640, 360))      # never tiny

    def test_a_game_that_reopens_too_big_is_fitted(self):
        # the game remembers the size it closed at: maximized (2560x1369) or full screen (2560x1440)
        from tlsvc.window import fit_in, shape
        self.assertEqual(fit_in((0, 0, 2560, 1392), (16, 39), 16 / 9), ((2405, 1353), (69, 0)))
        self.assertEqual(fit_in((2560, 0, 1920, 1032), (16, 39), 16 / 9), ((1765, 993), (2629, 0)))
        (w, h), _ = fit_in((0, 0, 1366, 728), (16, 39), 1280 / 721)
        self.assertTrue(w + 16 <= 1366 and h + 39 <= 728, (w, h))
        self.assertAlmostEqual(shape((1280, 721)), 1280 / 721)       # the game's own shape
        self.assertEqual(shape((2560, 1369)), 16 / 9)                 # reopened maximized: not its shape

    def test_maximized_stays_where_windows_put_it(self):
        # 2026-12-03 (1440p, taskbar 48 px): the engine re-centres its window on the monitor when it
        # changes resolution, pushing a maximized window 24 px under the taskbar; maximize is Windows'
        # own now, and the window is held where Windows put it until the player restores it. Not
        # maximized any more always means the player restored it (re-maximizing a window whose
        # restored size was the maximized one left it stuck, unresizable)
        from tlsvc import window
        calls = []

        class Fake:
            def SetWindowPos(self, *a): calls.append(("pos", a[2:6]))
            def SetWindowPlacement(self, h, wp): calls.append(("placement", wp._obj.showCmd))

        posted = []
        r = window.Resizer(1, posted.append, lambda *a: None)
        r._max = ((-8, -8, 2576, 1408), (2560, 1369))
        primary = ((0, 0, 2560, 1440), (0, 0, 2560, 1392))
        second = ((2560, 0, 1920, 1080), (2560, 0, 1920, 1032))
        real = window.user32, window.window_rect, window.monitor
        try:
            window.user32 = Fake()
            window.monitor = lambda h: primary
            window.window_rect = lambda h: (-8, 16, 2576, 1408)        # the engine centred it
            self.assertEqual(r._keep_maximized(1, True, (2560, 1369)), (2560, 1369))
            self.assertEqual(calls.pop(), ("pos", (-8, -8, 2576, 1408)))
            self.assertIsNone(r._keep_maximized(1, False, (2560, 1369)))  # restored, even at that size
            window.window_rect = lambda h: (300, 200, 1296, 759)
            self.assertIsNone(r._keep_maximized(1, False, (1280, 720)))
            self.assertEqual(calls, [])
            # Win+Shift+Right: Windows moves it, still maximized, to the 1080p monitor: followed, drawn there
            window.monitor = lambda h: second
            window.window_rect = lambda h: (2552, -8, 1936, 1048)
            self.assertEqual(r._keep_maximized(1, True, (1920, 1009)), (1920, 1009))
            self.assertEqual(calls, [])
            self.assertEqual(posted[-1], {"type": "resolution", "width": 1920, "height": 1009, "mode": "windowed"})
            self.assertEqual(r._max, ((2552, -8, 1936, 1048), (1920, 1009)))
        finally:
            window.user32, window.window_rect, window.monitor = real

    def test_moving_the_window_is_not_fought(self):
        # 2026-12-03: "when im moving the window around it buggs locations sometimes": for 2.5 s after
        # a resize the window was put back wherever it had been. Only the engine's centring as the game
        # redraws is undone, once; a move with the mouse (button down) or before the redraw is the player's
        from tlsvc import window
        calls, button = [], [False]

        class Fake:
            def SetWindowPos(self, *a): calls.append(a[2:4])
            def GetAsyncKeyState(self, vk): return -32768 if button[0] else 0

        r = window.Resizer(1, lambda m: None, lambda *a: None)
        real = window.user32, window.window_rect
        at = [(400, 300, 1696, 993)]
        try:
            window.user32 = Fake()
            window.window_rect = lambda h: at[0]
            r._keep_here(1, (2000, 1125))
            button[0], at[0] = True, (900, 200, 1696, 993)             # the player drags it before the redraw
            r._keep_place(1, (1680, 954), 0.0)
            button[0] = False
            r._keep_place(1, (1680, 954), 0.1)
            at[0] = (900, 200, 2016, 1164)                             # redrawn where they left it
            r._keep_place(1, (2000, 1125), 0.2)
            self.assertEqual(calls, [])
            button[0], at[0] = True, (100, 50, 2016, 1164)             # and moved again with the mouse
            r._keep_place(1, (2000, 1125), 0.3)
            self.assertEqual(calls, [])
            r._place = ((2000, 1125), (900, 200), 10.0)               # the engine's centring, mouse up
            button[0], at[0] = False, (272, 114, 2016, 1164)
            r._keep_place(1, (2000, 1125), 0.4)
            self.assertEqual(calls, [(900, 200)])
            self.assertIsNone(r._place)                                # once: then the window is the player's
            at[0] = (500, 500, 2016, 1164)
            self.assertIsNone(r._place)
        finally:
            window.user32, window.window_rect = real


class BrWithOtherMarkup(unittest.TestCase):
    def test_skill_description_retried_with_line_breaks(self):
        # real failure (1.2.0 test): "token 3 '<br>' appears 0x" on a skill description
        from tlsvc import pipeline
        from tlsvc.languages import get

        class LosesBr:
            target, name, model = get("en"), "fake", "m"

            def translate_masked(self, masked, origin, ref, terms, max_tokens=512, temperature=None, reminder=None,
                                 source=None):
                m = re.findall(r"⟦\d+⟧", masked)
                if "\n" in masked:                    # retried with a line break: 6 markers, kept
                    return f"Deals {m[0]}{m[1]}%{m[2]} damage\nRaises own N.ATK by {m[3]}{m[4]}%{m[5]}"
                # 7 markers, the 4th is the <br>: dropped, as the model did
                return f"Deals {m[0]}{m[1]}%{m[2]} damage, raises own N.ATK by {m[4]}{m[5]}%{m[6]}"

        import re
        src = '敵単体に<style="OR_01">{0}%</style>ダメージ<br>自身の術攻を<style="OR_01">{1}%</style>アップ'
        with tempfile.TemporaryDirectory() as d:
            g = Path(d) / "g.tsv"
            g.write_text("ja\ten\n", encoding="utf-8")
            text, checks = pipeline.translate(LosesBr(), Glossary(g), src, "runtime", "")
        self.assertEqual(text, 'Deals <style="OR_01">{0}%</style> damage\nRaises own N.ATK by <style="OR_01">{1}%</style>')
        self.assertIn("<br> markers became line breaks", checks["warnings"])


class FormattingLastResort(unittest.TestCase):
    """Real failure (1.2.0 test): the data-download dialog stayed Japanese ("tags '<size=28>'...'</size>'
    now wrap no text"), and text in pictures left it alone because the hook owned it."""
    SRC = ('ゲームを遊ぶために必要なデータを\nダウンロードします。\n\n<style="RD_01">ダウンロードサイズ　{0}MB</style>\n\n'
           '<size=28>通信環境の良いところで通信を行ってください。\nWi-Fiへの接続をおすすめします。</size>')

    def test_translated_without_its_styling(self):
        from tlsvc import pipeline
        from tlsvc.languages import get

        class BreaksStyling:                          # every marker crammed at the end, except the placeholder
            target, name, model = get("en"), "fake", "m"

            def translate_masked(self, masked, origin, ref, terms, max_tokens=512, temperature=None, reminder=None,
                                 source=None):
                marks = re.findall(r"⟦\d+⟧", masked)
                if len(marks) == 1:
                    return f"Downloading data needed to play.\n\nDownload size {marks[0]} MB\n\nUse a good connection."
                return "Downloading data needed to play.\n\nDownload size MB " + "".join(marks)

        import re
        with tempfile.TemporaryDirectory() as d:
            g = Path(d) / "g.tsv"
            g.write_text("ja\ten\n", encoding="utf-8")
            text, checks = pipeline.translate(BreaksStyling(), Glossary(g), self.SRC, "runtime", "")
        self.assertEqual(text, "Downloading data needed to play.\n\nDownload size {0} MB\n\nUse a good connection.")
        self.assertIn("formatting dropped: the model couldn't keep it", checks["warnings"])

    def test_a_line_the_engine_gives_up_on_is_released(self):
        from tlsvc import live as live_mod
        from tlsvc.languages import get

        class Fails:
            target, name, model = get("en"), "fake", "m"

            def translate_masked(self, *a, **k):
                return "nonsense without the placeholder"

        released = []
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "tm.sqlite"
            TM(p).close()
            old = live_mod.TM_PATH
            live_mod.TM_PATH = p
            try:
                lt = live_mod.LiveTranslator(Fails(), lambda *a: None, lambda *a: None, debounce=0.0,
                                             gave_up=released.append)
                lt.start()
                lt.miss("残り{0}回です", "TMP_Text.set_text", "c")
                for _ in range(100):
                    if released:
                        break
                    __import__("time").sleep(0.05)
                lt.stop()
            finally:
                live_mod.TM_PATH = old
        self.assertEqual(released, ["残り{0}回です"])


class WholeTextMarkup(unittest.TestCase):
    """Real failures (1.1.0 bulk run, news pages): small models move the markers of a tag pair that
    wraps the whole text to the end. The wrapper is now set aside and put back."""

    def test_wrapper_set_aside(self):
        from tlsvc.protect import outer_markup
        self.assertEqual(outer_markup('<style="RD_01">入力内容が異なります</style>'),
                         ('<style="RD_01">', "入力内容が異なります", "</style>"))
        self.assertEqual(outer_markup("<x1><x2>お詫び</x2></x1>"), ("<x1><x2>", "お詫び", "</x2></x1>"))
        self.assertEqual(outer_markup("<b>A</b>と<b>B</b>")[0], "")                 # two pairs: not a wrapper
        self.assertEqual(outer_markup('<style="RD_01">{0} 円</style>をこえて')[0], "")
        self.assertEqual(outer_markup("<b>A<b>B</b>C</b>"), ("<b>", "A<b>B</b>C", "</b>"))

    def test_pipeline_puts_the_wrapper_back(self):
        from tlsvc import pipeline
        from tlsvc.languages import get

        class MovesMarkers:            # what Gemma did: every marker at the end
            target, name, model = get("en"), "fake", "m"
            seen = []

            def translate_masked(self, masked, origin, ref, terms, max_tokens=512, temperature=None, reminder=None,
                                 source=None):
                MovesMarkers.seen.append(masked)
                marks = "".join(re.findall(r"⟦\d+⟧", masked))
                return "You are out of stamina." + (" " + marks if marks else "")

        import re
        with tempfile.TemporaryDirectory() as d:
            g = Path(d) / "g.tsv"
            g.write_text("ja\ten\n", encoding="utf-8")
            text, checks = pipeline.translate(MovesMarkers(), Glossary(g), '<style="RD_01">スタミナが不足しています。</style>',
                                              "sheet", "")
        self.assertEqual(text, '<style="RD_01">You are out of stamina.</style>')
        self.assertEqual(MovesMarkers.seen, ["スタミナが不足しています。"])        # no markers to lose

    def test_highlight_around_a_number_counts_as_text(self):
        src = '<style="RD_01">{0} 円</style>をこえて買うことはできません。'
        masked, tokens = protect(src)
        out, errors, _ = restore(src, "Cannot buy for more than ⟦0⟧⟦1⟧ ⟦2⟧ yen.", tokens)
        self.assertEqual(errors, [])
        self.assertEqual(out, 'Cannot buy for more than <style="RD_01">{0} </style> yen.')


class GlossaryNames(unittest.TestCase):
    def test_short_names_only_on_their_own(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "g.tsv"
            p.write_text("ja\ten\tkind\n響\tHibiki\tname\n胡桃\tKomomo\tname\n", encoding="utf-8")
            g = Glossary(p)
            self.assertEqual([t.en for t in g.matches("響、胡桃と組め。")], ["Komomo", "Hibiki"])
            self.assertEqual(g.matches("それは影響が大きい。"), [])

    def test_two_kanji_names_before_an_item(self):
        # costume and item names are the character's name followed by the item (閃光水着サングラス): Senko,
        # not "Flash Swimsuit Shades"; a kanji right before the name still means another word
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "g.tsv"
            p.write_text("ja\ten\tkind\n閃光\tSenko\tname\n響\tHibiki\tname\n", encoding="utf-8")
            g = Glossary(p)
            self.assertEqual([t.en for t in g.matches("閃光水着サングラス")], ["Senko"])
            self.assertEqual([t.en for t in g.matches("閃光の髪型")], ["Senko"])
            self.assertEqual(g.matches("大閃光が走った"), [])
            self.assertEqual(g.matches("響子と話す"), [])                       # one kanji: on its own only

    def test_name_check_whole_word_and_every_latin_language(self):
        # 2026-12-03: the ready-made Portuguese had 久遠 as "Senko"/"Kuuou" and ひーら as "Hirano" — names
        # keep their English spelling in Latin-script languages, as a whole word
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "g.tsv"
            p.write_text("ja\ten\tkind\tnote\tsource\tpt-BR\n久遠\tKuon\tname\t\t\t\nひーら\tHira\tname\t\t\t\n",
                         encoding="utf-8")
            g = Glossary(p)
            t = g.matches("久遠先輩とひーら")
        self.assertEqual(Glossary.check("A Kuon-senpai e a Hira", t, "pt-BR"), [])
        self.assertEqual(len(Glossary.check("A Senko-senpai e a Hirano", t, "pt-BR")), 2)
        self.assertEqual(len(Glossary.check("Kuuou-senpai and Hira's doll", t, "en")), 1)
        self.assertEqual(Glossary.check("久遠先輩", t, "ja"), [])           # no Latin form to hold it to

    def test_shipped_nicknames_and_fubuki(self):
        from tlsvc.paths import DEFAULTS
        g = Glossary(DEFAULTS / "glossary.tsv")
        self.assertEqual({t.en for t in g.matches("こももん先輩となーぎー先輩")}, {"Komomon", "Nagii"})
        self.assertEqual([t.en for t in g.matches("ひーらは硬い水が好き")], ["Hira"])
        self.assertEqual([t.en for t in g.matches("雪不帰様に出会った")], ["Fubuki"])


class GlossaryLanguages(unittest.TestCase):
    def test_language_columns_in_prompt_and_check(self):
        from tlsvc import prompts
        from tlsvc.languages import get
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "g.tsv"
            p.write_text("ja\ten\tkind\tnote\tsource\tpt-BR\n忍魂\tShinobi Soul\tcurrency\t\t\tAlma Shinobi\n"
                         "紅姫\tBenihime\tname\t\t\t\n", encoding="utf-8")
            terms = Glossary(p).matches("紅姫が忍魂を使う")
        self.assertEqual({t.ja: t.form("pt-BR") for t in terms}, {"忍魂": "Alma Shinobi", "紅姫": None})
        msg = prompts.user_message("紅姫が忍魂を使う", "story", "", terms, get("pt-BR"))
        self.assertIn("Glossary (use exactly): 忍魂 = Alma Shinobi", msg)
        self.assertIn("otherwise keep the name): 紅姫 = Benihime", msg)          # names: the English form
        self.assertEqual(Glossary.check("Benihime usa a Alma Shinobi", terms, "pt-BR"), [])
        self.assertTrue(Glossary.check("Benihime usa a Shinobi Soul", terms, "pt-BR"))
        self.assertIn("忍魂 = Shinobi Soul", prompts.user_message("x", "story", "", terms, get("en")))

    def test_shipped_glossary_has_portuguese(self):
        from tlsvc.paths import DEFAULTS
        g = Glossary(DEFAULTS / "glossary.tsv")
        forms = {t.ja: t.form("pt-BR") for t in g.terms}
        self.assertEqual((forms["忍務"], forms["忍魂"], forms["紅姫"]), ("Missão", "Alma Shinovi", None))
        self.assertEqual(g.matches("シノネクパスを購入")[0].en, "Shinonex Pass")    # the longer term wins

    def test_player_feedback_terms(self):
        # 2026-12-02: the game's own spelling is Shinovi; 繚 is Ryo; short school names
        from tlsvc.paths import DEFAULTS
        g = Glossary(DEFAULTS / "glossary.tsv")
        self.assertEqual(g.exact("忍"), "Shinovi")
        self.assertNotIn("忍", [t.ja for t in g.matches("忍者の忍法")])        # 忍 is a whole-label only
        self.assertEqual(g.exact("繚"), "Ryo")
        self.assertEqual([t.en for t in g.matches("強敵メダル(繚)")], ["Boss Medal", "(Ryo)"])
        self.assertEqual([t.en for t in g.matches("陰スタイルの物攻を30%アップ")], ["Yin Style", "physical attack"])
        self.assertEqual({t.en for t in g.matches("閃光<x1>月閃制服</x1>")}, {"Senko", "Gessen", "Uniform"})
        self.assertEqual({t.en for t in g.matches("閃光<x1>月閃制服</x1>", "story")}, {"Senko", "Gessen"})  # stat: not in prose
        self.assertEqual([t.en for t in g.matches("スパイが忍スパに来た")], ["Shinovi Spa"])  # スパ inside スパイ isn't Spa
        self.assertEqual(g.exact("速度"), "Speed")            # the label wins over the sentence form
        self.assertEqual([t.en for t in g.matches("金銭的価値を有する物")], [])        # 銭 isn't in 金銭
        self.assertEqual({t.en for t in g.matches("銭忍務 上級")}, {"Coin", "Mission"})
        self.assertEqual([t.en for t in g.matches("敵単体に毒を付与")], ["Poison"])
        self.assertEqual([t.en for t in g.matches("忍結界を張る")], ["Shinovi Barrier"])
        self.assertEqual([t.en for t in g.matches("選抜メンバー")], ["Elite"])
        self.assertFalse(any("Shinobi" in t.en for t in g.terms if t.kind != "title"))


class GlossaryRefresh(unittest.TestCase):
    """Machine translations made before a glossary fix are found and redone in the background."""

    def _tm(self, d):
        p = Path(d) / "tm.sqlite"
        tm = TM(p, "en")

        def add(src, tr, status="provisional", version="old", origin="runtime"):
            e = tm.add_source(src, origin, "ref")
            tm.set_translation(e, tr, status, "manual" if status == "locked" else "fake:m", glossary_version=version)
            return e
        ids = {
            "stale": add("強敵メダル(陰)", "Strong Enemy Medal (Dark)"),
            "agrees": add("強敵メダル(陽)", "Strong Enemy Medal (Yang)"),
            "locked": add("体力(陰)", "Stamina (Dark)", status="locked"),
            "in_file": add("物攻(陰)", "P.ATK (Dark)"),
            "current": add("術攻(陰)", "N.ATK (Dark)", version=None),
            "story": add("蛇女の選抜メンバー。", "The snake girls' select members.", origin="story"),
        }
        tm.commit()
        return p, tm, ids

    def test_finds_only_machine_translations_missing_a_term(self):
        from tlsvc import refresh
        with tempfile.TemporaryDirectory() as d:
            g = Path(d) / "g.tsv"
            g.write_text("ja\ten\tkind\n(陰)\t(Yin)\tterm\n(陽)\t(Yang)\tterm\n蛇女\tHebijo\tschool\n選抜\tElite\tterm\n",
                         encoding="utf-8")
            gl = Glossary(g)
            p, tm, ids = self._tm(d)
            tm.con.execute("UPDATE translations SET glossary_version=? WHERE entry_id=?", (gl.version, ids["current"]))
            found = refresh.disagreeing(tm, gl, skip={"物攻(陰)"})
            tm.close()
        self.assertEqual([(f[1], f[2]) for f in found], [("強敵メダル(陰)", "runtime"), ("蛇女の選抜メンバー。", "story")])

    def test_redone_in_the_background_and_sent_to_the_game(self):
        import time
        from tlsvc import live as live_mod, refresh
        with tempfile.TemporaryDirectory() as d:
            g = Path(d) / "g.tsv"
            g.write_text("ja\ten\tkind\n(陰)\t(Yin)\tterm\n蛇女\tHebijo\tschool\n選抜\tElite\tterm\n", encoding="utf-8")
            gl = Glossary(g)
            p, tm, ids = self._tm(d)
            tm.con.execute("UPDATE translations SET glossary_version=? WHERE entry_id=?", (gl.version, ids["current"]))
            tm.commit()
            items = refresh.disagreeing(tm, gl, skip={"物攻(陰)"})
            tm.close()

            class Answers(FakeProvider):
                def translate_masked(self, masked, *a, **k):
                    return {"強敵メダル(陰)": "Strong Enemy Medal (Yin)"}.get(masked, "The snake girls' select members.")
            old = live_mod.TM_PATH, live_mod.SESSIONS, live_mod.GLOSSARY
            live_mod.TM_PATH, live_mod.SESSIONS, live_mod.GLOSSARY = p, Path(d) / "sessions", g
            try:
                replies = []
                lt = live_mod.LiveTranslator(Answers("en", ""), lambda s, t: replies.append((s, t)), lambda *a: None)
                lt.start()
                lt.refresh(items)
                for _ in range(50):
                    if lt.stats["refreshed"] >= 1 and not lt._redo:
                        break
                    time.sleep(0.1)
                time.sleep(0.2)
                lt.stop()
            finally:
                live_mod.TM_PATH, live_mod.SESSIONS, live_mod.GLOSSARY = old
            tm = TM(p, "en")
            try:
                self.assertEqual(replies, [("強敵メダル(陰)", "Strong Enemy Medal (Yin)")])
                self.assertEqual(tm.lookup("強敵メダル(陰)")["glossary_version"], gl.version)
                same = tm.lookup("蛇女の選抜メンバー。")             # same wording again: kept, not retried next time
                self.assertEqual((same["translation"], same["glossary_version"]),
                                 ("The snake girls' select members.", gl.version))
                self.assertEqual(tm.lookup("体力(陰)")["translation"], "Stamina (Dark)")    # locked: never touched
                self.assertEqual(refresh.disagreeing(tm, gl, skip={"物攻(陰)"}), [])
            finally:
                tm.close()


class ShippedFiles(unittest.TestCase):
    def test_unedited_copy_follows_updates_edited_copy_is_kept(self):
        from tlsvc import paths
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "defaults").mkdir()
            default, target = d / "defaults" / "glossary.tsv", d / "user" / "glossary.tsv"
            old_defaults, old_gl, old_val = paths.DEFAULTS, paths.GLOSSARY, paths.VALIDATED
            paths.DEFAULTS, paths.GLOSSARY, paths.VALIDATED = d / "defaults", target, d / "user" / "v.json"
            try:
                default.write_text("v1\n", encoding="utf-8")
                paths._seed()
                self.assertEqual(target.read_text(encoding="utf-8"), "v1\n")          # first run
                default.write_text("v2\n", encoding="utf-8")
                paths._seed()
                self.assertEqual(target.read_text(encoding="utf-8"), "v2\n")          # unedited: updated
                target.write_text("mine\n", encoding="utf-8")
                default.write_text("v3\n", encoding="utf-8")
                paths._seed()
                self.assertEqual(target.read_text(encoding="utf-8"), "mine\n")        # edited: kept
            finally:
                paths.DEFAULTS, paths.GLOSSARY, paths.VALIDATED = old_defaults, old_gl, old_val


class LiveDictionaryOnly(unittest.TestCase):
    def test_records_misses_without_translating(self):
        import time
        from tlsvc import live as live_mod
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "tm.sqlite"
            tm = TM(p, "en")
            e = tm.add_source("閉じる", "sheet", "x")
            tm.set_translation(e, "Close", "locked", "manual")
            tm.close()
            old_path, old_sessions = live_mod.TM_PATH, live_mod.SESSIONS
            live_mod.TM_PATH, live_mod.SESSIONS = p, Path(d) / "sessions"
            try:
                replies = []
                lt = live_mod.LiveTranslator(None, lambda s, t: replies.append((s, t)), lambda *a: None, lang="en")
                lt.start()
                lt.miss("閉じる", "t", "c1")
                lt.miss("新しい文", "t", "c2")
                time.sleep(0.5)
                lt.stop()
            finally:
                live_mod.TM_PATH, live_mod.SESSIONS = old_path, old_sessions
            self.assertEqual(replies, [("閉じる", "Close")])
            self.assertEqual(lt.stats["untranslated"], 1)
            tm = TM(p, "en")
            self.assertEqual(tm.lookup("新しい文")["status"], "new")              # remembered for later
            tm.close()


def _workshop_env(d, ready_pairs=(), own_pairs=(), glossary="ja\ten\tkind\n"):
    """A memory, glossary and translation files in `d` (Path); returns (Workshop, restore)."""
    from tlsvc import packs, workshop
    old = packs.READY, packs.TRANSLATIONS
    packs.READY, packs.TRANSLATIONS = d / "ready", d / "own"
    (d / "g.tsv").write_text(glossary, encoding="utf-8")
    if ready_pairs:
        packs.write(d / "ready" / "ShinobiNexus-translation-en.txt", "en", ready_pairs)
    if own_pairs:
        packs.write(d / "own" / "friend-en.txt", "en", own_pairs)

    def restore():
        packs.READY, packs.TRANSLATIONS = old
    return workshop.Workshop(d / "tm.sqlite", d / "g.tsv", "en"), restore


class Workshop(unittest.TestCase):
    def test_lines_from_memory_and_files_and_what_wins(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            tm = TM(d / "tm.sqlite")
            tm.set_translation(tm.add_source("閉じる", "runtime", "x"), "Shut", "provisional", "fake")
            tm.set_translation(tm.add_source("開く", "runtime", "x"), "Open it", "provisional", "fake")
            tm.add_source("新しい", "story", "Speaker: 紅姫.")
            tm.close()
            ws, restore = _workshop_env(d, ready_pairs=[("閉じる", "Close"), ("戻る", "Back")],
                                        own_pairs=[("開く", "Open")], glossary="ja\ten\tkind\n物防\tP.DEF\tlabel\n")
            try:
                ws.load()
                L = ws.lines
                self.assertEqual((L["閉じる"].text, L["閉じる"].kind, L["閉じる"].memory), ("Close", "machine", "Shut"))
                self.assertEqual((L["戻る"].kind, L["戻る"].origin, L["戻る"].where),
                                 ("machine", "ready", "Ready-made file"))
                self.assertEqual((L["開く"].text, L["開く"].kind, L["開く"].file), ("Open", "file", "friend-en.txt"))
                self.assertEqual((L["新しい"].kind, L["新しい"].where, L["新しい"].ref), ("missing", "Story", "Speaker: 紅姫."))
                self.assertEqual(ws.counts()["missing"], 1)
                # a person's line wins over the ready-made and the player's files, in the game too
                ws.edit("閉じる", "Close window")
                ws.edit("開く", "Open up")
                self.assertEqual((L["閉じる"].text, L["閉じる"].kind), ("Close window", "checked"))
                self.assertEqual((L["開く"].text, L["開く"].kind), ("Open up", "checked"))
                from tlsvc import dictionary
                old = dictionary.TM_PATH, dictionary.GLOSSARY
                dictionary.TM_PATH, dictionary.GLOSSARY = d / "tm.sqlite", d / "g.tsv"
                try:
                    t = dictionary.table("en")
                finally:
                    dictionary.TM_PATH, dictionary.GLOSSARY = old
                self.assertEqual((t["閉じる"], t["開く"], t["戻る"]), ("Close window", "Open up", "Back"))
                # unchecked: the text stays (it still replaces the files) but the model may redo it
                ws.uncheck(["閉じる"])
                self.assertEqual((L["閉じる"].text, L["閉じる"].kind), ("Close window", "redone"))
                # back to the file's line
                ws.forget(["閉じる", "開く"])
                self.assertEqual((L["閉じる"].text, L["閉じる"].kind), ("Close", "machine"))
                self.assertEqual((L["開く"].text, L["開く"].kind), ("Open", "file"))
                with self.assertRaises(ValueError):
                    ws.edit("戻る", "  ")
            finally:
                restore()

    def test_translate_missing_and_redo_never_checked(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            tm = TM(d / "tm.sqlite")
            tm.add_source("新しい文。", "story", "Narration.")
            tm.set_translation(tm.add_source("戻る", "runtime", "x"), "Go back", "locked", "manual")
            tm.close()
            ws, restore = _workshop_env(d, ready_pairs=[("閉じる", "Close"), ("戻る", "Back")])
            try:
                ws.load()
                prov = FakeProvider("en", "Model says hi")
                ok, failed = ws.translate(prov, ["新しい文。", "閉じる", "戻る"])
                self.assertEqual((ok, failed), (2, 0))
                self.assertEqual(len(prov.calls), 2)                       # the checked line wasn't sent
                L = ws.lines
                self.assertEqual((L["新しい文。"].text, L["新しい文。"].kind, L["新しい文。"].memory_status),
                                 ("Model says hi", "machine", "provisional"))
                self.assertEqual((L["閉じる"].text, L["閉じる"].kind), ("Model says hi", "redone"))   # replaces the file
                self.assertEqual((L["戻る"].text, L["戻る"].kind), ("Go back", "checked"))
                ws.load()                                                   # the same after reading it all again
                self.assertEqual((ws.lines["閉じる"].text, ws.lines["閉じる"].kind), ("Model says hi", "redone"))
                ws.edit("新しい文。", "A new sentence.")
                # a newer ready-made file with another line there: it wins over the redone line, not over
                # a person's
                from tlsvc import dictionary, packs
                packs.write(d / "ready" / "ShinobiNexus-translation-en.txt", "en",
                            [("閉じる", "Close (v2)"), ("戻る", "Back"), ("新しい文。", "New sentence (v2).")])
                ws.load()
                L = ws.lines
                self.assertEqual((L["閉じる"].text, L["閉じる"].kind, L["閉じる"].memory),
                                 ("Close (v2)", "machine", "Model says hi"))
                self.assertEqual((L["新しい文。"].text, L["新しい文。"].kind), ("A new sentence.", "checked"))
                old = dictionary.TM_PATH, dictionary.GLOSSARY
                dictionary.TM_PATH, dictionary.GLOSSARY = d / "tm.sqlite", d / "g.tsv"
                try:
                    t = dictionary.table("en")
                finally:
                    dictionary.TM_PATH, dictionary.GLOSSARY = old
                self.assertEqual((t["閉じる"], t["新しい文。"], t["戻る"]), ("Close (v2)", "A new sentence.", "Go back"))
            finally:
                restore()

    def test_import_corrections_machine_and_texts(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            tm = TM(d / "tm.sqlite")
            tm.set_translation(tm.add_source("戻る", "runtime", "x"), "Go back", "locked", "manual")
            tm.close()
            ws, restore = _workshop_env(d, ready_pairs=[("閉じる", "Close"), ("開く", "Open"), ("戻る", "Back")])
            try:
                ws.load()
                pairs = [("閉じる", "Close"),           # the ready-made line (a phone export has those): skipped
                         ("開く", "Open the box"),      # a correction
                         ("戻る", "Return"),            # differs from the player's checked line: kept
                         ("決定", ""),                  # a text without translation: added to translate later
                         ("取消", "Cancel")]
                c = ws.import_pairs(pairs, as_checked=True, name="friend.txt")
                self.assertEqual(c, {"texts": 5, "new_texts": 2, "changed": 2, "same": 1, "kept_checked": 1})
                ws.load()
                L = ws.lines
                self.assertEqual((L["開く"].text, L["開く"].kind), ("Open the box", "checked"))
                self.assertEqual((L["戻る"].text, L["戻る"].kind), ("Go back", "checked"))
                self.assertEqual((L["決定"].kind, L["決定"].where), ("missing", "Imported"))
                self.assertEqual(L["取消"].kind, "checked")
                ws.import_pairs([("取消", "Abort")], as_checked=False, name="machine.txt", replace_checked=True)
                ws.load()
                self.assertEqual((ws.lines["取消"].text, ws.lines["取消"].kind), ("Abort", "redone"))
            finally:
                restore()

    def test_exports_and_filters(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            tm = TM(d / "tm.sqlite")
            tm.set_translation(tm.add_source("蛇女の生徒", "story", "x"), "Snake girl student", "provisional", "fake")
            tm.set_translation(tm.add_source("ニュース本文", "web", "x"), "News text", "provisional", "fake")
            tm.set_translation(tm.add_source("物防", "runtime", "x"), "Physical Defense", "provisional", "fake")
            tm.close()
            gl = "ja\ten\tkind\n蛇女\tHebijo\tterm\n物防\tP.DEF\tlabel\n"
            ws, restore = _workshop_env(d, ready_pairs=[("閉じる", "Close")], glossary=gl)
            try:
                ws.load()
                ws.edit("閉じる", "Close it")
                L = ws.lines
                self.assertEqual(L["物防"].kind, "glossary")
                self.assertEqual(L["蛇女の生徒"].warnings, ["glossary: 蛇女 should be 'Hebijo'"])
                self.assertEqual([ln.source for ln in ws.find(disagree=True)], ["蛇女の生徒"])
                term = next(t for t in ws.gl.terms if t.ja == "蛇女")
                self.assertEqual([ln.source for ln in ws.find(term=term)], ["蛇女の生徒"])
                label = next(t for t in ws.gl.terms if t.ja == "物防")
                self.assertEqual([ln.source for ln in ws.find(term=label)], ["物防"])
                self.assertEqual([ln.source for ln in ws.find(text="close it")], ["閉じる"])
                # the phone has the ready-made file and the glossary: only the rest, and no news pages
                self.assertEqual(ws.for_phone(), [("蛇女の生徒", "Snake girl student"), ("閉じる", "Close it")])
                self.assertEqual(ws.corrections(), [("閉じる", "Close it")])
                self.assertNotIn("ニュース本文", dict(ws.full()))
            finally:
                restore()

    def test_no_double_space_around_tags(self):
        from tlsvc.protect import tidy_spaces
        self.assertEqual(tidy_spaces('A Mission to obtain the <style="OR_01">Anvil </style> for weapon mastery'),
                         'A Mission to obtain the <style="OR_01">Anvil</style> for weapon mastery')
        self.assertEqual(tidy_spaces('Increase by <style="OR_01">{0}% </style>'), 'Increase by <style="OR_01">{0}%</style>')
        self.assertEqual(tidy_spaces('Get the <style="OR_01"> Anvil</style>!'), 'Get the <style="OR_01">Anvil</style>!')
        for kept in ('Use <sprite=3> x5', 'line <br> next', 'Anvil </style>for', 'plain  text', 'Close'):
            self.assertEqual(tidy_spaces(kept), kept)

    def test_highlights_go_back_on_their_numbers(self):
        from tlsvc.protect import fix_highlights, polish
        src = '敵単体に<style="OR_01">{0}%</style>ダメージ'
        self.assertEqual(fix_highlights(src, 'Deals <style="OR_01">% {0} damage to a single enemy</style>'),
                         'Deals % <style="OR_01">{0}</style> damage to a single enemy')
        self.assertEqual(fix_highlights(src, 'Deals <style="OR_01">{0}% damage to a single enemy</style>'),
                         'Deals <style="OR_01">{0}%</style> damage to a single enemy')
        src = '閃スタイルの忍気を<style="OR_01">{0}％</style>アップ'
        self.assertEqual(fix_highlights(src, 'Increases <style="OR_01">{0}% of Flash Style Shinovi Energy by</style>'),
                         'Increases <style="OR_01">{0}%</style> of Flash Style Shinovi Energy by')
        # two numbers and a status word in another colour
        src = ('敵全体に<style="OR_01">{0}%</style>ダメージ<br>さらに中確率で<style="RD_01">毒</style>'
               '(<style="OR_01">{1}</style>ターン)を付与')
        bad = ('Deals <style="OR_01">{0}% damage to all enemies.\nAdditionally, has a chance to inflict</style> '
               '<style="RD_01">poison</style> (for <style="OR_01">{1}</style> turns).')
        self.assertEqual(fix_highlights(src, bad),
                         'Deals <style="OR_01">{0}%</style> damage to all enemies.\nAdditionally, has a chance to '
                         'inflict <style="RD_01">poison</style> (for <style="OR_01">{1}</style> turns).')
        good = 'Deals <style="OR_01">{0}%</style> damage'
        self.assertEqual(fix_highlights('敵全体に<style="OR_01">{0}%</style>ダメージ', good), good)
        # words highlighted in the same colour: left alone
        src = '<style="OR_01">有償忍魂 ×{0}</style>で'
        self.assertEqual(fix_highlights(src, 'with <style="OR_01">Paid Shinovi Soul ×{0}</style>'),
                         'with <style="OR_01">Paid Shinovi Soul ×{0}</style>')
        self.assertEqual(polish('閃スタイルの物攻を<style="OR_01">{0}％</style>アップ',
                                'Increases <style="OR_01">Physical Attack by {0}% </style>'),
                         'Increases Physical Attack by <style="OR_01">{0}%</style>')

    def test_no_space_around_line_breaks(self):
        from tlsvc.protect import polish
        self.assertEqual(polish("……もういいですか？<br>集中したいので。", "...Are you done? <br> I want to focus."),
                         "...Are you done?<br>I want to focus.")
        self.assertEqual(polish("行くぞ\n早く", "Let's go \n hurry"), "Let's go\nhurry")
        self.assertEqual(polish("……！　さすが先生ですね！", "... ! As expected of Sensei!"), "...! As expected of Sensei!")
        self.assertEqual(polish("……あ、せ、先生……。<br>ど、ども……。", "...Ah, S-Sensei... .<br>H-hello..."),
                         "...Ah, S-Sensei...<br>H-hello...")
        # the Japanese indents after its break: kept
        self.assertEqual(polish("一行目<br>　二行目", "Line one<br> line two"), "Line one<br> line two")
        self.assertEqual(polish("待って……", "Wait... ... no"), "Wait... ... no")

    def test_hand_edits_keep_placeholders(self):
        from tlsvc.workshop import edit_problems
        src = '陰スタイルの物攻を<style="OR_01">{0}％</style>アップ'
        self.assertEqual(edit_problems(src, 'Yin Style P.ATK <style="OR_01">+{0}%</style>'), ([], []))
        errors, _ = edit_problems(src, 'Yin Style P.ATK <style="OR_01">+30%</style>')
        self.assertEqual(errors, ["missing {0} (the game puts a number or name there)"])
        errors, warnings = edit_problems(src, "Yin Style P.ATK +{0}%")
        self.assertEqual((errors, warnings), ([], ['formatting missing: </style> <style="or_01">']))
        self.assertEqual(edit_problems("{player}、おはよう<br>今日も", "Morning, {player}.<br>Today too"), ([], []))
        self.assertEqual(edit_problems("{player}、おはよう", "Morning, {name}.")[0],
                         ["missing {player} (the game puts a number or name there)", "not in the Japanese: {name}"])

    def test_names_are_not_verbs_or_inside_words(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "g.tsv"
            p.write_text("ja\ten\tkind\n響\tHibiki\tname\n祈\tInori\tname\nサラ\tSara\tname\n"
                         "体力\tHP\tstat\n先生\tSensei\tterm\n校長先生\tPrincipal\tterm\n", encoding="utf-8")
            g = Glossary(p)
        names = lambda s, o=None: [t.en for t in g.matches(s, o)]  # noqa: E731
        self.assertEqual(names("昨日の怪我がまだ響いているな"), [])               # "still hurting"
        self.assertEqual(names("明日に響くからな"), [])
        self.assertEqual(names("そこが響くんですよねー"), [])                     # the verb, not 響くん
        self.assertEqual(names("みんなの無事を祈りますね"), [])                   # "I'll pray"
        self.assertEqual(names("ボクの髪ってそんなにサラサラしてるのかな"), [])     # "silky"
        self.assertEqual(names("響は強い"), ["Hibiki"])
        self.assertEqual(names("響くん、待って"), ["Hibiki"])
        self.assertEqual(names("祈ちゃんと一緒"), ["Inori"])
        self.assertEqual(names("サラと話す"), ["Sara"])
        self.assertEqual(names("体力測定があった", "story"), [])                 # dialogue: not the stat
        self.assertEqual(names("自身の体力が50%以下", "runtime"), ["HP"])
        self.assertEqual(names("校長先生が顧問！？", "story"), ["Principal"])

    def test_portuguese_plurals_use_the_term(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "g.tsv"
            p.write_text("ja\ten\tkind\tnote\tsource\tpt-BR\n忍務\tMission\tterm\t\t\tMissão\n"
                         "忍魂\tShinovi Soul\tterm\t\t\tAlma Shinovi\n", encoding="utf-8")
            g = Glossary(p)
        t = g.matches("忍魂で忍務")
        self.assertEqual(Glossary.check("Use Almas Shinovi nas Missões", t, "pt-BR"), [])
        self.assertEqual(Glossary.check("Use 忍魂 nas Missões", t, "pt-BR"), ["glossary: 忍魂 should be 'Alma Shinovi'"])
        self.assertEqual(Glossary.check("Shinovi Souls for Missions", t, "en"), [])

    def test_one_retry_when_a_term_is_missing(self):
        from tlsvc import pipeline

        class Model(FakeProvider):
            def translate_masked(self, masked, origin, ref, terms, max_tokens=512, temperature=None, reminder=None,
                                 source=None):
                self.calls.append(reminder)
                return "Let's do our best with our Missions." if reminder and "忍務 = Mission" in reminder \
                    else "Let's do our best with our 忍務."
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "g.tsv"
            p.write_text("ja\ten\tkind\n忍務\tMission\tterm\n", encoding="utf-8")
            gl = Glossary(p)
            m = Model("en", "")
            text, checks = pipeline.translate(m, gl, "勉強も忍務もがんばりましょう。", "home", "")
            self.assertEqual((text, checks["warnings"], checks["attempts"]), ("Let's do our best with our Missions.", [], 2))

            class Plain(Model):
                follows_glossary = False
            m = Plain("en", "")
            text, checks = pipeline.translate(m, gl, "勉強も忍務もがんばりましょう。", "home", "")
            self.assertEqual((len(m.calls), checks["warnings"]), (1, ["glossary: 忍務 should be 'Mission'"]))

    def test_file_only_dialogue_is_not_held_to_stat_terms(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            TM(d / "tm.sqlite").close()
            ws, restore = _workshop_env(d, ready_pairs=[("午前中、うちのクラスで<br>体力測定があったんですけど……。",
                                                         "This morning, we had a physical fitness test in my class..."),
                                                        ("体力上昇", "Stamina up")],
                                        glossary="ja\ten\tkind\n体力\tHP\tstat\n")
            try:
                ws.load()
                self.assertEqual([ln.source for ln in ws.find(disagree=True)], ["体力上昇"])   # a label, not dialogue
            finally:
                restore()

    def test_sections_in_reading_order(self):
        """Lines carry the ready-made file's headings and order; own files' lines it doesn't have
        follow, then lines no file has (by where they were found). Exports keep the grouping."""
        from tlsvc import packs, workshop
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            tm = TM(d / "tm.sqlite")
            tm.add_source("新しい台詞。", "story", "Speaker: 紅姫.")
            tm.close()
            ws, restore = _workshop_env(d)
            try:
                packs.write(d / "ready" / "ShinobiNexus-translation-en.txt", "en",
                            [("閉じる", "Close"), ("おはよう。", "Morning."), ("今日は晴れ。", "Sunny today.")],
                            sections=[("Main story · Episode 1", ["今日は晴れ。", "おはよう。"]), ("Menus · Common", ["閉じる"])])
                packs.write(d / "own" / "friend-en.txt", "en", [("開く", "Open"), ("閉じる", "Shut")])
                ws.load()
                order = [ln.source for ln in sorted(ws.lines.values(), key=lambda ln: ln.order)]
                self.assertEqual(order, ["今日は晴れ。", "おはよう。", "閉じる", "開く", "新しい台詞。"])
                self.assertEqual(ws.sections(), ["Main story · Episode 1", "Menus · Common", "From friend-en.txt",
                                                 "Not in the ready-made file · Story"])
                self.assertEqual(ws.lines["閉じる"].section, "Menus · Common")      # the own file's line, the ready heading
                found = sorted(ws.find(section="Main story · Episode 1"), key=lambda ln: ln.order)
                self.assertEqual([ln.source for ln in found], ["今日は晴れ。", "おはよう。"])
                pairs = sorted([("閉じる", "Shut"), ("おはよう。", "Morning!"), ("未知", "?")])
                self.assertEqual(ws.grouped(pairs), [("Main story · Episode 1", ["おはよう。"]), ("Menus · Common", ["閉じる"])])
                # an older ready-made file without headings: a file of one's own with them gives the sections
                packs.write(d / "ready" / "ShinobiNexus-translation-en.txt", "en",
                            [("閉じる", "Close"), ("おはよう。", "Morning."), ("今日は晴れ。", "Sunny today.")])
                packs.write(d / "own" / "friend-en.txt", "en", [("おはよう。", "Hi."), ("今日は晴れ。", "Sunny.")],
                            sections=[("Story · Episode 1", ["今日は晴れ。", "おはよう。"])])
                ws.load()
                order = [(ln.source, ln.section) for ln in sorted(ws.lines.values(), key=lambda ln: ln.order)]
                self.assertEqual(order, [("今日は晴れ。", "Story · Episode 1"), ("おはよう。", "Story · Episode 1"),
                                         ("閉じる", "Ready-made file"), ("新しい台詞。", "Not in the ready-made file · Story")])
            finally:
                restore()

    def test_read_pairs_keeps_lines_without_translation(self):
        from tlsvc import workshop
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "ShinobiNexus-untranslated-pt-BR.txt"
            p.write_text("// title: Lines still in Japanese\n決定=\n閉じる=Fechar\n// note\n", encoding="utf-8")
            self.assertEqual(workshop.read_pairs(p), ("pt-BR", "Lines still in Japanese",
                                                      [("決定", ""), ("閉じる", "Fechar")]))


class HookNativeCode(unittest.TestCase):
    def test_ownership_table_survives_full_rows(self):
        """The hook's C code (CModule) in a throwaway process: more components than a row holds
        must replace entries, not fault (a CModule's static variables are read-only on Windows:
        'victim++' faulted and switched translation off after a few minutes of play)."""
        import re
        import subprocess
        import time
        try:
            import frida
        except ImportError:
            self.skipTest("frida not installed")
        hook = (Path(__file__).resolve().parent / "tlsvc" / "agent" / "hook.js").read_text(encoding="utf-8")
        slots = int(re.search(r"const OWN_SLOTS = (\d+);", hook).group(1))
        src = re.search(r"const OWN_C = `(.*?)`;", hook, re.S).group(1).replace("${OWN_SLOTS}", str(slots))
        js = """
        const table = Memory.alloc(%d * 3 * Process.pointerSize);
        const flags = { active: Memory.alloc(4), passthrough: Memory.alloc(4), victim: Memory.alloc(4) };
        flags.active.writeS32(1);
        const cm = new CModule(%s, { table: table, active: flags.active, passthrough: flags.passthrough,
                                     victim: flags.victim });
        const own = new NativeFunction(cm.sntl_own, 'void', ['pointer', 'pointer', 'pointer']);
        let error = null;
        try {
          // 20 components in the same row (8 ways): 12 replacements
          for (let i = 0; i < 20; i++) own(ptr(0x1000 + i * %d * 16), ptr(0x10 + i), ptr(0x20 + i));
        } catch (e) { error = String(e); }
        send({ error: error, victim: flags.victim.readU32(), last: table.add(0).readPointer().toString() });
        """ % (slots, json_quote(src), slots)
        target = subprocess.Popen(["ping", "-n", "20", "127.0.0.1"], stdout=subprocess.DEVNULL)
        try:
            time.sleep(0.3)
            session = frida.attach(target.pid)
            got = []
            script = session.create_script(js)
            script.on("message", lambda m, d: got.append(m.get("payload", m)))
            script.load()
            for _ in range(50):
                if got:
                    break
                time.sleep(0.05)
            script.unload()
            session.detach()
        finally:
            target.kill()
            target.wait()
        self.assertEqual(got[0]["error"], None)
        self.assertEqual(got[0]["victim"], 12)


def json_quote(s):
    import json
    return json.dumps(s)


def _bundle(objects):
    """A minimal Unity asset bundle (UnityFS, LZ4) holding one serialized file (format 22) with these
    objects: (class_id, [(field type, field name)], [field values]); fields are strings or ints."""
    import struct
    import lz4.block

    strings, offsets = bytearray(), {}

    def s(name):
        if name not in offsets:
            offsets[name] = len(strings)
            strings.extend(name.encode() + b"\0")
        return offsets[name]

    def blob(nodes):
        body = b"".join(struct.pack("<HBBIIiiiQ", 1, lvl, 0, s(t), s(n), -1, i, meta, 0)
                        for i, (lvl, t, n, meta) in enumerate(nodes))
        return struct.pack("<ii", len(nodes), len(strings)) + body + bytes(strings)

    types, datas = [], []
    for class_id, fields, values in objects:
        strings.clear()
        offsets.clear()
        nodes = [(0, "Obj", "Base", 0)]
        data = bytearray()
        for (ft, fn), v in zip(fields, values):
            if ft == "string":
                nodes += [(1, "string", fn, 0x4000), (2, "Array", "Array", 0x4000), (3, "int", "size", 0),
                          (3, "char", "data", 0)]
                b = v.encode() if isinstance(v, str) else v
                data += struct.pack("<i", len(b)) + b + b"\0" * (-len(b) % 4)
            else:
                nodes.append((1, "int", fn, 0))
                data += struct.pack("<i", v)
        t = struct.pack("<i?h", class_id, False, -1) + (b"\0" * 16 if class_id == 114 else b"") + b"\0" * 16
        types.append(t + blob(nodes) + struct.pack("<i", 0))
        datas.append(bytes(data))
    meta = b"6000.3.23f1\0" + struct.pack("<i?i", 19, True, len(types)) + b"".join(types)
    meta += struct.pack("<i", len(datas))
    head_len = 48
    entries, start = b"", 0
    for i, data in enumerate(datas):
        entries += b"\0" * (-(head_len + len(meta) + len(entries)) % 4)
        entries += struct.pack("<qqIi", i + 1, start, len(data), i)
        start += len(data) + (-len(data) % 8)
    meta += entries + struct.pack("<iii", 0, 0, 0) + b"\0"
    data_offset = head_len + len(meta)
    data_offset += -data_offset % 16
    body = b"".join(d + b"\0" * (-len(d) % 8) for d in datas)
    sf = bytearray(struct.pack(">iiii", 0, 0, 22, 0) + b"\0\0\0\0" + struct.pack(">Iqqq", len(meta), 0, data_offset, 0))
    sf += meta + b"\0" * (data_offset - head_len - len(meta)) + body
    struct.pack_into(">q", sf, 24, len(sf))
    raw = bytes(sf)
    comp = lz4.block.compress(raw, store_size=False)
    info = bytes(16) + struct.pack(">i", 1) + struct.pack(">IIH", len(raw), len(comp), 2)
    info += struct.pack(">i", 1) + struct.pack(">qqI", 0, len(raw), 4) + b"CAB-test\0"
    cinfo = lz4.block.compress(info, store_size=False)
    head = bytearray(b"UnityFS\0" + struct.pack(">I", 8) + b"5.x.x\0" + b"6000.3.23f1\0")
    size_at = len(head)
    head += struct.pack(">qIII", 0, len(cinfo), len(info), 0x200 | 2)
    head += b"\0" * (-len(head) % 16)
    head += cinfo
    head += b"\0" * (-len(head) % 16)
    out = bytearray(head + comp)
    struct.pack_into(">q", out, size_at, len(out))
    return bytes(out)


class GameFiles(unittest.TestCase):
    def test_reads_text_from_a_bundle(self):
        import msgpack
        from tlsvc import unity
        sheet = msgpack.packb({"Close": "閉じる", "Open": "開く", "Id": "abc"})
        data = _bundle([
            (49, [("string", "m_Name"), ("string", "m_Script")], ["Common", sheet]),
            (114, [("string", "m_Name"), ("int", "m_Enabled"), ("string", "m_text")], ["Label", 1, "決定する"]),
            (28, [("int", "m_Width")], [4]),                        # a texture: never read
        ])
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.bundle"
            p.write_bytes(data)
            notes = {}
            recs = unity.bundle_texts(p, notes)
            (Path(d) / "junk.bundle").write_bytes(b"not a bundle at all")
            self.assertEqual(unity.bundle_texts(Path(d) / "junk.bundle", notes), [])
        self.assertEqual(recs, [
            {"kind": "sheet", "asset": "Common", "key": "Close", "text": "閉じる"},
            {"kind": "sheet", "asset": "Common", "key": "Open", "text": "開く"},
            {"kind": "mono", "asset": "Label", "path": "m_text", "text": "決定する"}])
        self.assertEqual(notes, {"not a UnityFS bundle": 1})

    def test_collect_story_context_and_kinds(self):
        from tlsvc import gametext
        gl = Glossary(Path(tempfile.gettempdir()) / "no-such-glossary.tsv")
        recs = [
            {"kind": "mono", "asset": "Text_ADV_001", "path": "_text[0].name", "text": "紅姫"},
            {"kind": "mono", "asset": "Text_ADV_001", "path": "_text[0].message", "text": "おはよう。"},
            {"kind": "mono", "asset": "Text_ADV_001", "path": "_text[1].message", "text": "今日は晴れ。"},
            {"kind": "mono", "asset": "Text_ADV_TEST", "path": "_text[0].message", "text": "テスト"},
            {"kind": "mono", "asset": "Home", "path": "rows[3].message", "text": "先生！"},
            {"kind": "mono", "asset": "Q", "path": "_message1", "text": "はい"},
            {"kind": "sheet", "asset": "Common", "key": "Close", "text": "閉じる", "local": True},
            {"kind": "mono", "asset": "Btn", "path": "m_text", "text": "決定", "local": True},
            {"kind": "mono", "asset": "X", "path": "FacialDataMap.m_Keys[0]", "text": "笑顔"},
        ]
        items = gametext.collect(recs, gl)
        by = {i["text"]: (i["origin"], i["ref"]) for i in items}
        self.assertEqual(by["紅姫"], ("speaker", ""))
        self.assertEqual(by["閉じる"], ("sheet", "Common/Close"))
        self.assertEqual(by["決定"][0], "prefab")
        self.assertEqual(by["先生！"][0], "home")
        self.assertEqual(by["はい"][0], "choice")
        self.assertEqual(by["おはよう。"], ("story", "Speaker: 紅姫."))
        self.assertTrue(by["今日は晴れ。"][1].startswith("Narration. For context only") and "おはよう。" in by["今日は晴れ。"][1])
        self.assertNotIn("テスト", by)                                    # test scenes
        self.assertNotIn("笑顔", by)                                      # identifiers, not display text
        # master data: one entry per number pattern, with what the field is
        items = gametext.collect(recs + [
            {"kind": "master", "asset": "mission_mst", "path": "description", "text": "ランクを10まで上げよう",
             "ref": "a mission"},
            {"kind": "master", "asset": "mission_mst", "path": "description", "text": "ランクを15まで上げよう",
             "ref": "a mission"}], gl)
        master = [(i["text"], i["origin"], i["ref"]) for i in items if i["origin"] == "master"]
        self.assertEqual(master, [("ランクを{0}まで上げよう", "master", "a mission")])

    def test_sections_in_reading_order(self):
        """Story episodes in the game's order (main story, character stories, extra), each scene's lines
        by number and its choices after them, then home lines per character, names, menus, labels and
        the game data by kind; headings from the game's titles when given."""
        from tlsvc import gametext
        gl = Glossary(Path(tempfile.gettempdir()) / "no-such-glossary.tsv")
        line = lambda scene, i, text, c="c1": {"kind": "mono", "asset": scene, "path": f"_text[{i}].message",  # noqa: E731
                                               "text": text, "container": c}
        recs = [
            {"kind": "master", "asset": "skill_mst", "path": "name", "text": "居合斬り", "ref": ""},
            {"kind": "master", "asset": "item_mst", "path": "name", "text": "回復薬", "ref": ""},
            {"kind": "master", "asset": "skill_level_mst", "path": "description", "text": "敵単体に攻撃", "ref": ""},
            {"kind": "master", "asset": "zzz_mst", "path": "name", "text": "謎", "ref": ""},
            {"kind": "mono", "asset": "Q", "path": "_message1", "text": "外を見る", "container": "c2"},
            line("Text_ADV_CH_001001_01", 0, "紅姫の話。", "c9"),
            line("Text_ADV_MS_010101_01", 1, "二行目。", "c2"),
            line("Text_ADV_MS_010101_01", 0, "一行目。", "c2"),
            line("Text_ADV_MS_010000_01", 0, "序章です。", "c3"),
            line("Text_ADV_SC_HEBIJO_1_1", 0, "仮の場面。", "c4"),
            line("Text_ADV_EX_001001_01", 0, "おまけ。", "c5"),
            {"kind": "mono", "asset": "1002_Interaction", "path": "rows[1].message", "text": "二番目。"},
            {"kind": "mono", "asset": "1001_Interaction", "path": "rows[0].message", "text": "先生！"},
            {"kind": "mono", "asset": "Text_ADV_MS_010000_01", "path": "_text[0].name", "text": "紅姫", "container": "c3"},
            {"kind": "sheet", "asset": "Present", "key": "k", "text": "件", "local": True},
            {"kind": "sheet", "asset": "Common", "key": "Close", "text": "閉じる", "local": True},
            {"kind": "mono", "asset": "Btn", "path": "m_text", "text": "決定", "local": True},
        ]
        items = gametext.collect(recs, gl)
        got = [(h, [i["text"] for i in lines]) for h, lines in gametext.sections(items)]
        self.assertEqual(got, [
            ("Main story · MS_010000_01", ["序章です。"]),
            ("Main story · MS_010101_01", ["一行目。", "二行目。", "外を見る"]),
            ("Character story · CH_001001_01", ["紅姫の話。"]),
            ("Extra story · EX_001001_01", ["おまけ。"]),
            ("Other scenes · SC_HEBIJO_1_1", ["仮の場面。"]),
            ("Home screen lines · 1001", ["先生！"]),
            ("Home screen lines · 1002", ["二番目。"]),
            ("Names (who speaks)", ["紅姫"]),
            ("Menus · Common", ["閉じる"]),
            ("Menus · Present", ["件"]),
            ("Screen labels", ["決定"]),
            ("Game data · skills", ["居合斬り", "敵単体に攻撃"]),         # the skill's name before its levels
            ("Game data · items", ["回復薬"]),
            ("Game data · other", ["謎"])])
        # the origins (what kind of text, for the model) don't change with the grouping
        self.assertEqual({i["text"]: i["origin"] for i in items}["外を見る"], "choice")
        titles = {"scene:Text_ADV_MS_010101_01": ("História principal · Capítulo 1, Episódio 1: Novato", (0, 1, 1, 1, "")),
                  "scene:Text_ADV_MS_010000_01": ("História principal · Prólogo", (0, 1, 2, 1, ""))}
        got = [h for h, _ in gametext.sections(items, "pt-BR", titles)]
        self.assertEqual(got[:3], ["História principal · Capítulo 1, Episódio 1: Novato", "História principal · Prólogo",
                                   "História de personagem · CH_001001_01"])
        self.assertEqual(got[-1], "Dados do jogo · outros")


class PhoneAdb(unittest.TestCase):
    def test_picks_the_device_with_the_app_and_copies_into_its_folder(self):
        from tlsvc import phone
        calls = []

        def run(args, timeout):
            calls.append(args)
            if args[:1] == ["devices"]:
                connected = any(a[:1] == ["connect"] for a in calls)
                return 0, "List of devices attached\n" + ("emulator-5554 device product:x model:Pixel_9 device:x\n"
                                                          "127.0.0.1:16384 device model:MuMu\n" if connected else ""), ""
            if "pm" in args:
                return (0, "package:/data/app/x/base.apk\n", "") if args[1] == "127.0.0.1:16384" else (1, "", "")
            return 0, "", ""
        adb = phone.Adb("adb.exe", runner=run)
        self.assertEqual(adb.pick(), ("127.0.0.1:16384", "MuMu"))
        self.assertIn(["connect", "127.0.0.1:16384"], calls)                   # emulators connected when none listed
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.txt"
            f.write_text("a=b\n", encoding="utf-8")
            where = adb.push_file("127.0.0.1:16384", f, "pc workshop/en")
        self.assertEqual(where, f"{phone.FILES}/own/pc workshop_en.txt")
        self.assertEqual(calls[-1], ["-s", "127.0.0.1:16384", "push", str(f), where])

    def test_no_device_or_no_app(self):
        from tlsvc import phone
        adb = phone.Adb("adb.exe", runner=lambda args, t: (0, "List of devices attached\n", ""))
        with self.assertRaises(phone.PhoneError):
            adb.pick()
        adb = phone.Adb("adb.exe", runner=lambda args, t: (0, "List of devices attached\nX device model:P\n", "")
                        if args[0] == "devices" else (1, "", ""))
        with self.assertRaisesRegex(phone.PhoneError, "isn't installed on P"):
            adb.pick()


class Publish(unittest.TestCase):
    def test_index_keeps_other_languages_and_upload_order(self):
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from tlsvc import publish, ready
        log = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj=None):
                body = json.dumps(obj).encode() if obj is not None else b""
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                log.append(("GET", self.path))
                self._send(404, {"message": "Not Found"})

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(n)
                log.append(("POST", self.path.split("?")[0], self.path.split("name=")[-1]))
                if self.path.endswith("/releases"):
                    log.append(("release", json.loads(body)["make_latest"]))
                    self._send(201, {"id": 7, "assets": [], "html_url": "https://example/rel"})
                else:
                    self._send(201, {"name": self.path.split("name=")[-1], "size": len(body)})

        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as d:
                path = publish.write_file(Path(d), "en", [("閉じる", "Close"), ("開く", "Open")], "Full English")
                current = ready.parse_index({"format": 1, "files": [
                    {"language": "pt-BR", "file": "ShinobiNexus-translation-pt-BR.txt", "size": 10, "sha256": "a" * 64},
                    {"language": "en", "file": "ShinobiNexus-translation-en.txt", "size": 5, "sha256": "b" * 64}]})
                index = publish.merged_index(current, path, "Full English", "note")
                self.assertEqual([(f["language"], f["lines"]) for f in index["files"]], [("en", 2), ("pt-BR", 0)])
                url = f"http://127.0.0.1:{srv.server_port}"
                out = publish.upload("me/repo", [path], index, "tok", api=url, uploads=url, log=lambda m: None)
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(out, "https://example/rel")
        self.assertEqual(log, [("GET", "/repos/me/repo/releases/tags/translations"),
                               ("POST", "/repos/me/repo/releases", "/repos/me/repo/releases"), ("release", "false"),
                               ("POST", "/repos/me/repo/releases/7/assets", "ShinobiNexus-translation-en.txt"),
                               ("POST", "/repos/me/repo/releases/7/assets", "index.json")])


class FrameRateSetting(unittest.TestCase):
    """The frame rate choice: the game's own 30, a cap (60/120/165), the monitor's refresh rate (VSync),
    unlimited. The 1.6.0 "fps60" tick and the 1.6.1 "fps_monitor" tick carry over to it."""

    def test_old_settings_carry_over(self):
        import json
        from tlsvc import launcher
        with tempfile.TemporaryDirectory() as d:
            old = launcher.SETTINGS
            launcher.SETTINGS = Path(d) / "settings.json"
            try:
                self.assertEqual(launcher.load_settings()["fps_limit"], 0)            # no file yet: the game's own
                for saved, want in (({"fps60": True}, "monitor"), ({"fps60": False}, 0),
                                    ({"fps60": True, "fps_monitor": False}, 0),       # the later tick wins
                                    ({"fps_monitor": True}, "monitor"), ({"fps_monitor": False}, 0),
                                    ({"fps_monitor": True, "fps_limit": 120}, 120)):  # the new setting wins
                    launcher.SETTINGS.write_text(json.dumps(saved), encoding="utf-8")
                    s = launcher.load_settings()
                    self.assertEqual(s["fps_limit"], want, saved)
                    self.assertNotIn("fps60", s)
                    self.assertNotIn("fps_monitor", s)
            finally:
                launcher.SETTINGS = old

    def test_what_the_hook_gets(self):
        from types import SimpleNamespace
        from tlsvc.launcher import Controller
        sent = []
        hook = SimpleNamespace(post=sent.append)
        limits = (0, 60, 120, 165, "monitor", "unlimited")
        for limit in limits:
            Controller.apply_fps(SimpleNamespace(settings={"fps_limit": limit}, live_hook=hook))
        self.assertEqual(sent, [{"type": "fps", "target": t} for t in limits])


if __name__ == "__main__":
    unittest.main(verbosity=1)
