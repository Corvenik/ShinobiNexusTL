'use strict';
// Shinobi NEXUS live text hook (Frida 16). Only exported il2cpp_* functions, resolved by name;
// no hardcoded offsets (MethodInfo->methodPointer at +0 is checked against GameAssembly's range,
// field offsets come from il2cpp_field_get_offset). It never touches integrity checks.
//
// host -> agent : {type:'dict', entries:[[src,en],...]}  {type:'tr', source, translation}
//                 {type:'disable'}  {type:'config', fit:bool, webviewArgs:string}
//                 {type:'resolution', width, height, mode?:'fullscreen'}: the player resized, maximized
//                 or full-screened the window (option)
//                 {type:'window', hwnd}: the game's window, which the player may maximize (option)
// agent -> host : {kind:'ready'|'hooked'|'hook-missing'|'miss'|'stats'|'error'|'disabled', ...}
//
// Android (the Google Play version, run inside the launcher app): there is no host. The launcher loads
// this file through Frida's gadget, whose config passes {dict: path} to rpc.exports.init; the dictionary
// is read from that file ([[src, en], ...]) and messages go to the device log.

const WINDOWS = Process.platform === 'windows';
const GAME_MODULE = WINDOWS ? 'GameAssembly.dll' : 'libil2cpp.so';
// Android with the PC app connected (a rooted emulator): it sends this file with `var SNTL_HOSTED = true;`
// in front, and messages go both ways as on Windows (dictionary in, misses out, live translations in).
const HOSTED = WINDOWS || (typeof SNTL_HOSTED !== 'undefined' && SNTL_HOSTED === true);
const JP = /[぀-ヿ㐀-鿿ｦ-ﾟ]/;
const DIGITS = /[0-9０-９]+(?:[.,][0-9０-９]+)*/g;
const MAX_WAITERS_PER_TEXT = 32;
const MAX_WAITING_TEXTS = 4000;
const MAX_ERRORS = 50;

const dict = new Map();          // exact Japanese -> English (templates are keys with {n})
const named = [];                // templates with named placeholders ({player}): {re, names, anchor, t}
const strObjs = new Map();       // English -> Il2CppString* (held by a strong GC handle)
const waiting = new Map();       // Japanese -> [{h: weak gchandle, k: kind}]
const ready = [];                // Japanese sources whose translation arrived (main thread applies)
const reported = new Set();      // misses already sent this session
const shown = new Map();         // component -> [visible length of the Japanese, of the translation]
const stats = { hit: 0, miss: 0, applied: 0, errors: 0, fitted: 0, narrowed: 0, revealed: 0, story: 0 };
let enabled = true;
let fitEnabled = true;
let setResolution = null;        // UnityEngine.Screen.SetResolution(int, int, FullScreenMode)
let pendingResolution = null;    // [width, height, FullScreenMode], applied on the main thread
let gameWindow = null;           // the game's window (HWND), once the launcher lets the player maximize it
const fitters = {};              // kind -> function(obj, source): make a translated text fit its box
let ga = null, api = null, cachedPtrOffset = -1;
const kinds = {};                // kind -> {get: NativeFunction, getMi, set: NativeFunction, setMi, unityObject}

let statsShown = 0;
let missesShown = 0;
const MISSES_SHOWN = 300;
let logFile = null;                // Android: files/sntl/hook.log, opened once the config names the folder
let logEarly = [];
function log(kind, data) {
  const msg = Object.assign({ kind: kind }, data || {});
  if (HOSTED) { send(msg); return; }
  // device log: the first misses (each once: they show what the pack lacks), stats every ~30 s
  if (kind === 'miss' && missesShown++ >= MISSES_SHOWN) return;
  if (kind === 'stats' && statsShown++ % 15 !== 0) return;
  const line = '[sntl] ' + JSON.stringify(msg);
  console.log(line);
  if (logFile === null) { if (logEarly.length < 200) logEarly.push(line); return; }
  try { logFile.write(line + '\n'); logFile.flush(); } catch (e) { /* the log is optional */ }
}

function fail(where, e) {
  stats.errors++;
  if (stats.errors <= 5) log('error', { where: where, message: String(e && e.stack || e) });
  if (stats.errors >= MAX_ERRORS && enabled) {
    disable('too many errors (' + stats.errors + ')');
  }
}

function disable(reason) {
  enabled = false;
  if (ownership.active !== null) ownership.active.writeS32(0);
  log('disabled', { reason: reason });
}

// ---------- IL2CPP API ----------
function fn(name, ret, args) {
  const p = Module.findExportByName(ga.name, name);
  if (p === null) throw new Error('missing export ' + name);
  return new NativeFunction(p, ret, args);
}

function bindApi() {
  return {
    domain_get: fn('il2cpp_domain_get', 'pointer', []),
    domain_get_assemblies: fn('il2cpp_domain_get_assemblies', 'pointer', ['pointer', 'pointer']),
    assembly_get_image: fn('il2cpp_assembly_get_image', 'pointer', ['pointer']),
    image_get_name: fn('il2cpp_image_get_name', 'pointer', ['pointer']),
    class_from_name: fn('il2cpp_class_from_name', 'pointer', ['pointer', 'pointer', 'pointer']),
    class_get_methods: fn('il2cpp_class_get_methods', 'pointer', ['pointer', 'pointer']),
    class_get_field_from_name: fn('il2cpp_class_get_field_from_name', 'pointer', ['pointer', 'pointer']),
    field_get_offset: fn('il2cpp_field_get_offset', 'size_t', ['pointer']),
    method_get_name: fn('il2cpp_method_get_name', 'pointer', ['pointer']),
    method_get_param_count: fn('il2cpp_method_get_param_count', 'uint32', ['pointer']),
    method_get_param: fn('il2cpp_method_get_param', 'pointer', ['pointer', 'uint32']),
    type_get_name: fn('il2cpp_type_get_name', 'pointer', ['pointer']),
    class_get_type: fn('il2cpp_class_get_type', 'pointer', ['pointer']),
    type_get_object: fn('il2cpp_type_get_object', 'pointer', ['pointer']),
    object_get_class: fn('il2cpp_object_get_class', 'pointer', ['pointer']),
    class_get_name: fn('il2cpp_class_get_name', 'pointer', ['pointer']),
    free: fn('il2cpp_free', 'void', ['pointer']),
    string_new_utf16: fn('il2cpp_string_new_utf16', 'pointer', ['pointer', 'int']),
    string_chars: fn('il2cpp_string_chars', 'pointer', ['pointer']),
    string_length: fn('il2cpp_string_length', 'int', ['pointer']),
    // GC handles were uint32 in older IL2CPP and are pointer-sized (Il2CppGCHandle) in newer ones,
    // including this Unity 6000.3 build. Pointer-sized works for both on x64: a uint32 return is
    // zero-extended into rax, and a zero-extended argument reads back as the same uint32.
    gchandle_new: fn('il2cpp_gchandle_new', 'pointer', ['pointer', 'int']),
    gchandle_new_weakref: fn('il2cpp_gchandle_new_weakref', 'pointer', ['pointer', 'int']),
    gchandle_get_target: fn('il2cpp_gchandle_get_target', 'pointer', ['pointer']),
    gchandle_free: fn('il2cpp_gchandle_free', 'void', ['pointer']),
  };
}

function readStr(p) {
  if (p.isNull()) return null;
  const n = api.string_length(p);
  return n <= 0 ? '' : api.string_chars(p).readUtf16String(n);
}

function strObj(en) {
  let o = strObjs.get(en);
  if (o === undefined) {
    const buf = Memory.allocUtf16String(en);
    o = api.string_new_utf16(buf, en.length);
    api.gchandle_new(o, 0);
    strObjs.set(en, o);
  }
  return o;
}

function findImage(name) {
  const size = Memory.alloc(Process.pointerSize);
  const arr = api.domain_get_assemblies(api.domain_get(), size);
  const count = size.readU64().toNumber();
  for (let i = 0; i < count; i++) {
    const img = api.assembly_get_image(arr.add(i * Process.pointerSize).readPointer());
    if (api.image_get_name(img).readUtf8String() === name) return img;
  }
  return null;
}

function findClass(image, ns, name) {
  if (image === null) return null;
  const k = api.class_from_name(image, Memory.allocUtf8String(ns), Memory.allocUtf8String(name));
  return k.isNull() ? null : k;
}

function findMethod(klass, name, paramTypes) {
  if (klass === null) return null;
  const iter = Memory.alloc(Process.pointerSize);
  iter.writePointer(NULL);
  for (;;) {
    const mi = api.class_get_methods(klass, iter);
    if (mi.isNull()) return null;
    if (api.method_get_name(mi).readUtf8String() !== name) continue;
    if (api.method_get_param_count(mi) !== paramTypes.length) continue;
    let ok = true;
    for (let i = 0; i < paramTypes.length && ok; i++) {
      const tn = api.type_get_name(api.method_get_param(mi, i));
      ok = tn.readUtf8String() === paramTypes[i];
      api.free(tn);
    }
    if (ok) return mi;
  }
}

