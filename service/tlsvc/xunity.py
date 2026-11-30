"""XUnity.AutoTranslator translation-file lines: `key=value`.

decode() is a port of XUnity TextHelper.ReadTranslationLineAndDecode (5.6.x).
encode() follows TextHelper.EscapeNewlines, except for two cases where XUnity's own writer
does not round-trip through its reader, which we encode with \\uXXXX instead:
  - "//"  : XUnity writes "\\/\\/", but its reader keeps the backslashes ("\\/" is not a known
            escape). We write "/\\u002F": not a comment marker, and decodes to "//".
  - "%3D" : the reader turns a literal "%3D" into "=" (legacy). We write "\\u00253D".
"""


def encode(s: str) -> str:
    out, i, n = [], 0, len(s)
    while i < n:
        c = s[i]
        if c == "/" and i + 1 < n and s[i + 1] == "/":
            out.append("/\\u002F")
            i += 2
            continue
        if c == "%" and s[i + 1:i + 3] == "3D":
            out.append("\\u0025")
        elif c == "\\":
            out.append("\\\\")
        elif c == "=":
            out.append("\\=")
        elif c == "\n":
            out.append("\\n")
        elif c == "\r":
            out.append("\\r")
        else:
            out.append(c)
        i += 1
    return "".join(out)


def line(key: str, value: str) -> str:
    return f"{encode(key)}={encode(value)}"


def decode(s: str):
    """Return [key, value], or None for comments / invalid lines (same rules as XUnity)."""
    if not s:
        return None
    parts, buf, esc, i, n = [], [], False, 0, len(s)
    while i < n:
        c = s[i]
        if esc:
            if c in "=\\":
                buf.append(c)
            elif c == "n":
                buf.append("\n")
            elif c == "r":
                buf.append("\r")
            elif c == "u":
                if i + 4 < n:
                    buf.append(chr(int(s[i + 1:i + 5], 16)))
                    i += 4
                else:
                    raise ValueError(f"invalid unicode escape in line: {s!r}")
            else:
                buf.append("\\" + c)
            esc = False
        elif c == "\\":
            esc = True
        elif c == "=":
            if len(parts) > 1:
                return None
            parts.append("".join(buf))
            buf = []
        elif c == "%" and s[i + 1:i + 3] == "3D":
            buf.append("=")
            i += 2
        elif c == "/" and i + 1 < n and s[i + 1] == "/":
            parts.append("".join(buf))
            return parts if len(parts) == 2 else None
        else:
            buf.append(c)
        i += 1
    if len(parts) != 1:
        return None
    parts.append("".join(buf))
    return parts


def read_file(path) -> dict:
    from pathlib import Path
    table = {}
    for raw in Path(path).read_text(encoding="utf-8-sig").splitlines():
        kv = decode(raw)
        if kv and kv[0] and kv[1]:
            table[kv[0]] = kv[1]
    return table
