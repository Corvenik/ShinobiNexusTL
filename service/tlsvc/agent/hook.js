'use strict';
// Shinobi NEXUS live text hook (Frida 16). Only exported il2cpp_* functions, resolved by name;
// no hardcoded offsets (MethodInfo->methodPointer at +0 is checked against GameAssembly's range,
// field offsets come from il2cpp_field_get_offset). It never touches integrity checks.
//
// host -> agent : {type:'dict', entries:[[src,en],...]}  {type:'tr', source, translation}
//                 {type:'disable'}  {type:'config', fit:bool, webviewArgs:string}
// agent -> host : {kind:'ready'|'hooked'|'hook-missing'|'miss'|'stats'|'error'|'disabled', ...}

const JP = /[぀-ヿ㐀-鿿ｦ-ﾟ]/;
const DIGITS = /[0-9０-９]+(?:[.,][0-9０-９]+)*/g;
const MAX_WAITERS_PER_TEXT = 32;
const MAX_WAITING_TEXTS = 4000;
const MAX_ERRORS = 50;

const dict = new Map();          // exact Japanese -> English (templates are keys with {n})
const strObjs = new Map();       // English -> Il2CppString* (held by a strong GC handle)
const waiting = new Map();       // Japanese -> [{h: weak gchandle, k: kind}]
const ready = [];                // Japanese sources whose translation arrived (main thread applies)
const reported = new Set();      // misses already sent this session
const stats = { hit: 0, miss: 0, applied: 0, errors: 0, fitted: 0 };
let enabled = true;
let fitEnabled = true;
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

function lookup(s) {
  let t = dict.get(s);
  if (t !== undefined) return t;
  const n = s.indexOf('\r') >= 0 ? s.replace(/\r\n/g, '\n') : s;
  if (n !== s && (t = dict.get(n)) !== undefined) return t;
  const trimmed = n.trim();
  if (trimmed !== n && (t = dict.get(trimmed)) !== undefined) return t;
  const tp = templatize(n);
  if (tp !== null && (t = dict.get(tp.t)) !== undefined) return fill(t, tp.nums);
  return undefined;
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

function handleText(via, kind, self, s) {
  // Returns the English string object to use, or null to leave the text as is.
  if (!enabled || s === null || s.length === 0 || !JP.test(s)) return null;
  const t = lookup(s);
  if (t !== undefined) { stats.hit++; return strObj(t); }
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
// Components where the game already uses auto-size are left alone. Missing members = no fitting.
const FIT_MIN = 0.65;

function needsWrap(source) { return source.indexOf('\n') >= 0 || source.length > 20; }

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
    const getWrap = nf(tmpText, 'get_textWrappingMode', [], 'int', ['pointer', 'pointer']);
    const setWrap = nf(tmpText, 'set_textWrappingMode', ['TMPro.TextWrappingModes'], 'void', ['pointer', 'int', 'pointer']);
    if (getAuto && setAuto && getSize && setMin && setMax) {
      fitters.tmp = (obj, source) => {
        if (getAuto(obj)) return;
        if (getWrap && setWrap && needsWrap(source) && getWrap(obj) === 0) setWrap(obj, 1);   // NoWrap -> Normal
        const size = getSize(obj);
        if (!(size > 0)) return;
        setMax(obj, size);
        setMin(obj, Math.max(6, Math.round(size * FIT_MIN)));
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
    const getH = nf(uText, 'get_horizontalOverflow', [], 'int', ['pointer', 'pointer']);
    const setH = nf(uText, 'set_horizontalOverflow', ['UnityEngine.HorizontalWrapMode'], 'void', ['pointer', 'int', 'pointer']);
    if (getBest && setBest && getSize && setMin && setMax) {
      fitters.ugui = (obj, source) => {
        if (getBest(obj)) return;
        if (getH && setH && needsWrap(source) && getH(obj) === 1) setH(obj, 0);   // Overflow -> Wrap
        const size = getSize(obj);
        if (!(size > 0)) return;
        setMax(obj, size);
        setMin(obj, Math.max(6, Math.round(size * FIT_MIN)));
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

  // Main-thread tick: apply translations that arrived since the last frame.
  const tick = findMethod(findClass(ugui, 'UnityEngine.UI', 'CanvasUpdateRegistry'), 'PerformUpdate', []);
  if (tick !== null) {
    attachOnce(tick, 'CanvasUpdateRegistry.PerformUpdate (tick)', {
      onEnter() { try { applyReady(); } catch (e) { fail('tick', e); } },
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
      for (const [s, t] of msg.entries) dict.set(s, t);
    } else if (msg.type === 'tr') {
      dict.set(msg.source, msg.translation);
      if (waiting.has(msg.source)) ready.push(msg.source);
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
    } else if (msg.type === 'disable') {
      enabled = false;
      log('disabled', { reason: 'requested by launcher' });
    }
  } catch (e) { fail('message', e); }
  recv(onMessage);
}
recv(onMessage);

setInterval(() => log('stats', { hit: stats.hit, miss: stats.miss, applied: stats.applied, errors: stats.errors, fitted: stats.fitted, dict: dict.size, waiting: waiting.size }), 2000);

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