function codePtr(mi) {
  const p = mi.readPointer();
  if (p.compare(ga.base) < 0 || p.compare(ga.base.add(ga.size)) >= 0) throw new Error('methodPointer outside GameAssembly');
  return p;
}

// ---------- lookup ----------
const TAG = /<[^<>\n]{1,80}>/g;   // rich-text tags: their digits are attributes, not text

function templatize(s) {
  if (s.indexOf('{') >= 0 || s.indexOf('}') >= 0) return null;
  const nums = [];
  const sub = (m) => { nums.push(m); return '{' + (nums.length - 1) + '}'; };
  let out = '', pos = 0, m;
  TAG.lastIndex = 0;
  while ((m = TAG.exec(s)) !== null) {
    out += s.slice(pos, m.index).replace(DIGITS, sub) + m[0];
    pos = m.index + m[0].length;
  }
  out += s.slice(pos).replace(DIGITS, sub);
  return nums.length ? { t: out, nums: nums } : null;
}

function halfwidth(s) { return s.replace(/[０-９]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xFEE0)); }

function fill(tr, nums) {
  return tr.replace(/\{(\d+)\}/g, (m, i) => {
    i = parseInt(i, 10);
    return i < nums.length ? halfwidth(nums[i]) : m;
  });
}

// An item and its count, put together by the game ('シノネクパスPt × 20' in reward lists): the
// dictionary has the item's name.
const COUNTED = /^([^<>\n]+?)(\s*×\s*[0-9０-９][0-9０-９,]*)$/;

// Named placeholders: story lines like '{player}さん、お疲れ様でした。' are shown with the player's name
// filled in. The name is translated too when the dictionary knows it.
const NAMED = /\{([A-Za-z_]\w*)\}/;
const RE_SPECIAL = /[.*+?^${}()|[\]\\]/g;

// The game draws furigana as markup: the word, a step back, then the reading small and raised
// (妖魔<space=-2em><voffset=1em><size=40%><mspace=1.67em>ようま</mspace></size></voffset>). A translation
// keeps only the word: a reading spaced out over English leaves a gap ("If a 妖魔    appears").
const RUBY = /(?:<line-height=[\d.]+%>)?([^<]*)<space=-?[\d.]+em><voffset=-?[\d.]+em><size=[\d.]+%><mspace=[\d.]+em>[^<]*<\/mspace><\/size><\/voffset>/gi;
function stripRuby(t) { return t.indexOf('<voffset') < 0 ? t : t.replace(RUBY, '$1'); }

function addEntry(s, t) {
  t = stripRuby(t);
  if (!dict.has(s) && NAMED.test(s)) addNamed(s, t);
  dict.set(s, t);
}

function addNamed(s, t) {
  const names = [];
  let anchor = '';
  const body = s.split(/(\{[A-Za-z_]\w*\})/).map((part) => {
    const m = /^\{([A-Za-z_]\w*)\}$/.exec(part);
    if (m) { names.push(m[1]); return '([^<>\\n]{1,40}?)'; }
    if (part.length > anchor.length) anchor = part;
    return part.replace(RE_SPECIAL, '\\$&');
  }).join('');
  if (names.length && anchor.length >= 2) named.push({ re: new RegExp('^' + body + '$'), names: names, anchor: anchor, t: t });
}

function lookupNamed(s) {
  for (const e of named) {
    if (s.indexOf(e.anchor) < 0) continue;
    const m = e.re.exec(s);
    if (m === null) continue;
    let out = e.t;
    e.names.forEach((name, i) => {
      const value = m[i + 1];
      const tv = dict.get(value);
      out = out.split('{' + name + '}').join(tv !== undefined ? tv : value);
    });
    return out;
  }
  return undefined;
}

function lookup(s) {
  let t = dict.get(s);
  if (t !== undefined) return t;
  const n = s.indexOf('\r') >= 0 ? s.replace(/\r\n/g, '\n') : s;
  if (n !== s && (t = dict.get(n)) !== undefined) return t;
  const trimmed = n.trim();
  if (trimmed !== n && (t = dict.get(trimmed)) !== undefined) return t;
  const tp = templatize(n);
  if (tp !== null && (t = dict.get(tp.t)) !== undefined) return fill(t, tp.nums);
  if (named.length && (t = lookupNamed(n)) !== undefined) return t;
  const c = COUNTED.exec(trimmed);
  if (c !== null && JP.test(c[1]) && (t = lookup(c[1])) !== undefined) return t + halfwidth(c[2]);
  return undefined;
}

// ---------- typewriter text ----------
// Story lines are revealed character by character (maxVisibleCharacters), counted up to the length of
// the game's own Japanese line: an English translation, usually longer, would stop half-way. For a
// component showing a translation, the count is scaled to the translation's length.
// as TextMeshPro counts characters: tags take no space, a <br> is one line-break character
function visibleLength(s) { TAG.lastIndex = 0; return s.replace(/<br\s*\/?>/gi, '\n').replace(TAG, '').length; }

function remember(obj, source, translation) {
  const key = obj.toString();
  if (translation === null) { shown.delete(key); return; }
  if (shown.size >= 4000) shown.delete(shown.keys().next().value);
  shown.set(key, [visibleLength(source), visibleLength(translation)]);
}

function revealCount(obj, n) {
  const m = shown.get(obj.toString());
  if (m === undefined || n < 0) return n;
  const [src, tr] = m;
  if (src <= 0 || tr === src) return n;
  // the last steps show the whole line: games count the end slightly differently (tags, breaks)
  if (n >= src - 2) return n >= 99999 ? n : 99999;
  return Math.min(tr, Math.round(n * tr / src));
}

// ---------- miss bookkeeping ----------
function wait(source, self, kind) {
  let list = waiting.get(source);
  if (list === undefined) {
    if (waiting.size >= MAX_WAITING_TEXTS) {           // drop the oldest waiting text
      const oldest = waiting.keys().next().value;
      for (const w of waiting.get(oldest)) api.gchandle_free(w.h);
      waiting.delete(oldest);
    }
    list = [];
    waiting.set(source, list);
  }
  if (list.length >= MAX_WAITERS_PER_TEXT) api.gchandle_free(list.shift().h);
  list.push({ h: api.gchandle_new_weakref(self, 0), k: kind });
}

// An English line with a little Japanese in it (the player's name filled into a translated story line)
// is already translated: not a miss.
const LATIN = /[A-Za-z]/;
function mostlyLatin(s) {
  TAG.lastIndex = 0;
  let jp = 0, latin = 0;
  for (const ch of s.replace(TAG, '')) { if (JP.test(ch)) jp++; else if (LATIN.test(ch)) latin++; }
  return latin >= 8 && jp * 3 <= latin;
}

function handleText(via, kind, self, s) {
  // Returns the English string object to use, or null to leave the text as is.
  if (!enabled || s === null || s.length === 0 || !JP.test(s) || mostlyLatin(s)) { if (kind === 'tmp') remember(self, '', null); return null; }
  const t = lookup(s);
  if (t !== undefined) { stats.hit++; if (kind === 'tmp') remember(self, s, t); return strObj(t); }
  if (kind === 'tmp') remember(self, s, null);
  stats.miss++;
  wait(s, self, kind);
  if (!reported.has(s)) {
    if (reported.size > 100000) reported.clear();
    reported.add(s);
    log('miss', { text: s, via: via, comp: self.toString() });
  }
  return null;
}

// ---------- fitting translated text into the original box ----------
// Translations are usually wider than the Japanese. For a component that shows a translation:
//  - long or multi-line text gets word wrapping if it had none (the box was sized for prose);
//  - auto-size is enabled with the CURRENT size as the maximum and 65% as the minimum, so text
//    that fits keeps its size and only text that would overflow shrinks.
// Where the game already uses auto-size, only its minimum is lowered (to the same share of its
// maximum): its own minimum was chosen for the Japanese, and English stopped there runs out of the
// box (交換pt "Exchange pt" on the gacha screen). Missing members = no fitting.
const FIT_MIN = 0.65;
const FIT_MIN_LABEL = 0.55;      // a short one-line label (tab, button) may shrink a little more: it can't wrap
// A left-aligned one-line label (checkbox and radio labels, a quest name before "Recommended Power")
// can have more content inside its own box: the box is wider than the Japanese, and the next option
// or a number starts within it. Auto-size then sees room and the English runs under that content
// ("As soon as rea", school names on top of each other). A right-aligned one grows to the left the
// same way (推奨総合力 over the advantage icons in the formation header). So such a label may use its
// box up to where other content starts in it, as laid out by the game: its siblings and their
// children, and its parent's (the next radio option is the parent's sibling). Not smaller than
// FIT_FLOOR of its size. A label whose box grows with its text (ContentSizeFitter) may use its
// parent's width; in a box that scrolls long text (the leader skill) it isn't limited. Centred labels
// (buttons, tabs) are left to their box.
// Until 2026-12-02 evening the limit was 1.15x the Japanese text's width: English is wider than
// Japanese, so nearly every label shrank, even with free space next to it (the leader skill went from
// size 18 to 12 in a 1,158-wide scrolling box; measured in the game).
const FIT_FLOOR = 0.5;
const FIT_GAP = 6;               // kept free before the next content (layout units)
// 'no limit' (Infinity is NaN in the game's script engine, measured: every comparison with it failed)
const FAR = 1e9;

