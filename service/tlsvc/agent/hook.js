'use strict';
// Shinobi NEXUS live text hook (Frida 16). Only exported il2cpp_* functions, resolved by name;
// no hardcoded offsets (MethodInfo->methodPointer at +0 is checked against GameAssembly's range,
// field offsets come from il2cpp_field_get_offset). It never touches integrity checks.
//
// host -> agent : {type:'dict', entries:[[src,en],...]}  {type:'tr', source, translation}
//                 {type:'disable'}  {type:'config', fit:bool, webviewArgs:string}
//                 {type:'resolution', width, height}: the player resized the window (option)
// agent -> host : {kind:'ready'|'hooked'|'hook-missing'|'miss'|'stats'|'error'|'disabled', ...}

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
const stats = { hit: 0, miss: 0, applied: 0, errors: 0, fitted: 0, revealed: 0, story: 0 };
let enabled = true;
let fitEnabled = true;
let setResolution = null;        // UnityEngine.Screen.SetResolution(int, int, FullScreenMode)
let pendingResolution = null;    // [width, height], applied on the main thread
const fitters = {};              // kind -> function(obj, source): make a translated text fit its box
let ga = null, api = null, cachedPtrOffset = -1;
const kinds = {};                // kind -> {get: NativeFunction, getMi, set: NativeFunction, setMi, unityObject}

function log(kind, data) { send(Object.assign({ kind: kind }, data || {})); }

function fail(where, e) {
  stats.errors++;
  if (stats.errors <= 5) log('error', { where: where, message: String(e && e.stack || e) });
  if (stats.errors >= MAX_ERRORS && enabled) {
    enabled = false;
    log('disabled', { reason: 'too many errors (' + stats.errors + ')' });
  }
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

function fill(tr, nums) {
  return tr.replace(/\{(\d+)\}/g, (m, i) => {
    i = parseInt(i, 10);
    return i < nums.length ? nums[i].replace(/[０-９]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xFEE0)) : m;
  });
}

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

function needsWrap(source) { return source.indexOf('\n') >= 0 || /<br\s*\/?>/i.test(source) || source.length > 20; }
function fitMin(source) { return (source.indexOf('\n') < 0 && visibleLength(source) <= 8) ? FIT_MIN_LABEL : FIT_MIN; }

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
    if (getAuto && setAuto && getSize && setMin && setMax) {
      fitters.tmp = (obj, source) => {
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
        if (readStr(k.get(obj, k.getMi)) !== source) continue;   // the component moved on
        if (w.k === 'tmp') remember(obj, source, t);
        k.set(obj, strObj(t), k.setMi);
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
      try {
        const s = readStr(args[1]);
        const r = handleText(label, kind, args[0], s);
        if (r !== null) { args[1] = r; fit(kind, args[0], s); }
      } catch (e) { fail(label, e); }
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
        const s = readStr(k.get(this.self, k.getMi));
        const r = handleText(label, kind, this.self, s);
        if (r !== null) { k.set(this.self, r, k.setMi); fit(kind, this.self, s); }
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
      setResolution = (w, h) => f(w, h, 3 /* FullScreenMode.Windowed */, srMi);
    }
  } catch (e) { setResolution = null; }

  // Main-thread tick: apply translations that arrived since the last frame (and a new window size).
  const tick = findMethod(findClass(ugui, 'UnityEngine.UI', 'CanvasUpdateRegistry'), 'PerformUpdate', []);
  if (tick !== null) {
    attachOnce(tick, 'CanvasUpdateRegistry.PerformUpdate (tick)', {
      onEnter() {
        try { applyReady(); applyStoryReady(); } catch (e) { fail('tick', e); }
        if (pendingResolution !== null && setResolution !== null) {
          const [w, h] = pendingResolution;
          pendingResolution = null;
          try { setResolution(w, h); log('resolution', { width: w, height: h }); } catch (e) { fail('resolution', e); }
        }
      },
    });
  } else {
    log('hook-missing', { label: 'CanvasUpdateRegistry.PerformUpdate (tick): live results apply on the next text change only' });
  }
  log('ready', { dict: dict.size, kinds: Object.keys(kinds), cachedPtrOffset: cachedPtrOffset });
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
      const w = msg.width | 0, h = msg.height | 0;
      if (w >= 320 && h >= 180 && w <= 16384 && h <= 16384) pendingResolution = [w, h];
    } else if (msg.type === 'disable') {
      enabled = false;
      log('disabled', { reason: 'requested by launcher' });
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

const already = Process.findModuleByName('GameAssembly.dll');
if (already !== null) {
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
} else {
  Interceptor.attach(Module.getExportByName('kernelbase.dll', 'LoadLibraryExW'), {
    onEnter(args) { this.path = args[0].isNull() ? '' : args[0].readUtf16String(); },
    onLeave() {
      if (ga === null && this.path && this.path.toLowerCase().endsWith('gameassembly.dll')) {
        const m = Process.findModuleByName('GameAssembly.dll');
        if (m !== null) onGameAssembly(m);
      }
    },
  });
}
log('agent-loaded', { frida: Frida.version });
