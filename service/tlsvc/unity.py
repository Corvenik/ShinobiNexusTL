"""Reading the game's downloaded data files (Unity asset bundles) for their text, without UnityPy.

The same format knowledge as the phone app's Kotlin reader (android/…/core: UnityFs, SerializedFile,
TypeTree), which is itself a port of UnityPy (MIT): read only, and only what finding text needs.

  bundle_texts(path) -> [{"kind", "asset", "path"/"key", "text"}]   records like the research scan
                                                                        (tools/scan_downloaded_text.py)

- UnityFS container, LZ4 blocks (the game uses no LZMA); blocks are unpacked only as far as needed:
  a file without MonoBehaviours or TextAssets is skipped after reading its type list.
- Serialized files of format 22+ (Unity 2022 and later), with type trees.
- MonoBehaviour fields are walked for Japanese strings; TextAssets are read as MessagePack-CSharp
  string sheets (plain, Lz4BlockArray, Lz4Block), other MessagePack, or plain text.
"""
import re
import struct

import lz4.block
import msgpack

JP = re.compile(r"[぀-ヿ㐀-鿿ｦ-ﾟ]")
MAX_STR = 20000
MONO_BEHAVIOUR, TEXT_ASSET = 114, 49

# Unity's built-in type tree strings, in the order of its common buffer (a name's offset is its
# position there, each name followed by a zero byte)
_COMMON_NAMES = (
    "AABB,AnimationClip,AnimationCurve,AnimationState,Array,Base,BitField,bitset,bool,char,ColorRGBA,"
    "Component,data,deque,double,dynamic_array,FastPropertyName,first,float,Font,GameObject,Generic Mono,"
    "GradientNEW,GUID,GUIStyle,int,list,long long,map,Matrix4x4f,MdFour,MonoBehaviour,MonoScript,"
    "m_ByteSize,m_Curve,m_EditorClassIdentifier,m_EditorHideFlags,m_Enabled,m_ExtensionPtr,m_GameObject,"
    "m_Index,m_IsArray,m_IsStatic,m_MetaFlag,m_Name,m_ObjectHideFlags,m_PrefabInternal,"
    "m_PrefabParentObject,m_Script,m_StaticEditorFlags,m_Type,m_Version,Object,pair,PPtr<Component>,"
    "PPtr<GameObject>,PPtr<Material>,PPtr<MonoBehaviour>,PPtr<MonoScript>,PPtr<Object>,PPtr<Prefab>,"
    "PPtr<Sprite>,PPtr<TextAsset>,PPtr<Texture>,PPtr<Texture2D>,PPtr<Transform>,Prefab,Quaternionf,Rectf,"
    "RectInt,RectOffset,second,set,short,size,SInt16,SInt32,SInt64,SInt8,staticvector,string,TextAsset,"
    "TextMesh,Texture,Texture2D,Transform,TypelessData,UInt16,UInt32,UInt64,UInt8,unsigned int,"
    "unsigned long long,unsigned short,vector,Vector2f,Vector3f,Vector4f,m_ScriptingClassIdentifier,"
    "Gradient,Type*,int2_storage,int3_storage,BoundsInt,m_CorrespondingSourceObject,m_PrefabInstance,"
    "m_PrefabAsset,FileSize,Hash128,RenderingLayerMask,fixed_array,EntityId")


def _common_map():
    out, off = {}, 0
    for name in _COMMON_NAMES.split(","):
        out[off] = name
        off += len(name) + 1
    return out


COMMON = _common_map()

_PRIM = {
    "SInt8": "b", "UInt8": "B", "char": "B", "bool": "?",
    "short": "h", "SInt16": "h", "unsigned short": "H", "UInt16": "H",
    "int": "i", "SInt32": "i", "unsigned int": "I", "UInt32": "I", "Type*": "I", "float": "f",
    "long long": "q", "SInt64": "q", "unsigned long long": "Q", "UInt64": "Q", "FileSize": "Q", "double": "d",
}
_SIZE = {k: struct.calcsize(v) for k, v in _PRIM.items()}


class Unsupported(Exception):
    pass