// prose: more than one line, or long. Visible characters only: a short label with a highlighted number
// (絢スタイルの物攻を<style="OR_01">15％</style>アップ, a leader skill in a masked box that grows with
// its text) is a label, so its width is limited instead.
function needsWrap(source) { return source.indexOf('\n') >= 0 || /<br\s*\/?>/i.test(source) || visibleLength(source) > 20; }
function fitMin(source) { return (source.indexOf('\n') < 0 && visibleLength(source) <= 8) ? FIT_MIN_LABEL : FIT_MIN; }

// The game's layout, read where a label is fitted (UnityEngine.CoreModule; null if a member is missing:
// labels are then left to their box's own auto-size).
function bindLayout() {
  const core = findImage('UnityEngine.CoreModule.dll');
  const comp = findClass(core, 'UnityEngine', 'Component');
  const tr = findClass(core, 'UnityEngine', 'Transform');
  const rt = findClass(core, 'UnityEngine', 'RectTransform');
  const go = findClass(core, 'UnityEngine', 'GameObject');
  if (comp === null || tr === null || rt === null || go === null) return null;
  const nf = (klass, name, params, ret, args) => {
    const mi = findMethod(klass, name, params);
    if (mi === null) return null;
    try { const f = new NativeFunction(codePtr(mi), ret, args); return (...a) => f(...a, mi); } catch (e) { return null; }
  };
  const L = {
    transform: nf(comp, 'get_transform', [], 'pointer', ['pointer', 'pointer']),
    gameObject: nf(comp, 'get_gameObject', [], 'pointer', ['pointer', 'pointer']),
    parent: nf(tr, 'get_parent', [], 'pointer', ['pointer', 'pointer']),
    count: nf(tr, 'get_childCount', [], 'int', ['pointer', 'pointer']),
    child: nf(tr, 'GetChild', ['System.Int32'], 'pointer', ['pointer', 'int', 'pointer']),
    pos: nf(tr, 'get_localPosition', [], ['float', 'float', 'float'], ['pointer', 'pointer']),
    scale: nf(tr, 'get_localScale', [], ['float', 'float', 'float'], ['pointer', 'pointer']),
    rect: nf(rt, 'get_rect', [], ['float', 'float', 'float', 'float'], ['pointer', 'pointer']),
    active: nf(go, 'get_activeInHierarchy', [], 'uint8', ['pointer', 'pointer']),
    comps: nf(go, 'GetComponents', ['System.Type'], 'pointer', ['pointer', 'pointer', 'pointer']),
  };
  for (const k in L) if (L[k] === null) return null;
  L.rtClass = rt;
  L.compType = api.type_get_object(api.class_get_type(comp));
  // optional: without it a layout group is known by its class name only
  L.classParent = null;
  const cp = Module.findExportByName(ga.name, 'il2cpp_class_get_parent');
  if (cp !== null) {
    try { L.classParent = new NativeFunction(cp, 'pointer', ['pointer']); } catch (e) { L.classParent = null; }
  }
  return L;
}

// a RectTransform's box in its parent's space [xMin, yMin, xMax, yMax]; null if it isn't one, is
// hidden or has no size
function layoutBox(L, t) {
  if (t.isNull() || !api.object_get_class(t).equals(L.rtClass) || !L.active(L.gameObject(t))) return null;
  const r = L.rect(t);
  if (!(r[2] > 0.5 && r[3] > 0.5)) return null;
  const p = L.pos(t), s = L.scale(t);
  const x0 = p[0] + r[0] * s[0], y0 = p[1] + r[1] * s[1], x1 = x0 + r[2] * s[0], y1 = y0 + r[3] * s[1];
  return [Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1)];
}

// a box in t's own space, seen from t's parent
function layoutUp(L, t, b) {
  if (b === null) return null;
  const p = L.pos(t), s = L.scale(t);
  const x0 = p[0] + b[0] * s[0], x1 = p[0] + b[2] * s[0], y0 = p[1] + b[1] * s[1], y1 = p[1] + b[3] * s[1];
  return [Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1)];
}

function componentClasses(L, t) {
  const arr = L.comps(L.gameObject(t), L.compType);
  if (arr.isNull()) return [];
  const ps = Process.pointerSize;
  const n = ps === 8 ? arr.add(3 * ps).readU64().toNumber() : arr.add(3 * ps).readU32();
  const out = [];
  for (let i = 0; i < n && i < 64; i++) {
    const c = arr.add(4 * ps + i * ps).readPointer();
    if (!c.isNull()) out.push(api.object_get_class(c));
  }
  return out;
}

function componentNames(L, t) {
  return componentClasses(L, t).map((k) => api.class_get_name(k).readUtf8String());
}

// t places its children with a layout group (Vertical/Horizontal/GridLayoutGroup, or the game's own
// kind of one: its base classes are checked where the game exports how to read them)
function placesChildren(L, t) {
  for (let k of componentClasses(L, t)) {
    for (let depth = 0; depth < 8 && k !== null && !k.isNull(); depth++) {
      const name = api.class_get_name(k).readUtf8String();
      if (name === 'LayoutGroup' || (depth === 0 && /LayoutGroup$/.test(name))) return true;
      k = L.classParent === null ? null : L.classParent(k);
    }
  }
  return false;
}

// What limits a text in the game's layout, in the text's own units (like its preferred width):
//   room   how wide a one-line label may be (align 1 left, 4 right), or FAR (no limit)
//   left, right   how much of its box is covered from each side by content drawn on top of it
//                 (a card's picture over the end of its description), for texts that wrap or centre
// Content near it: its siblings and their children, and its parent's (the next radio option is the
// parent's sibling). Something on the same line counts wherever it's drawn; something taller only
// when it's drawn after the text (on top of it); something around the whole text is its background.
// What's inside a layer drawn over the whole text belongs to that layer, not to the text's line: the
// Completed stamp of a step-up mission card is laid over the card as a state (in Japanese too), and
// the hidden stamp still squeezed the mission text into the card's right half (2026-12-03).
// A text placed by a layout group gets no covers: its text is set before the group places it (a
// dialog that just opened), so it's measured where it was saved, and the Bulk Download dialog's own
// frame seemed to cover the right half of its message (2026-12-03). Checked against every UI prefab
// of the game, laid out as saved: these were the only texts that changed, with the gacha header's
// 無償 label (placed by a layout group) getting the room the real layout gives it.
function layoutLimits(L, obj, align) {
  const none = { room: FAR, left: 0, right: 0 };
  const t = L.transform(obj);
  const self = layoutBox(L, t);
  const parent = L.parent(t);
  if (self === null || parent.isNull()) return none;
  const grows = componentNames(L, t).indexOf('ContentSizeFitter') >= 0;
  if (grows && componentNames(L, parent).indexOf('ScrollText') >= 0) return none;
  let placed = false;
  try { placed = placesChildren(L, parent); } catch (e) { placed = false; }
  const isRect = (x) => api.object_get_class(x).equals(L.rtClass);
  const level = (b, me) => Math.min(b[3], me[3]) - Math.max(b[1], me[1]) >= 0.5 * (me[3] - me[1]);
  const around = (b, me) => b[0] <= me[0] + 2 && b[2] >= me[2] - 2;
  let limR = FAR, limL = -FAR;           // where covering content starts (right) / ends (left)
  const consider = (b, me, after) => {
    if (b === null) return;
    if (!level(b, me)) return;                                         // not level with it
    if (around(b, me)) return;                                         // around the whole text
    if (!after && b[3] - b[1] > 3 * (me[3] - me[1])) return;           // a panel behind it
    if (align & 1) {                               // left-aligned: whatever starts after its start
      if (b[0] > me[0] + 2) limR = Math.min(limR, b[0] - me[0]);
    } else if (align & 4) {                        // right-aligned: whatever ends before its end
      if (b[2] < me[2] - 2) limL = Math.max(limL, b[2] - me[0]);
    } else if (b[0] > me[0] + 2 && b[2] >= me[2] - 2) {                // centred: covered from the right
      limR = Math.min(limR, b[0] - me[0]);
    } else if (b[0] <= me[0] + 2 && b[2] < me[2] - 2) {                // or from the left
      limL = Math.max(limL, b[2] - me[0]);
    }
  };
  const scan = (space, skip, me) => {
    const n = Math.min(L.count(space), 64);
    let after = false;
    for (let i = 0; i < n; i++) {
      const c = L.child(space, i);
      if (c.equals(skip)) { after = true; continue; }
      if (!isRect(c)) continue;
      const b = layoutBox(L, c);
      consider(b, me, after);
      if (after && b !== null && level(b, me) && around(b, me)) continue;   // a layer over the whole text
      const m = Math.min(L.count(c), 16);
      for (let j = 0; j < m; j++) consider(layoutUp(L, c, layoutBox(L, L.child(c, j))), me, after);
    }
  };
  scan(parent, t, self);                           // limits are kept relative to the text's left edge
  const grand = L.parent(parent);
  if (!grand.isNull() && isRect(parent)) scan(grand, parent, layoutUp(L, parent, self));
  const sx = Math.abs(L.scale(t)[0]) || 1;
  const w = self[2] - self[0];
  let room = FAR;
  if (align & 1) room = limR - FIT_GAP;
  else if (align & 4) room = w - limL - FIT_GAP;
  if (!grows) room = Math.min(room, w);
  else if (isRect(parent)) {                       // its box follows the text: up to the parent's edge
    const pr = L.rect(parent);
    if (pr[2] > 0.5) room = Math.min(room, (align & 1) ? pr[0] + pr[2] - self[0] : (align & 4) ? self[2] - pr[0] : FAR);
  }
  const out = { room: room >= FAR ? FAR : Math.max(room / sx, 1), left: 0, right: 0, width: w / sx };
  if (!grows && !placed) {
    const right = limR >= FAR ? 0 : Math.max(0, w - limR + FIT_GAP);
    const left = limL <= -FAR ? 0 : Math.max(0, limL + FIT_GAP);
    if (left + right < 0.6 * w) { out.left = left / sx; out.right = right / sx; }   // else something's off
  }
  return out;
}

