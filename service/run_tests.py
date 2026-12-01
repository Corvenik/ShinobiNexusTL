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

            def apply(self, item_id, translation):
                Page.applied[item_id] = translation

        with tempfile.TemporaryDirectory() as d:
            old_tm, old_packs, old_ready = webview.TM_PATH, packs.TRANSLATIONS, packs.READY
            webview.TM_PATH, packs.TRANSLATIONS, packs.READY = Path(d) / "tm.sqlite", Path(d) / "translations", Path(d) / "ready"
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
            text, checks = pipeline.translate(Drops(), Glossary(g), "ああ？<br>おちょくってんのか？", "story", "")
        self.assertEqual(text, "Huh?\nAre you mocking me?")
        self.assertIn("<br> markers became line breaks", checks["warnings"])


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


if __name__ == "__main__":
    unittest.main(verbosity=1)