# ---------------------------------------------------------------- UnityFS container
class _Bundle:
    """The container's directory, with its data unpacked block by block on demand."""

    def __init__(self, f):
        self.f = f
        head = f.read(4096)
        if not head.startswith(b"UnityFS\0"):
            raise Unsupported("not a UnityFS bundle")
        p = 8
        version, = struct.unpack_from(">I", head, p)
        p = head.index(b"\0", p + 4) + 1          # player version
        p = head.index(b"\0", p) + 1              # engine version
        _size, csize, usize, flags = struct.unpack_from(">qIII", head, p)
        p += 20
        if flags & 0x400:
            raise Unsupported("encrypted bundle")
        if version >= 7:
            p = (p + 15) & ~15
        if flags & 0x80:                          # block info at the end
            f.seek(-csize, 2)
            info = f.read(csize)
        else:
            f.seek(p)
            info = f.read(csize)
            p += csize
        info = self._unpack(info, usize, flags)
        q = 16
        count, = struct.unpack_from(">i", info, q)
        q += 4
        self.blocks = []
        for _ in range(count):
            self.blocks.append(struct.unpack_from(">IIH", info, q))
            q += 10
        count, = struct.unpack_from(">i", info, q)
        q += 4
        self.nodes = []
        for _ in range(count):
            off, sz, fl = struct.unpack_from(">qqI", info, q)
            end = info.index(b"\0", q + 20)
            self.nodes.append((off, sz, fl, info[q + 20:end].decode("utf-8", "replace")))
            q = end + 1
        if flags & 0x200:
            p = (p + 15) & ~15
        self.data_at = p
        self.raw = bytearray()
        self.next_block = 0
        self.next_at = p

    @staticmethod
    def _unpack(buf, size, flags):
        kind = flags & 0x3F
        if kind == 0:
            return buf
        if kind in (2, 3):
            return lz4.block.decompress(buf, uncompressed_size=size)
        raise Unsupported(f"compression {kind}")

    def need(self, end):
        """Unpack blocks until the raw stream holds `end` bytes (or all of it)."""
        while len(self.raw) < end and self.next_block < len(self.blocks):
            u, c, fl = self.blocks[self.next_block]
            self.f.seek(self.next_at)
            self.raw += self._unpack(self.f.read(c), u, fl)
            self.next_at += c
            self.next_block += 1
        return len(self.raw) >= end


# ---------------------------------------------------------------- type trees
class TypeNode:
    __slots__ = ("type", "name", "level", "meta", "children", "has_string")

    def __init__(self, type_, name, level, meta):
        self.type, self.name, self.level, self.meta = type_, name, level, meta
        self.children = []
        self.has_string = False

    @property
    def aligned(self):
        return bool(self.meta & 0x4000)


def _parse_blob(buf, p, order, version):
    count, size = struct.unpack_from(order + "ii", buf, p)
    p += 8
    node_size = 32 if version >= 19 else 24
    strings = bytes(buf[p + count * node_size:p + count * node_size + size])

    def s(v):
        if not v & 0x80000000:
            e = strings.index(b"\0", v) if b"\0" in strings[v:] else len(strings)
            return strings[v:e].decode("utf-8", "replace")
        return COMMON.get(v & 0x7FFFFFFF, str(v & 0x7FFFFFFF))

    root = TypeNode("", "", -1, 0)
    stack, parent, prev = [], root, root
    for i in range(count):
        _ver, level, _tf, t, n, _bs, _idx, meta = struct.unpack_from(order + "hBBiiiii", buf, p + i * node_size)
        node = TypeNode(s(t), s(n), level, meta)
        if node.level > prev.level:
            stack.append(parent)
            parent = prev
        elif node.level < prev.level:
            while node.level <= parent.level:
                parent = stack.pop()
        parent.children.append(node)
        prev = node
    top = root.children[0]

    def mark(n):   # data of [SerializeReference] fields has its own type tree: it may hold text
        n.has_string = n.type in ("string", "ReferencedObjectData") or any([mark(c) for c in n.children])
        return n.has_string
    mark(top)
    return top, p + count * node_size + size