function bindFitters(tmpText, uText) {
  const nf = (klass, name, params, ret, args) => {
    const mi = findMethod(klass, name, params);
    if (mi === null) return null;
    try { const p = codePtr(mi); const f = new NativeFunction(p, ret, args); return (...a) => f(...a, mi); }
    catch (e) { return null; }
  };
  if (tmpText !== null) {
    const getAuto = nf(tmpText, 'get_enableAutoSizing', [], 'uint8', ['pointer', 'pointer']);
    const setAuto = nf(tmpText, 'set_enableAutoSizing', ['System.Boolean'], 'void', ['pointer', 'uint8', 'pointer']);
    const getSize = nf(tmpText, 'get_fontSize', [], 'float', ['pointer', 'pointer']);
    const setMin = nf(tmpText, 'set_fontSizeMin', ['System.Single'], 'void', ['pointer', 'float', 'pointer']);
    const setMax = nf(tmpText, 'set_fontSizeMax', ['System.Single'], 'void', ['pointer', 'float', 'pointer']);
    const getMin = nf(tmpText, 'get_fontSizeMin', [], 'float', ['pointer', 'pointer']);
    const getMax = nf(tmpText, 'get_fontSizeMax', [], 'float', ['pointer', 'pointer']);
    const getWrap = nf(tmpText, 'get_textWrappingMode', [], 'int', ['pointer', 'pointer']);
    const setWrap = nf(tmpText, 'set_textWrappingMode', ['TMPro.TextWrappingModes'], 'void', ['pointer', 'int', 'pointer']);
    const getAlign = nf(tmpText, 'get_horizontalAlignment', [], 'int', ['pointer', 'pointer']);
    const getPrefW = nf(tmpText, 'get_preferredWidth', [], 'float', ['pointer', 'pointer']);
    // per component: its own auto-size maximum and the one set here, so that a component reused for
    // another text starts again from its own size (and a new object at a reused address isn't confused)
    const narrowed = new Map();
    let layout = null;
    try { layout = bindLayout(); } catch (e) { fail('layout-bind', e); }
    if (layout === null) log('hook-missing', { label: 'UI layout reads: labels are only fitted to their own box' });
    // per component: its limits, with the box they were measured for (a new object at a reused
    // address, or a moved text, is measured again)
    const limits = new Map();
    const limitsOf = (obj, align) => {
      const key = obj.toString();
      const t = layout.transform(obj);
      const r = layout.rect(t), p = layout.pos(t);
      const sig = [align, r[0], r[2], p[0], p[1]].join(',');
      const known = limits.get(key);
      if (known !== undefined && known.sig === sig) return known;
      const v = layoutLimits(layout, obj, align);
      v.sig = sig;
      if (limits.size > 5000) limits.clear();
      limits.set(key, v);
      return v;
    };
    const roomOf = (obj, align) => limitsOf(obj, align).room;
    // a text that wraps or is centred, with part of its box under a picture or a button: margins keep
    // it in the visible part (wrapping and auto-size then work within that)
    const getMargin = nf(tmpText, 'get_margin', [], ['float', 'float', 'float', 'float'], ['pointer', 'pointer']);
    const setMargin = nf(tmpText, 'set_margin', ['UnityEngine.Vector4'], 'void',
                         ['pointer', ['float', 'float', 'float', 'float'], 'pointer']);
    const clearOfCovers = (obj, source) => {
      if (layout === null || getMargin === null || setMargin === null || getAlign === null) return;
      const align = getAlign(obj);
      if (!needsWrap(source) && (align & (1 | 4)) !== 0) return;     // one-line side labels: limitWidth
      let lim;
      try { lim = limitsOf(obj, align); } catch (e) { fail('layout', e); layout = null; return; }
      if (!(lim.left > 0 || lim.right > 0)) return;
      const m = getMargin(obj);                      // left, top, right, bottom
      // a centred line that stays clear of the cover anyway keeps its centring (a short title)
      if ((align & 2) && m[0] === 0 && m[2] === 0 && getPrefW !== null &&
          getPrefW(obj) <= lim.width - 2 * Math.max(lim.left, lim.right)) return;
      const want = [Math.max(m[0], lim.left), m[1], Math.max(m[2], lim.right), m[3]];
      if (want[0] !== m[0] || want[2] !== m[2]) { setMargin(obj, want); stats.fitted++; }
    };
    // left- or right-aligned one-line label: no wider than the room it has in the game's layout
    const limitWidth = (obj, source) => {
      if (layout === null || getAlign === null || getPrefW === null || getMax === null || getMin === null) return;
      // HorizontalAlignmentOptions: Left = 1, Center = 2, Right = 4
      const align = getAlign(obj);
      if (needsWrap(source) || (align & (1 | 4)) === 0 || !getAuto(obj)) return;
      const key = obj.toString();
      const was = narrowed.get(key);
      const max = getMax(obj);
      const base = was !== undefined && Math.abs(was.set - max) < 0.01 ? was.base : max;
      if (!(base > 0)) return;
      if (max !== base) setMax(obj, base);
      let allowed;
      try { allowed = roomOf(obj, align); } catch (e) { fail('layout', e); layout = null; return; }
      const width = getPrefW(obj);                                         // the English at the full size
      if (!(allowed > 0) || allowed >= FAR || !(width > allowed)) { narrowed.delete(key); return; }
      const size = Math.max(Math.round(base * FIT_FLOOR), Math.floor(base * allowed / width));
      setMax(obj, size);
      if (getMin(obj) > size) setMin(obj, size);
      if (narrowed.size > 5000) narrowed.clear();
      narrowed.set(key, { base: base, set: size });
      stats.narrowed++;
    };
    if (getAuto && setAuto && getSize && setMin && setMax) {
      fitters.tmp = (obj, source) => { fitTmp(obj, source); limitWidth(obj, source); clearOfCovers(obj, source); };
      const fitTmp = (obj, source) => {
        // every time, not only the first: a story box is auto-sized after its first (short) line, and
        // its long lines then shrank to the minimum and ran off the screen without ever wrapping
        if (getWrap && setWrap && needsWrap(source)) {
          const mode = getWrap(obj);
          if (mode === 0) setWrap(obj, 1);              // NoWrap -> Normal
          else if (mode === 3) setWrap(obj, 2);         // PreserveWhitespaceNoWrap -> PreserveWhitespace
        }
        if (getAuto(obj)) {
          if (getMin === null || getMax === null) return;
          const max = getMax(obj), want = Math.max(6, Math.round(max * fitMin(source)));
          if (max > 0 && getMin(obj) > want) { setMin(obj, want); stats.fitted++; }
          return;
        }
        const size = getSize(obj);
        if (!(size > 0)) return;
        setMax(obj, size);
        setMin(obj, Math.max(6, Math.round(size * fitMin(source))));
        setAuto(obj, 1);
        stats.fitted++;
      };
    }
    log(fitters.tmp ? 'hooked' : 'hook-missing', { label: 'TMP text fitting' });
  }
  if (uText !== null) {
    const getBest = nf(uText, 'get_resizeTextForBestFit', [], 'uint8', ['pointer', 'pointer']);
    const setBest = nf(uText, 'set_resizeTextForBestFit', ['System.Boolean'], 'void', ['pointer', 'uint8', 'pointer']);
    const getSize = nf(uText, 'get_fontSize', [], 'int', ['pointer', 'pointer']);
    const setMin = nf(uText, 'set_resizeTextMinSize', ['System.Int32'], 'void', ['pointer', 'int', 'pointer']);
    const setMax = nf(uText, 'set_resizeTextMaxSize', ['System.Int32'], 'void', ['pointer', 'int', 'pointer']);
    const getMin = nf(uText, 'get_resizeTextMinSize', [], 'int', ['pointer', 'pointer']);
    const getMax = nf(uText, 'get_resizeTextMaxSize', [], 'int', ['pointer', 'pointer']);
    const getH = nf(uText, 'get_horizontalOverflow', [], 'int', ['pointer', 'pointer']);
    const setH = nf(uText, 'set_horizontalOverflow', ['UnityEngine.HorizontalWrapMode'], 'void', ['pointer', 'int', 'pointer']);
    if (getBest && setBest && getSize && setMin && setMax) {
      fitters.ugui = (obj, source) => {
        if (getH && setH && needsWrap(source) && getH(obj) === 1) setH(obj, 0);   // Overflow -> Wrap, every time
        if (getBest(obj)) {
          if (getMin === null || getMax === null) return;
          const max = getMax(obj), want = Math.max(6, Math.round(max * fitMin(source)));
          if (max > 0 && getMin(obj) > want) { setMin(obj, want); stats.fitted++; }
          return;
        }
        const size = getSize(obj);
        if (!(size > 0)) return;
        setMax(obj, size);
        setMin(obj, Math.max(6, Math.round(size * fitMin(source))));
        setBest(obj, 1);
        stats.fitted++;
      };
    }
  }
}

