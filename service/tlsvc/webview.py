"""Translate the game's in-game web pages (news, gacha rates, terms) inside its own browser.

The game shows those pages in Microsoft WebView2 (an embedded Edge). The app switches on WebView2's
standard remote-debugging port for the game's browser only (a random port on 127.0.0.1, so only
programs on this PC can connect, and only while the game runs), and uses the DevTools protocol to add
a small script to every page. The script hides the page for a moment, sends each paragraph's text
(its links and formatting turned into markers) to the app, and swaps in the translations as they
arrive. Translations come from the same dictionary, translation files, glossary and engine as the
game text, and new ones are saved, so a notice is translated only once.
"""
import json
import threading
import time
import urllib.request

from . import packs, pipeline
from .db import RANK, TM
from .glossary import Glossary
from .paths import GLOSSARY, TM_PATH

ENV = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
BINDING = "__sntlTranslate"
MAX_HIDE_MS = 1500


def browser_args(port: int) -> str:
    return f"--remote-debugging-port={port}"


# The page script. Paragraph = lowest non-inline element around a Japanese text node. Its template
# replaces inline elements with <xN>...</xN> and anything kept as-is (line breaks, images, nested
# blocks) with <xN/>; translations are rebuilt into the same element, reusing the original nodes.
SCRIPT = r"""
(() => {
  if (window.__sntl || typeof window.%(binding)s !== 'function') return;
  const JP = /[぀-ヿ㐀-鿿ｦ-ﾟ]/;
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEXTAREA', 'TITLE', 'CODE', 'PRE', 'SVG', 'IFRAME', 'SELECT']);
  const state = { units: new Map(), next: 1, pending: 0, revealed: false };
  window.__sntl = state;
  const hide = document.createElement('style');
  hide.textContent = 'html{visibility:hidden!important}';
  const attach = () => { const root = document.head || document.documentElement; if (root) root.appendChild(hide); return !!root; };
  if (!attach()) { const mo = new MutationObserver(() => { if (state.revealed || attach()) mo.disconnect(); });
                   mo.observe(document, { childList: true, subtree: true }); }
  const reveal = () => { if (!state.revealed) { state.revealed = true; hide.remove(); } };
  setTimeout(reveal, %(max_hide)d);
  const inline = el => { const d = getComputedStyle(el).display; return d === 'inline' || d === 'contents'; };
  const unitOf = node => {
    let el = node.parentElement;
    while (el && el !== document.body && inline(el)) el = el.parentElement;
    return el;
  };
  const esc = s => s.replace(/\s+/g, ' ').replace(/[<>]/g, c => c === '<' ? '＜' : '＞');
  const unesc = s => s.replace(/[＜＞]/g, c => c === '＜' ? '<' : '>');
  function template(unit) {
    const parts = [], nodes = [];
    (function walk(n) {
      for (const c of n.childNodes) {
        if (c.nodeType === 3) { parts.push(esc(c.nodeValue)); continue; }
        if (c.nodeType !== 1) continue;
        nodes.push(c);
        const k = nodes.length;
        if (SKIP.has(c.tagName) || c.tagName === 'BR' || c.tagName === 'IMG' || !c.childNodes.length || !inline(c)) {
          parts.push('<x' + k + '/>');
        } else {
          parts.push('<x' + k + '>'); walk(c); parts.push('</x' + k + '>');
        }
      }
    })(unit);
    return { text: parts.join('').trim(), nodes };
  }
  function rebuild(unit, translated, nodes) {
    const re = /<(\/?)x(\d+)(\/?)>/g, frag = document.createDocumentFragment(), stack = [frag];
    let last = 0, m;
    const text = s => { if (s) stack[stack.length - 1].appendChild(document.createTextNode(unesc(s))); };
    while ((m = re.exec(translated))) {
      text(translated.slice(last, m.index));
      last = re.lastIndex;
      const orig = nodes[+m[2] - 1];
      if (!orig) throw new Error('marker');
      if (m[3]) stack[stack.length - 1].appendChild(orig);
      else if (!m[1]) { const el = orig.cloneNode(false); stack[stack.length - 1].appendChild(el); stack.push(el); }
      else { if (stack.length < 2) throw new Error('close'); stack.pop(); }
    }
    text(translated.slice(last));
    if (stack.length !== 1) throw new Error('open');
    unit.replaceChildren(frag);
  }
  function scan() {
    if (!document.body) return;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const found = [];
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (!JP.test(n.nodeValue) || !n.parentElement || n.parentElement.closest('script,style,noscript,textarea,title')) continue;
      const u = unitOf(n);
      if (!u || u.__sntlId) continue;
      u.__sntlId = state.next++;
      found.push(u);
    }
    if (!found.length) return;
    const batch = found.map(u => {
      const t = template(u);
      state.units.set(u.__sntlId, { unit: u, nodes: t.nodes });
      return { id: u.__sntlId, text: t.text };
    });
    state.pending += batch.length;
    window.%(binding)s(JSON.stringify({ url: location.href, items: batch }));
  }
  window.__sntlApply = (id, translated) => {
    const u = state.units.get(id);
    if (!u) return;
    state.units.delete(id);
    state.pending -= 1;
    if (translated != null) { try { rebuild(u.unit, translated, u.nodes); } catch (e) { /* left in Japanese */ } }
    if (state.pending <= 0) reveal();
  };
  let timer = null;
  const start = () => {
    scan();
    if (state.pending <= 0) reveal();
    new MutationObserver(() => {
      if (!timer) timer = setTimeout(() => { timer = null; scan(); }, 80);
    }).observe(document.body, { childList: true, subtree: true, characterData: true });
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
""" % {"binding": BINDING, "max_hide": MAX_HIDE_MS}