class _Reader:
    def __init__(self, buf, start, order, ref_types=()):
        self.buf, self.start, self.order, self.p = buf, start, order, start
        self.ref_types = ref_types           # {(class, namespace, assembly): node}
        self.in_registry = False

    def _referenced(self, node):
        """A [SerializeReference] object: its data is laid out by the type named before it (UnityPy)."""
        v = {}
        for c in node.children:
            if c.type == "ReferencedObjectData":
                t = v.get("type") or {}
                key = tuple((t.get(k) or b"").decode("utf-8", "replace") for k in ("class", "ns", "asm"))
                if not key[0]:
                    continue
                sub = self.ref_types.get(key)
                if sub is None:
                    raise Unsupported(f"referenced type not found: {key[0]}")
                v[c.name] = self.read(sub)
            else:
                v[c.name] = self.read(c)
        return v

    def align(self):
        self.p += (4 - (self.p - self.start) % 4) % 4

    def read(self, node):
        align = node.aligned
        t = node.type
        fmt = _PRIM.get(t)
        if fmt is not None:
            v, = struct.unpack_from(self.order + fmt, self.buf, self.p)
            self.p += _SIZE[t]
        elif t == "string":
            n, = struct.unpack_from(self.order + "i", self.buf, self.p)
            if n < 0 or self.p + 4 + n > len(self.buf):
                raise Unsupported(f"bad string length {n}")
            v = bytes(self.buf[self.p + 4:self.p + 4 + n])
            self.p += 4 + n
            self.align()
        elif t == "TypelessData":
            n, = struct.unpack_from(self.order + "i", self.buf, self.p)
            self.p += 4 + n
            v = None
        elif t == "pair":
            v = (self.read(node.children[0]), self.read(node.children[1]))
        elif t == "ReferencedObject":
            v = self._referenced(node)
        elif node.children and node.children[0].type == "Array":
            arr = node.children[0]
            if arr.aligned:
                align = True
            n, = struct.unpack_from(self.order + "i", self.buf, self.p)
            self.p += 4
            if n < 0:
                raise Unsupported("negative array length")
            sub = arr.children[1]
            size = _SIZE.get(sub.type)
            if size is not None:                  # plain numbers: never text
                self.p += n * size
                if sub.aligned:
                    self.align()
                v = None
            else:
                v = [self.read(sub) for _ in range(n)]
        else:
            v = {}
            outer = self.in_registry
            for c in node.children:
                if c.type == "ManagedReferencesRegistry":
                    if self.in_registry:      # one registry per object: a nested one isn't stored (UnityPy)
                        continue
                    self.in_registry = True
                v[c.name] = self.read(c)
            self.in_registry = outer
        if align:
            self.align()
        return v


# ---------------------------------------------------------------- serialized file
class _Serialized:
    def __init__(self, bundle, base):
        b = bundle
        if not b.need(base + 48):
            raise Unsupported("truncated serialized file")
        _m, _fs, version, _do = struct.unpack_from(">iiii", b.raw, base)
        if version < 22:
            raise Unsupported(f"serialized file version {version}")
        big = b.raw[base + 16] != 0
        self.order = ">" if big else "<"
        meta_size, = struct.unpack_from(">i", b.raw, base + 20)
        _file_size, data_offset = struct.unpack_from(">qq", b.raw, base + 24)
        self.base, self.data_offset, self.version = base, data_offset, version
        if not b.need(base + max(48 + meta_size, data_offset)):
            raise Unsupported("truncated metadata")
        buf, o = b.raw, self.order
        p = buf.index(b"\0", base + 48) + 1       # Unity version
        p += 4                                    # target platform
        type_tree = buf[p] != 0
        p += 1
        count, = struct.unpack_from(o + "i", buf, p)
        p += 4
        self.types = []
        for _ in range(count):
            class_id, = struct.unpack_from(o + "i", buf, p)
            p += 4 + 1 + 2 + (16 if class_id == MONO_BEHAVIOUR else 0) + 16
            node = None
            if type_tree:
                node, p = _parse_blob(buf, p, o, version)
                deps, = struct.unpack_from(o + "i", buf, p)
                p += 4 + 4 * deps
            self.types.append((class_id, node))
        count, = struct.unpack_from(o + "i", buf, p)
        p += 4
        self.objects = []
        for _ in range(count):
            p = base + ((p - base + 3) & ~3)
            path_id, start, size, type_id = struct.unpack_from(o + "qqii", buf, p)
            p += 24
            self.objects.append((path_id, start, size, type_id))
        # types of [SerializeReference] data, after the script and external file lists
        self.ref_types = {}
        if not type_tree:
            return
        count, = struct.unpack_from(o + "i", buf, p)
        p += 4
        for _ in range(count):                    # script types: file index, then 8-byte id (aligned)
            p += 4
            p = base + ((p - base + 3) & ~3) + 8
        count, = struct.unpack_from(o + "i", buf, p)
        p += 4
        for _ in range(count):                    # external files: empty string, GUID, type, path
            p = buf.index(b"\0", p) + 1 + 16 + 4
            p = buf.index(b"\0", p) + 1
        count, = struct.unpack_from(o + "i", buf, p)
        p += 4
        for _ in range(count):
            _cid, _stripped, script_index = struct.unpack_from(o + "i?h", buf, p)
            p += 7 + (16 if script_index >= 0 else 0) + 16
            node, p = _parse_blob(buf, p, o, version)
            names = []
            for _k in range(3):
                e = buf.index(b"\0", p)
                names.append(bytes(buf[p:e]).decode("utf-8", "replace"))
                p = e + 1
            self.ref_types[tuple(names)] = node

    def wanted(self):
        return any(c in (MONO_BEHAVIOUR, TEXT_ASSET) and n is not None and n.has_string for c, n in self.types)

    def read(self, raw, obj):
        _pid, start, size, type_id = obj
        node = self.types[type_id][1]
        at = self.base + self.data_offset + start
        r = _Reader(raw, at, self.order, self.ref_types)
        v = r.read(node)
        if r.p - at != size:
            raise Unsupported(f"read {r.p - at} of {size} bytes")
        return v


