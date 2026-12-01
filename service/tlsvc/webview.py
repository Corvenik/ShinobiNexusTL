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
import re
import threading
import time
import urllib.request

from . import pipeline
from .db import TM
from .glossary import Glossary
from .templating import fill, templatize
from .paths import GLOSSARY, TM_PATH

ENV = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
BINDING = "__sntlTranslate"
MAX_HIDE_MS = 1500
WORKERS = 2        # paragraphs translated side by side (the local model serves several at once)


def browser_args(port: int) -> str:
    return f"--remote-debugging-port={port}"


MARKER = re.compile(r"<(/?)x\d+(/?)>")


def flatten(text: str) -> str:
    """A paragraph template without its markers: kept elements (<xN/>: breaks, images) become spaces."""
    return re.sub(r" {2,}", " ", MARKER.sub(lambda m: " " if m.group(2) else "", text)).strip()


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
  // Fallback when the translation can't keep the paragraph's formatting: all the text goes into the
  // first text node, the other text nodes are emptied, and elements (links, images, breaks) stay.
  function plainInto(unit, text) {
    const walker = document.createTreeWalker(unit, NodeFilter.SHOW_TEXT);
    let first = null;
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (!n.nodeValue.trim()) continue;
      if (first === null) first = n; else n.nodeValue = '';
    }
    if (first !== null) first.nodeValue = unesc(text);
  }
  // laid out at all (a closed tab or section has no boxes); visibility is ignored: this script itself
  // keeps the page invisible for a moment while the first translations arrive
  const shown = el => el.getClientRects().length > 0;
  function scan() {
    if (!document.body) return;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const found = new Set();
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (!JP.test(n.nodeValue) || !n.parentElement || n.parentElement.closest('script,style,noscript,textarea,title')) continue;
      const u = unitOf(n);
      if (!u || found.has(u) || (u.__sntlId && state.units.has(u.__sntlId))) continue;   // waiting for it
      if (!shown(u)) continue;      // another tab, a closed section: translated when it's shown
      found.add(u);
    }
    // what's on screen first, top to bottom; then the rest of the page
    const order = [...found].map(u => ({ u, top: u.getBoundingClientRect().top }))
      .sort((a, b) => (a.top >= innerHeight) - (b.top >= innerHeight) || a.top - b.top).map(o => o.u);
    const batch = [];
    for (const u of order) {
      const t = template(u);
      // Japanese still here after an answer: it couldn't be translated (the text that was sent), or
      // it's the translation itself (a name kept in Japanese: exactly what was put there). Only text
      // the page itself put into the element since (a tab switch) is sent again.
      if (u.__sntlSent === t.text || u.__sntlDone === t.text) continue;
      u.__sntlId = state.next++;
      u.__sntlSent = t.text;
      state.units.set(u.__sntlId, { unit: u, nodes: t.nodes });
      batch.push({ id: u.__sntlId, text: t.text });
    }
    if (!batch.length) return;
    state.pending += batch.length;
    window.%(binding)s(JSON.stringify({ url: location.href, items: batch }));
  }
  window.__sntlApply = (id, translated, plain) => {
    const u = state.units.get(id);
    if (!u) return;
    state.units.delete(id);
    state.pending -= 1;
    if (translated != null) {
      if (plain) plainInto(u.unit, translated);
      else {
        try { rebuild(u.unit, translated, u.nodes); }
        catch (e) { plainInto(u.unit, translated.replace(/<\/?x\d+\/?>/g, ' ').replace(/ {2,}/g, ' ').trim()); }
      }
      u.unit.__sntlSent = null;   // translated: if this Japanese comes back (tabs), translate it again
      u.unit.__sntlDone = template(u.unit).text;   // what's there now is ours: never sent again as is
    }
    if (state.pending <= 0) reveal();
  };
  let timer = null;
  const start = () => {
    scan();
    if (state.pending <= 0) reveal();
    new MutationObserver(() => {
      if (!timer) timer = setTimeout(() => { timer = null; scan(); }, 80);
    }).observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true,
                                attributeFilter: ['class', 'style', 'hidden', 'open'] });   // tabs shown/hidden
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

    def apply(self, item_id, translation, plain=False):
        expr = (f"window.__sntlApply && window.__sntlApply({int(item_id)}, {json.dumps(translation)}, "
                f"{'true' if plain else 'false'})")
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

    def __init__(self, port, lang, provider=None, live=None, emit=None, owned=None):
        self.port, self.lang, self.provider, self.live = port, lang, provider, live
        self.emit = emit or (lambda kind, p=None: None)
        self.owned = owned               # OCR's "already handled" list: page text is never read as a picture
        self.stopping = threading.Event()
        self.stats = {"pages": 0, "translated": 0, "from_dictionary": 0}
        self._pages = {}
        self._jobs = []
        self._cv = threading.Condition()
        self._dictionary = None

    def start(self):
        threading.Thread(target=self._discover, name="web-discover", daemon=True).start()
        for k in range(WORKERS):
            threading.Thread(target=self._work, name=f"web-translate-{k}", daemon=True).start()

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
        """Everything already known (dictionary.py: dictionary, ready-made, glossary, own files)."""
        if self._dictionary is None:
            from .dictionary import table
            self._dictionary = table(self.lang)
        return self._dictionary

    def lookup(self, text):
        """(translation, plain) from what's known: exactly, as a number template (dates), or as plain
        text (translated earlier without its formatting)."""
        known = self._known()
        hit = known.get(text)
        if hit:
            return hit, False
        tp = templatize(text)
        if tp is not None and known.get(tp[0]):
            return fill(known[tp[0]], tp[1]), False
        flat = known.get(flatten(text))
        return (flat, True) if flat else (None, False)

    def request(self, page, payload):
        """Called by a page's reader thread with {url, items: [{id, text}]} (visible paragraphs first)."""
        later, previous = [], ""
        for item in payload.get("items", []):
            text = item.get("text", "")
            hit, plain = self.lookup(text)
            if hit:
                self.stats["from_dictionary"] += 1
                page.apply(item["id"], hit, plain=plain)
            elif self.provider is None or not text:
                page.apply(item["id"], None)
            else:
                if self.owned is not None:
                    self.owned.add(text)   # shown in Japanese until translated: not a picture for OCR
                # sentences often continue across paragraphs: give the previous one as context
                context = f"Previous paragraph: {flatten(previous)[:200]}" if previous else ""
                later.append((page, item["id"], text, payload.get("url", ""), context))
            previous = text
        if later:
            with self._cv:
                self._jobs.extend(later)       # in the order the page sent them: what's visible first
                self._cv.notify_all()

    def _work(self):
        state = {"tm": None, "gl": Glossary(GLOSSARY)}
        try:
            while not self.stopping.is_set():
                with self._cv:
                    while not self.stopping.is_set() and not self._jobs:
                        self._cv.wait(1.0)
                    if self.stopping.is_set():
                        break
                    job = self._jobs.pop(0)
                try:
                    self._translate(state, *job)
                except Exception as e:      # one paragraph's problem must not stop the pages
                    self.emit("log", f"web page translation failed: {type(e).__name__}: {e}")
                    try:
                        job[0].apply(job[1], None)
                    except Exception:
                        pass
        finally:
            if state["tm"] is not None:
                state["tm"].close()

    def _translate(self, state, page, item_id, text, url, context):
        if page.closed:
            return
        hit, plain = self.lookup(text)            # another worker may have just translated it (or its dates)
        if hit:
            self._done(page, item_id, text, hit, plain)
            return
        tm = state["tm"] = state["tm"] or TM(TM_PATH, self.lang)
        gl = state["gl"]
        tp = templatize(text)                      # numbers (dates, counts): one translation for all of them
        source = tp[0] if tp is not None else text
        row = tm.lookup(source)
        if row and row["translation"]:
            translation, plain = row["translation"], False
        else:
            # the engine first, then one short write: the database is never locked during a model call
            translation, checks = pipeline.translate(self.provider, gl, source, "web", context)
            plain = False
            if translation is not None and MARKER.search(source) and not MARKER.search(translation):
                source, plain = flatten(source), True    # it came back without the markers: plain text
            elif translation is None and MARKER.search(source):
                # the model keeps breaking the formatting markers: the paragraph's text alone is
                # better than Japanese (its links and images stay where they are)
                source = flatten(source)
                translation, checks = pipeline.translate(self.provider, gl, source, "web", context)
                plain = translation is not None
            eid = tm.add_source(source, "web", url.split("?")[0][-200:] or "web")
            if translation:
                label = f"{self.provider.name}:{self.provider.model}"
                tm.set_translation(eid, translation, "provisional", label, self.provider.name,
                                   self.provider.model, checks, gl.version)
                self.stats["translated"] += 1
            else:
                tm.set_checks(eid, checks)
            tm.commit()
        if translation:
            self._known()[source] = translation
            if tp is not None:
                translation = fill(translation, tp[1])
        self._done(page, item_id, text, translation, plain)

    def _done(self, page, item_id, text, translation, plain):
        if translation and self.owned is not None:
            self.owned.discard(text)
        page.apply(item_id, translation, plain=plain)