// ---------- the game reads its own Japanese back ----------
// Some screens find their own rows by the text they show: the Color Change list compares each row's
// label (TMP_Text.text) with an accessory's Japanese name to pick the row (ColorChangePresenter.SetButton).
// With the English on screen nothing matched, and every accessory landed on the same row. So the game
// itself is handed back the Japanese it set: TMP_Text.get_text returns it while the component still
// shows the translation given for it. What's drawn is unchanged. A component whose text was changed
// since (by the game) gets its real text. Native code (CModule): the getter must stay cheap.
const OWN_SLOTS = 16384;          // power of two
const OWN_C = `
#include <gum/guminterceptor.h>

typedef struct { gpointer volatile comp; gpointer volatile tr; gpointer volatile src; } Entry;
extern Entry table[];
extern volatile gint active;
extern volatile gint passthrough;
/* every variable this code writes is handed in from outside: a CModule's own static variables
   are read-only on Windows (writing one faults), which once switched translation off */
extern volatile guint victim;
#define SLOTS ${OWN_SLOTS}
#define WAYS 8

typedef struct { gpointer self; } State;

static guint slot_of (gpointer p) { return (guint) ((((guint64) p) >> 4) & (SLOTS - 1)); }

/* System.String: length (int32) at 0x10, UTF-16 characters at 0x14 */
static gboolean same_text (gpointer a, gpointer b) {
  if (a == b) return TRUE;
  if (a == NULL || b == NULL) return FALSE;
  gint32 n = *(gint32 *) ((guint8 *) a + 0x10);
  if (n != *(gint32 *) ((guint8 *) b + 0x10)) return FALSE;
  guint16 * x = (guint16 *) ((guint8 *) a + 0x14);
  guint16 * y = (guint16 *) ((guint8 *) b + 0x14);
  for (gint32 i = 0; i < n; i++) if (x[i] != y[i]) return FALSE;
  return TRUE;
}

void onEnter (GumInvocationContext * ic) {
  State * s = GUM_IC_GET_INVOCATION_DATA (ic, State);
  s->self = gum_invocation_context_get_nth_argument (ic, 0);
}

void onLeave (GumInvocationContext * ic) {
  if (!active || passthrough) return;
  State * s = GUM_IC_GET_INVOCATION_DATA (ic, State);
  gpointer ret = gum_invocation_context_get_return_value (ic);
  if (ret == NULL || s->self == NULL) return;
  guint h = slot_of (s->self);
  for (guint i = 0; i < WAYS; i++) {
    Entry * e = &table[(h + i) & (SLOTS - 1)];
    if (e->comp == s->self) {
      gpointer tr = e->tr, src = e->src;
      if (e->comp == s->self && src != NULL && same_text (ret, tr))
        gum_invocation_context_replace_return_value (ic, src);
      return;
    }
  }
}

/* called from the hook's own code (the game's main thread) */
void sntl_own (gpointer comp, gpointer tr, gpointer src) {
  guint h = slot_of (comp);
  Entry * slot = NULL;
  for (guint i = 0; i < WAYS; i++) {
    Entry * e = &table[(h + i) & (SLOTS - 1)];
    if (e->comp == comp) { slot = e; break; }
    if (slot == NULL && e->comp == NULL) slot = e;
  }
  if (slot == NULL) {         /* all ways taken (components that were destroyed stay listed): replace one */
    guint v = victim;
    victim = v + 1;
    slot = &table[(h + (v % WAYS)) & (SLOTS - 1)];
  }
  slot->comp = NULL;          /* readers on other threads never see a half-written entry */
  slot->tr = tr;
  slot->src = src;
  slot->comp = comp;
}
`;
const ownership = { own: null, table: null, active: null, passthrough: null, victim: null, kinds: new Set() };

function bindOwnership(kind) {
  const k = kinds[kind];
  if (k === undefined) return;
  try {
    if (ownership.own === null) {
      ownership.table = Memory.alloc(OWN_SLOTS * 3 * Process.pointerSize);
      ownership.active = Memory.alloc(4);
      ownership.passthrough = Memory.alloc(4);
      ownership.victim = Memory.alloc(4);
      ownership.active.writeS32(1);
      ownership.cm = new CModule(OWN_C, { table: ownership.table, active: ownership.active,
                                          passthrough: ownership.passthrough, victim: ownership.victim });
      ownership.own = new NativeFunction(ownership.cm.sntl_own, 'void', ['pointer', 'pointer', 'pointer']);
    }
    Interceptor.attach(codePtr(k.getMi), ownership.cm);
    ownership.kinds.add(kind);
    log('hooked', { label: kind + ' get_text (the game reads back its Japanese)' });
  } catch (e) {
    log('hook-missing', { label: kind + ' get_text (the game reads back its Japanese): ' + e });
  }
}

// the component now shows `tr` (an English string object) for the game's `source`. If this ever
// fails, only this feature stops (the game reads the English back, as before 1.3.0): never the
// translation itself.
function own(kind, obj, source, tr) {
  if (ownership.own === null || !ownership.kinds.has(kind)) return;
  try {
    ownership.own(obj, tr, strObj(source));
  } catch (e) {
    ownership.own = null;
    ownership.active.writeS32(0);
    log('error', { where: 'own (turned off; translation continues)', message: String(e && e.stack || e) });
  }
}

// the component's real text (the hook's own reads must see what's on screen)
function currentText(k, obj) {
  if (ownership.passthrough === null) return readStr(k.get(obj, k.getMi));
  ownership.passthrough.writeS32(1);
  try { return readStr(k.get(obj, k.getMi)); } finally { ownership.passthrough.writeS32(0); }
}

function fit(kind, obj, source) {
  if (!fitEnabled) return;
  const f = fitters[kind];
  if (f === undefined) return;
  try { f(obj, source); } catch (e) { fail('fit', e); }
}

function alive(obj, kind) {
  if (!kinds[kind].unityObject) return true;          // UI Toolkit elements are plain managed objects
  if (cachedPtrOffset < 0) return false;
  return !obj.add(cachedPtrOffset).readPointer().isNull();
}