# ---------------------------------------------------------------- text
def _ext(code, data):
    return msgpack.ExtType(code, data)


def _mp(raw):
    return msgpack.unpackb(raw, raw=False, strict_map_key=False, ext_hook=_ext)


def unpack_sheet(raw: bytes):
    """A MessagePack-CSharp payload: plain, Lz4BlockArray (ext 98) or Lz4Block (ext 99)."""
    obj = _mp(raw)
    if isinstance(obj, list) and obj and isinstance(obj[0], msgpack.ExtType) and obj[0].code == 98:
        up = msgpack.Unpacker(raw=False)
        up.feed(obj[0].data)
        sizes = list(up)
        return _mp(b"".join(lz4.block.decompress(c, uncompressed_size=n) for c, n in zip(obj[1:], sizes)))
    if isinstance(obj, msgpack.ExtType) and obj.code == 99:
        up = msgpack.Unpacker(raw=False)
        up.feed(obj.data)
        size = up.unpack()
        return _mp(lz4.block.decompress(obj.data[up.tell():], uncompressed_size=size))
    return obj


def _walk(node, path, out):
    if isinstance(node, bytes):
        s = node.decode("utf-8", "surrogateescape")
        if JP.search(s) and len(s) <= MAX_STR:
            out.append((path, s))
    elif isinstance(node, str):
        if JP.search(node) and len(node) <= MAX_STR:
            out.append((path, node))
    elif isinstance(node, dict):
        for k, v in node.items():
            _walk(v, f"{path}.{k}" if path else str(k), out)
    elif isinstance(node, (list, tuple)):
        for i, v in enumerate(node):
            _walk(v, f"{path}[{i}]", out)


def _text_asset(tree, recs):
    name = tree.get("m_Name", b"").decode("utf-8", "replace")
    raw = tree.get("m_Script") or b""
    try:
        data = unpack_sheet(raw)
    except Exception:
        data = None
    if isinstance(data, dict) and data and all(isinstance(v, str) for v in data.values()):
        for k, v in data.items():
            if JP.search(v):
                recs.append({"kind": "sheet", "asset": name, "key": str(k), "text": v})
    elif data is not None:
        found = []
        _walk(data, "", found)
        recs += [{"kind": "textasset-msgpack", "asset": name, "path": p, "text": t} for p, t in found]
    else:
        try:
            s = raw.decode("utf-8")
        except UnicodeDecodeError:
            return
        if JP.search(s):
            recs.append({"kind": "textasset-text", "asset": name, "text": s[:MAX_STR]})


def bundle_texts(path, notes=None):
    """Japanese text in one bundle, as records. `notes` (a dict) counts what was skipped and why."""
    notes = notes if notes is not None else {}
    recs = []
    with open(path, "rb") as f:
        try:
            b = _Bundle(f)
        except Unsupported as e:
            notes[str(e)] = notes.get(str(e), 0) + 1
            return recs
        for off, _size, flags, name in b.nodes:
            if not flags & 4:                     # not a serialized file (.resS texture data…)
                continue
            try:
                sf = _Serialized(b, off)
            except Unsupported as e:
                notes[str(e)] = notes.get(str(e), 0) + 1
                continue
            if not sf.wanted():
                notes["no text types"] = notes.get("no text types", 0) + 1
                continue
            b.need(off + _size)
            for obj in sf.objects:
                class_id, node = sf.types[obj[3]]
                if class_id not in (MONO_BEHAVIOUR, TEXT_ASSET) or node is None or not node.has_string:
                    continue
                try:
                    tree = sf.read(b.raw, obj)
                except (Unsupported, struct.error, IndexError, RecursionError) as e:
                    key = f"object: {type(e).__name__}: {str(e)[:40]}"
                    notes[key] = notes.get(key, 0) + 1
                    continue
                if class_id == TEXT_ASSET:
                    _text_asset(tree, recs)
                else:
                    found = []
                    _walk(tree, "", found)
                    asset = tree.get("m_Name", b"")
                    asset = asset.decode("utf-8", "replace") if isinstance(asset, bytes) else str(asset)
                    recs += [{"kind": "mono", "asset": asset, "path": p, "text": t} for p, t in found]
    return recs