class _Page:
    """One DevTools connection to one page of the game's browser."""

    def __init__(self, owner, target):
        import websocket
        self.owner, self.target = owner, target
        self.ws = websocket.create_connection(target["webSocketDebuggerUrl"], timeout=10, suppress_origin=True)
        self.ws.settimeout(1.0)
        self._send_lock = threading.Lock()
        self._id = 0
        self.closed = False

    def send(self, method, params=None):
        with self._send_lock:
            self._id += 1
            self.ws.send(json.dumps({"id": self._id, "method": method, "params": params or {}}))

    def apply(self, item_id, translation):
        expr = f"window.__sntlApply && window.__sntlApply({int(item_id)}, {json.dumps(translation)})"
        try:
            self.send("Runtime.evaluate", {"expression": expr})
        except Exception:
            self.closed = True

    def run(self):
        import websocket
        try:
            self.send("Runtime.enable")
            self.send("Runtime.addBinding", {"name": BINDING})
            self.send("Page.enable")
            self.send("Page.addScriptToEvaluateOnNewDocument", {"source": SCRIPT})
            self.send("Runtime.evaluate", {"expression": SCRIPT})   # the page that is already open
            while not self.owner.stopping.is_set():
                try:
                    raw = self.ws.recv()
                except websocket.WebSocketTimeoutException:
                    continue
                if not raw:
                    break
                msg = json.loads(raw)
                if msg.get("method") == "Runtime.bindingCalled" and msg["params"].get("name") == BINDING:
                    self.owner.request(self, json.loads(msg["params"]["payload"]))
        except Exception:
            pass
        finally:
            self.closed = True
            try:
                self.ws.close()
            except Exception:
                pass


class WebTranslator:
    """Finds the game's web pages on the debugging port and translates them while the game runs."""

    def __init__(self, port, lang, provider=None, live=None, emit=None):
        self.port, self.lang, self.provider, self.live = port, lang, provider, live
        self.emit = emit or (lambda kind, p=None: None)
        self.stopping = threading.Event()
        self.stats = {"pages": 0, "translated": 0, "from_dictionary": 0}
        self._pages = {}
        self._jobs = []
        self._cv = threading.Condition()
        self._dictionary = None

    def start(self):
        threading.Thread(target=self._discover, name="web-discover", daemon=True).start()
        threading.Thread(target=self._work, name="web-translate", daemon=True).start()

    def stop(self):
        self.stopping.set()
        with self._cv:
            self._cv.notify_all()

    # ---------- pages ----------
    def _discover(self):
        while not self.stopping.wait(1.0):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/json/list", timeout=2) as r:
                    targets = json.loads(r.read())
            except (OSError, ValueError):
                continue                       # the browser isn't running (yet)
            for t in targets:
                if t.get("type") != "page" or not t.get("webSocketDebuggerUrl"):
                    continue
                page = self._pages.get(t["id"])
                if page is not None and not page.closed:
                    continue
                try:
                    page = _Page(self, t)
                except Exception:
                    continue
                self._pages[t["id"]] = page
                self.stats["pages"] += 1
                threading.Thread(target=page.run, name="web-page", daemon=True).start()

    # ---------- translating ----------
    def _known(self):
        """Exact-text dictionary: translation files win over the app's own translations."""
        if self._dictionary is None:
            tm = TM(TM_PATH, self.lang)
            try:
                table = {r["source"]: r["translation"] for r in tm.translated(RANK["provisional"])}
            finally:
                tm.close()
            table.update(packs.merged(self.lang))
            self._dictionary = table
        return self._dictionary

    def request(self, page, payload):
        """Called by a page's reader thread with {url, items: [{id, text}]}."""
        known = self._known()
        later, previous = [], ""
        for item in payload.get("items", []):
            text = item.get("text", "")
            hit = known.get(text)
            if hit:
                self.stats["from_dictionary"] += 1
                page.apply(item["id"], hit)
            elif self.provider is None or not text:
                page.apply(item["id"], None)
            else:
                # sentences often continue across paragraphs: give the previous one as context
                context = f"Previous paragraph: {previous[:200]}" if previous else ""
                later.append((page, item["id"], text, payload.get("url", ""), context))
            previous = text
        if later:
            with self._cv:
                self._jobs.extend(later)       # reading order: top of the page first
                self._cv.notify()

    def _work(self):
        tm, gl = None, Glossary(GLOSSARY)
        try:
            while not self.stopping.is_set():
                with self._cv:
                    while not self.stopping.is_set() and not self._jobs:
                        self._cv.wait(1.0)
                    if self.stopping.is_set():
                        break
                    page, item_id, text, url, context = self._jobs.pop(0)
                if page.closed:
                    continue
                waited = 0.0                    # game text first, but never hold a page for long
                while self.live is not None and self.live.stats.get("queued", 0) > 0 and waited < 2.0:
                    time.sleep(0.2)
                    waited += 0.2
                tm = tm or TM(TM_PATH, self.lang)
                row = tm.lookup(text)
                translation = row["translation"] if row and row["translation"] else None
                if translation is None:
                    try:
                        eid = tm.add_source(text, "web", url.split("?")[0][-200:] or "web")
                        translation, checks = pipeline.translate(self.provider, gl, text, "web", context)
                        label = f"{self.provider.name}:{self.provider.model}"
                        if translation:
                            tm.set_translation(eid, translation, "provisional", label, self.provider.name,
                                               self.provider.model, checks, gl.version)
                            self.stats["translated"] += 1
                        else:
                            tm.set_checks(eid, checks)
                        tm.commit()
                    except Exception as e:
                        self.emit("log", f"web page translation failed: {e}")
                        translation = None
                if translation:
                    self._known()[text] = translation
                page.apply(item_id, translation)
        finally:
            if tm is not None:
                tm.close()