function applyReady() {
  if (ready.length === 0 || !enabled) return;
  const batch = ready.splice(0, 256);
  for (const source of batch) {
    const list = waiting.get(source);
    waiting.delete(source);
    if (list === undefined) continue;
    const t = lookup(source);
    for (const w of list) {
      try {
        const obj = api.gchandle_get_target(w.h);
        if (t === undefined || obj.isNull() || !alive(obj, w.k)) continue;
        const k = kinds[w.k];
        if (currentText(k, obj) !== source) continue;   // the component moved on
        if (w.k === 'tmp') remember(obj, source, t);
        k.set(obj, strObj(t), k.setMi);
        own(w.k, obj, source, strObj(t));
        stats.applied++;
        fit(w.k, obj, source);
      } catch (e) {
        fail('apply', e);
      } finally {
        api.gchandle_free(w.h);
      }
    }
  }
}

// ---------- story text (the game's own typewriter) ----------
// Story lines go through Neon.ADVMessagePlayable.SetText / Neon.ADVNovelText.SetText, which put the line
// in its text box and build a character map from it; the typewriter then fades in that many characters
// (SetTextPercent -> SetTextAlpha). Given the Japanese, an English translation would stop after as many
// characters as the Japanese has ("Modern" for "Modern Japan."). So the translation is handed to SetText
// itself: the game maps and types out the English. A line not known yet is set again, in English, when
// its live translation arrives, if it's still the line showing.
const advLast = new Map();       // story component -> the last line given to its SetText
const advWaiting = new Map();    // Japanese line -> [{h: weak gchandle, call, mi}]
const advReady = [];             // Japanese lines whose translation arrived (main thread re-sets them)

// English story lines are laid out by the box's word wrap. The Japanese line breaks were placed for
// Japanese (about 28 characters a line): kept in English they split sentences in odd places, or leave
// a lone "." or an empty line behind ("…what the Ninja Association is,<br>.").
function storyText(t) {
  if (t.indexOf('<br') < 0 && t.indexOf('\n') < 0) return t;
  return t.replace(/[ \t]*(?:<br\s*\/?>|\r?\n)[ \t]*(?=[.!?,…。！？、」』）)]|$)/gi, '')   // a break before punctuation or at the end
          .replace(/[ \t]*(?:<br\s*\/?>|\r?\n)[ \t]*/gi, ' ')
          .replace(/[,、]([.!?。！？])/g, '$1');
}

function fieldOffset(klass, name) {
  if (klass === null) return -1;
  const f = api.class_get_field_from_name(klass, Memory.allocUtf8String(name));
  return f.isNull() ? -1 : Number(api.field_get_offset(f));
}

// The story component's own text box (TextMeshProUGUI), reached through its fields; null if missing.
function storyTextBox(obj, path) {
  let o = obj;
  for (const off of path) {
    if (off < 0 || o.isNull()) return null;
    o = o.add(off).readPointer();
  }
  return o.isNull() || cachedPtrOffset < 0 || o.add(cachedPtrOffset).readPointer().isNull() ? null : o;
}

function hookStoryText(image, ns, name, path) {
  const label = ns + '.' + name + '.SetText (story typing)';
  const mi = findMethod(findClass(image, ns, name), 'SetText', ['System.String']);
  if (mi === null) { log('hook-missing', { label: label }); return; }
  const call = new NativeFunction(codePtr(mi), 'void', ['pointer', 'pointer', 'pointer']);
  // the game puts the English in the box itself, so wrapping/shrinking long lines is done here: before
  // its SetText (which lays the line out) and again after it, in case it set the box back
  const fitBox = (obj, source) => { const box = storyTextBox(obj, path); if (box !== null) fit('tmp', box, source); };
  attachOnce(mi, label, {
    onEnter(args) {
      this.fitted = null;
      try {
        const s = readStr(args[1]);
        const key = args[0].toString();
        if (advLast.size >= 2000) advLast.delete(advLast.keys().next().value);
        advLast.set(key, s);
        if (!enabled || s === null || !JP.test(s) || mostlyLatin(s)) return;
        const found = lookup(s);
        if (found !== undefined) {
          const t = storyText(found);
          args[1] = strObj(t);
          advLast.set(key, t);
          fitBox(args[0], s);
          this.fitted = [args[0], s];
          stats.story++;
          return;
        }
        let list = advWaiting.get(s);
        if (list === undefined) {
          if (advWaiting.size >= 500) {
            const oldest = advWaiting.keys().next().value;
            for (const w of advWaiting.get(oldest)) api.gchandle_free(w.h);
            advWaiting.delete(oldest);
          }
          list = [];
          advWaiting.set(s, list);
        }
        if (list.length < 8) list.push({ h: api.gchandle_new_weakref(args[0], 0), call: call, mi: mi, key: key, fitBox: fitBox });
        if (!reported.has(s)) {
          reported.add(s);
          log('miss', { text: s, via: label, comp: key });
        }
      } catch (e) { fail(label, e); }
    },
    onLeave() {
      if (this.fitted === null || this.fitted === undefined) return;
      try { fitBox(this.fitted[0], this.fitted[1]); } catch (e) { fail(label, e); }
    },
  });
}

function applyStoryReady() {
  if (advReady.length === 0 || !enabled) return;
  for (const source of advReady.splice(0, 64)) {
    const list = advWaiting.get(source);
    advWaiting.delete(source);
    if (list === undefined) continue;
    const found = lookup(source);
    const t = found === undefined ? undefined : storyText(found);
    for (const w of list) {
      try {
        const obj = api.gchandle_get_target(w.h);
        if (t === undefined || obj.isNull() || cachedPtrOffset < 0 || obj.add(cachedPtrOffset).readPointer().isNull()) continue;
        if (advLast.get(w.key) !== source) continue;          // it has moved on to another line
        w.fitBox(obj, source);
        w.call(obj, strObj(t), w.mi);                          // types the line out again, in English
        w.fitBox(obj, source);
        advLast.set(w.key, t);
        stats.applied++;
      } catch (e) {
        fail('story', e);
      } finally {
        api.gchandle_free(w.h);
      }
    }
  }
}

// ---------- hooks ----------
const hookedAddrs = new Set();

function attachOnce(mi, label, callbacks) {
  // testing only: a copy of this file that starts with `var SNTL_SKIP = ['part of a label', ...];`
  if (typeof SNTL_SKIP !== 'undefined' && SNTL_SKIP.some((p) => label.indexOf(p) >= 0)) {
    log('hook-skipped', { label: label });
    return false;
  }
  const addr = codePtr(mi);
  const key = addr.toString();
  if (hookedAddrs.has(key)) { log('hooked', { label: label, shared: true }); return true; }
  hookedAddrs.add(key);
  Interceptor.attach(addr, callbacks);
  log('hooked', { label: label, rva: '0x' + addr.sub(ga.base).toString(16) });
  return true;
}

function hookSetter(kind, label, mi) {
  if (mi === null) { log('hook-missing', { label: label }); return false; }
  return attachOnce(mi, label, {
    onEnter(args) {
      this.fitLater = null;
      try {
        const s = readStr(args[1]);
        const r = handleText(label, kind, args[0], s);
        if (r !== null) { args[1] = r; own(kind, args[0], s, r); this.fitLater = [args[0], s]; }
      } catch (e) { fail(label, e); }
    },
    // after the setter: the component holds the English then, so its width can be measured
    onLeave() {
      if (this.fitLater === null || this.fitLater === undefined) return;
      try { fit(kind, this.fitLater[0], this.fitLater[1]); } catch (e) { fail(label, e); }
    },
  });
}

function hookEnable(kind, label, mi) {
  if (mi === null) { log('hook-missing', { label: label }); return false; }
  return attachOnce(mi, label, {
    onEnter(args) { this.self = args[0]; },
    onLeave() {
      try {
        const k = kinds[kind];
        const s = currentText(k, this.self);
        const r = handleText(label, kind, this.self, s);
        if (r !== null) { k.set(this.self, r, k.setMi); own(kind, this.self, s, r); fit(kind, this.self, s); }
      } catch (e) { fail(label, e); }
    },
  });
}

function defineKind(kind, klass, unityObject) {
  const getMi = findMethod(klass, 'get_text', []);
  const setMi = findMethod(klass, 'set_text', ['System.String']);
  if (getMi === null || setMi === null) return null;
  kinds[kind] = {
    get: new NativeFunction(codePtr(getMi), 'pointer', ['pointer', 'pointer']), getMi: getMi,
    set: new NativeFunction(codePtr(setMi), 'void', ['pointer', 'pointer', 'pointer']), setMi: setMi,
    unityObject: unityObject,
  };
  return setMi;
}

function installHooks() {
  const core = findImage('UnityEngine.CoreModule.dll');
  const tmp = findImage('Unity.TextMeshPro.dll');
  const ugui = findImage('UnityEngine.UI.dll');
  const uie = findImage('UnityEngine.UIElementsModule.dll');

  const uObj = findClass(core, 'UnityEngine', 'Object');
  const f = uObj && api.class_get_field_from_name(uObj, Memory.allocUtf8String('m_CachedPtr'));
  if (f && !f.isNull()) cachedPtrOffset = Number(api.field_get_offset(f));

  // Required: TextMeshPro, which carries the game's UI text.
  const tmpText = findClass(tmp, 'TMPro', 'TMP_Text');
  const tmpSet = tmpText && defineKind('tmp', tmpText, true);
  if (!tmpSet || cachedPtrOffset < 0) {
    enabled = false;
    log('disabled', { reason: 'required TextMeshPro methods or UnityEngine.Object.m_CachedPtr not found: incompatible build' });
    return;
  }
  hookSetter('tmp', 'TMP_Text.set_text', tmpSet);
  hookSetter('tmp', 'TMP_Text.SetText(string,bool)', findMethod(tmpText, 'SetText', ['System.String', 'System.Boolean']));
  hookSetter('tmp', 'TMP_Text.SetText(string)', findMethod(tmpText, 'SetText', ['System.String']));
  hookEnable('tmp', 'TextMeshProUGUI.OnEnable', findMethod(findClass(tmp, 'TMPro', 'TextMeshProUGUI'), 'OnEnable', []));
  hookEnable('tmp', 'TextMeshPro.OnEnable', findMethod(findClass(tmp, 'TMPro', 'TextMeshPro'), 'OnEnable', []));
  // TextMeshPro only: uGUI's Text.get_text is a one-line getter whose code IL2CPP may share with other
  // getters of the same shape, so hooking it would slow down unrelated code
  bindOwnership('tmp');
  // Typed-out story lines: the game's own typewriter (TypingText / UpdateMaxVisibleCharacters) writes the
  // visible-character count straight into the field, one step per Japanese character, without the
  // property setter. So the count is scaled where TextMeshPro builds the text's geometry, only for that
  // build, and put back afterwards: the game's own counter is never disturbed.
  const mvcField = api.class_get_field_from_name(tmpText, Memory.allocUtf8String('m_maxVisibleCharacters'));
  const mvcOffset = mvcField !== null && !mvcField.isNull() ? Number(api.field_get_offset(mvcField)) : -1;
  let revealHooks = 0;
  for (const cls of ['TextMeshProUGUI', 'TextMeshPro']) {
    const gen = mvcOffset >= 0 ? findMethod(findClass(tmp, 'TMPro', cls), 'GenerateTextMesh', []) : null;
    if (gen === null) continue;
    attachOnce(gen, cls + '.GenerateTextMesh (typed-out lines)', {
      onEnter(args) {
        this.restore = null;
        try {
          if (shown.size === 0) return;
          const field = args[0].add(mvcOffset);
          const n = field.readS32();
          const out = revealCount(args[0], n);
          if (out !== n) { field.writeS32(out); this.restore = [field, n]; stats.revealed++; }
        } catch (e) { fail('reveal', e); }
      },
      onLeave() {
        if (this.restore !== null) {
          try { this.restore[0].writeS32(this.restore[1]); } catch (e) { fail('reveal', e); }
        }
      },
    });
    revealHooks++;
  }
  if (revealHooks === 0) {
    log('hook-missing', { label: 'TextMeshPro GenerateTextMesh: long translations of typed-out lines may stop early' });
  }
  // the game's story typewriter (game-specific classes; missing ones are only logged)
  const game = findImage('Assembly-CSharp.dll');
  if (game !== null) {
    // dialogue: its TextMeshProUGUI is the field _textTMP; narration: textArea (CustomTextMeshPro) -> TextMeshPro
    hookStoryText(game, 'Neon', 'ADVMessagePlayable',
                  [fieldOffset(findClass(game, 'Neon', 'ADVMessagePlayable'), '_textTMP')]);
    hookStoryText(game, 'Neon', 'ADVNovelText',
                  [fieldOffset(findClass(game, 'Neon', 'ADVNovelText'), 'textArea'),
                   fieldOffset(findClass(game, 'Neon.UI', 'CustomTextMeshPro'), 'TextMeshPro')]);
  }

  // Optional: legacy uGUI Text and UI Toolkit.
  const uText = findClass(ugui, 'UnityEngine.UI', 'Text');
  const uSet = uText && defineKind('ugui', uText, true);
  if (uSet) {
    hookSetter('ugui', 'UI.Text.set_text', uSet);
    hookEnable('ugui', 'UI.Text.OnEnable', findMethod(uText, 'OnEnable', []));
  }
  try { bindFitters(tmpText, uSet ? uText : null); } catch (e) { fail('fit-bind', e); }

  const teClass = findClass(uie, 'UnityEngine.UIElements', 'TextElement');
  const teSet = teClass && defineKind('uie', teClass, false);
  if (teSet) hookSetter('uie', 'UIElements.TextElement.set_text', teSet);

  // Window size (optional, when the player resizes the window): the game's own resolution call.
  try {
    const srMi = findMethod(findClass(core, 'UnityEngine', 'Screen'), 'SetResolution',
                            ['System.Int32', 'System.Int32', 'UnityEngine.FullScreenMode']);
    if (srMi !== null) {
      const f = new NativeFunction(codePtr(srMi), 'void', ['int', 'int', 'int', 'pointer']);
      setResolution = (w, h, mode) => f(w, h, mode, srMi);
    }
  } catch (e) { setResolution = null; }

  // Main-thread tick: apply translations that arrived since the last frame (and a new window size).
  const tick = findMethod(findClass(ugui, 'UnityEngine.UI', 'CanvasUpdateRegistry'), 'PerformUpdate', []);
  if (tick !== null) {
    attachOnce(tick, 'CanvasUpdateRegistry.PerformUpdate (tick)', {
      onEnter() {
        try { applyReady(); applyStoryReady(); } catch (e) { fail('tick', e); }
        if (pendingResolution !== null && setResolution !== null) {
          const [w, h, mode] = pendingResolution;
          pendingResolution = null;
          try { setResolution(w, h, mode); log('resolution', { width: w, height: h, fullscreen: mode === 1 }); } catch (e) { fail('resolution', e); }
        }
      },
    });
  } else {
    log('hook-missing', { label: 'CanvasUpdateRegistry.PerformUpdate (tick): live results apply on the next text change only' });
  }
  log('ready', { dict: dict.size, kinds: Object.keys(kinds), cachedPtrOffset: cachedPtrOffset });
}

// ---------- a window like any window (option) ----------
// The engine un-maximizes its own window (ShowWindow SW_RESTORE) when it isn't drawing at the
// maximized size, and centres it on the monitor whenever its resolution changes: the player saw it
// zoom in, out, and back in a moment later, 24 px under the taskbar, and a window they had moved jump
// back to the middle. While the window is maximized those calls of the engine are made harmless;
// otherwise the engine still resizes its window, but where it is. Only a window with its title bar:
// the engine's own full screen (no title bar, or a frame change) is left to it. The player's own
// maximize, restore and moves are Windows' and don't come through here. The engine's calls on the
// window are logged (a few lines, only when the window changes; at most 20 a minute).
let keeperOn = false;
function keepWindow() {
  if (keeperOn || !WINDOWS) return;
  keeperOn = true;
  const user32 = name => Module.getExportByName('user32.dll', name);
  const isZoomed = new NativeFunction(user32('IsZoomed'), 'int', ['pointer']);
  const getStyle = new NativeFunction(user32('GetWindowLongPtrW'), 'pointer', ['pointer', 'int']);
  const engine = Process.findModuleByName('UnityPlayer.dll');
  const fromEngine = ra => engine !== null && ra.compare(engine.base) >= 0 && ra.compare(engine.base.add(engine.size)) < 0;
  const ours = h => gameWindow !== null && h.equals(gameWindow);
  let lines = 0, minute = 0;
  const note = data => {
    const now = Date.now();
    if (now - minute > 60000) { minute = now; lines = 0; }
    if (lines++ < 20) log('window', data);
  };
  Interceptor.attach(user32('ShowWindow'), {
    onEnter(a) {   // SW_SHOWNORMAL (1) / SW_RESTORE (9) -> SW_SHOWNA (8): shown as it is
      if (!ours(a[0])) return;
      const cmd = a[1].toInt32(), zoomed = isZoomed(a[0]) !== 0, kept = zoomed && (cmd === 1 || cmd === 9);
      if (kept) a[1] = ptr(8);
      note({ call: 'ShowWindow', cmd: cmd, maximized: zoomed, engine: fromEngine(this.returnAddress), kept: kept });
    },
  });
  Interceptor.attach(user32('SetWindowPos'), {
    onEnter(a) {
      if (!ours(a[0])) return;
      const flags = a[6].toInt32(), zoomed = isZoomed(a[0]) !== 0, byEngine = fromEngine(this.returnAddress);
      const titled = (getStyle(a[0], -16).toInt32() & 0xC00000) === 0xC00000;   // GWL_STYLE & WS_CAPTION
      let add = 0;
      if (zoomed) add = 0x3;                                                   // + SWP_NOSIZE | SWP_NOMOVE
      else if (byEngine && titled && !(flags & 0x20)) add = 0x2;              // + SWP_NOMOVE (no frame change)
      if (add) a[6] = ptr(flags | add);
      note({ call: 'SetWindowPos', x: a[2].toInt32(), y: a[3].toInt32(), w: a[4].toInt32(), h: a[5].toInt32(),
             flags: flags, maximized: zoomed, engine: byEngine, kept: add === 0x3 ? 'place and size' : add ? 'place' : false });
    },
  });
  log('window', { keepMaximized: true });
}

// ---------- host messages ----------
function onMessage(msg) {
  try {
    if (msg.type === 'dict') {
      for (const [s, t] of msg.entries) addEntry(s, t);
    } else if (msg.type === 'tr') {
      addEntry(msg.source, msg.translation);
      if (waiting.has(msg.source)) ready.push(msg.source);
      if (advWaiting.has(msg.source)) advReady.push(msg.source);
      // a template result can satisfy other waiting texts too
      if (msg.source.indexOf('{') >= 0) for (const s of waiting.keys()) { if (s !== msg.source && lookup(s) !== undefined) ready.push(s); }
    } else if (msg.type === 'config') {
      if (typeof msg.fit === 'boolean') fitEnabled = msg.fit;
      if (typeof msg.webviewArgs === 'string') {
        // The game's in-game web pages (WebView2) read their browser switches from this variable when
        // the browser starts: the app uses it to reach and translate those pages (localhost only).
        const setEnv = new NativeFunction(Module.getExportByName('kernel32.dll', 'SetEnvironmentVariableW'),
                                          'int', ['pointer', 'pointer']);
        setEnv(Memory.allocUtf16String('WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS'), Memory.allocUtf16String(msg.webviewArgs));
      }
    } else if (msg.type === 'resolution') {
      // FullScreenMode: 1 = FullScreenWindow (the engine's borderless full screen), 3 = Windowed
      const w = msg.width | 0, h = msg.height | 0, mode = msg.mode === 'fullscreen' ? 1 : 3;
      if (w >= 320 && h >= 180 && w <= 16384 && h <= 16384) pendingResolution = [w, h, mode];
    } else if (msg.type === 'window') {
      if (WINDOWS && msg.hwnd) { gameWindow = ptr(msg.hwnd); keepWindow(); }
    } else if (msg.type === 'disable') {
      disable('requested by launcher');
    }
  } catch (e) { fail('message', e); }
  recv(onMessage);
}
recv(onMessage);

setInterval(() => log('stats', { hit: stats.hit, miss: stats.miss, applied: stats.applied, errors: stats.errors, fitted: stats.fitted, revealed: stats.revealed, story: stats.story, named: named.length, dict: dict.size, waiting: waiting.size }), 2000);

// ---------- bootstrap ----------
let installed = false;
function installOnce(where) {
  if (installed) return;
  installed = true;
  try { installHooks(); } catch (e) { enabled = false; log('disabled', { reason: 'install failed: ' + e }); }
}

function onGameAssembly(mod) {
  ga = mod;
  api = bindApi();
  for (const name of ['il2cpp_init', 'il2cpp_init_utf16']) {
    const p = Module.findExportByName(ga.name, name);
    if (p !== null) Interceptor.attach(p, { onLeave() { installOnce(name); } });
  }
}

// Android: the dictionary file named in the gadget's config (no host sends one)
function readTextFile(path) {
  if (typeof File !== 'undefined' && typeof File.readAllText === 'function') return File.readAllText(path);
  const libc = (n, r, a) => new NativeFunction(Module.getExportByName(null, n), r, a);
  const fopen = libc('fopen', 'pointer', ['pointer', 'pointer']), fclose = libc('fclose', 'int', ['pointer']);
  const fread = libc('fread', 'size_t', ['pointer', 'size_t', 'size_t', 'pointer']);
  const f = fopen(Memory.allocUtf8String(path), Memory.allocUtf8String('rb'));
  if (f.isNull()) throw new Error('cannot open ' + path);
  const chunks = [], buf = Memory.alloc(65536);
  try {
    for (;;) {
      const n = Number(fread(buf, 1, 65536, f));
      if (n <= 0) break;
      chunks.push(buf.readByteArray(n));
    }
  } finally { fclose(f); }
  let total = 0;
  for (const c of chunks) total += c.byteLength;
  const all = new Uint8Array(total);
  let at = 0;
  for (const c of chunks) { all.set(new Uint8Array(c), at); at += c.byteLength; }
  return Memory.alloc(total + 1).writeByteArray(all.buffer).readUtf8String(total);
}

if (!HOSTED) {
  rpc.exports.init = function (stage, parameters) {
    const path = parameters && parameters.dict;
    if (!path) return;
    try {
      logFile = new File(path.substring(0, path.lastIndexOf('/')) + '/hook.log', 'w');
      for (const l of logEarly) logFile.write(l + '\n');
      logFile.flush();
    } catch (e) { logFile = null; }
    logEarly = [];
    try {
      const entries = JSON.parse(readTextFile(path));
      for (const [s, t] of entries) addEntry(s, t);
      log('dictionary', { entries: dict.size, path: path });
    } catch (e) {
      log('error', { where: 'dictionary', message: String(e), path: path });   // the game shows Japanese
    }
  };
}

const already = Process.findModuleByName(GAME_MODULE);
if (already !== null && !WINDOWS) {
  // Android: the launcher loads this before the engine starts IL2CPP, so il2cpp_init's return installs
  // the hooks, on the thread that started IL2CPP. No polling from this script's own thread: it ran
  // into IL2CPP while it was still starting (corlib is set early in il2cpp_init) and the game froze
  // with its threads paused for a garbage collection.
  onGameAssembly(already);
  // Loaded into a game that's already running (rooted device, attached after it started): IL2CPP is
  // up, so this thread registers with it while the hooks go in, then leaves again. Left registered,
  // the garbage collector waited for it at its next collection (this thread can't answer its pause
  // signal) and the game froze on the title screen. The hooks themselves run on the game's threads.
  if (!fn('il2cpp_get_corlib', 'pointer', [])().isNull()) {
    try {
      const thread = fn('il2cpp_thread_attach', 'pointer', ['pointer'])(api.domain_get());
      try { installOnce('running'); }
      finally { fn('il2cpp_thread_detach', 'void', ['pointer'])(thread); }
    } catch (e) { log('error', { where: 'attach', message: String(e) }); }
  }
} else if (already !== null) {
  // Attached after GameAssembly loaded. If il2cpp_init hasn't run yet the hook below catches it;
  // otherwise poll il2cpp_get_corlib, a side-effect-free getter that stays NULL until init
  // (il2cpp_domain_get must not be polled: it creates the domain if it doesn't exist yet).
  onGameAssembly(already);
  const corlib = fn('il2cpp_get_corlib', 'pointer', []);
  const poll = setInterval(() => {
    try {
      if (installed) { clearInterval(poll); return; }
      if (!corlib().isNull() && findImage('Unity.TextMeshPro.dll') !== null) { clearInterval(poll); installOnce('late'); }
    } catch (e) { /* still initialising */ }
  }, 100);
} else if (WINDOWS) {
  Interceptor.attach(Module.getExportByName('kernelbase.dll', 'LoadLibraryExW'), {
    onEnter(args) { this.path = args[0].isNull() ? '' : args[0].readUtf16String(); },
    onLeave() {
      if (ga === null && this.path && this.path.toLowerCase().endsWith('gameassembly.dll')) {
        const m = Process.findModuleByName('GameAssembly.dll');
        if (m !== null) onGameAssembly(m);
      }
    },
  });
} else {
  // Android, loaded before the game's libil2cpp.so: in the game's own process (rooted device) Unity
  // loads it with plain dlopen, the system's library loader with android_dlopen_ext
  for (const name of ['android_dlopen_ext', 'dlopen']) {
    const p = Module.findExportByName(null, name);
    if (p === null) continue;
    Interceptor.attach(p, {
      onEnter(args) { this.path = args[0].isNull() ? '' : args[0].readUtf8String(); },
      onLeave() {
        if (ga === null && this.path && this.path.endsWith('libil2cpp.so')) {
          const m = Process.findModuleByName(GAME_MODULE);
          log('il2cpp-loaded', { via: name, found: m !== null });
          if (m !== null) onGameAssembly(m);
        }
      },
    });
  }
}
log('agent-loaded', { frida: Frida.version });
