"""The game's displayable Japanese text, found in its files (DMM install): what the translation
workshop scans and the ready-made translation files are built from (tools/build_pack.py).

  records = scan(game_dir)           every Japanese string in the game's data files (unity.py)
  items = collect(records, glossary) the texts a player sees, in a useful order, each with what
                                     kind of text it is and, for story lines, who speaks and the
                                     line before (context for the model)

Sources: the downloaded data (ShinoviNexus_Data\\com.unity.addressables\\Prd\\Resource) and the
client's own files (StreamingAssets\\aa\\StandaloneWindows64, data.unity3d). Read only: the game's
files are never written. Encrypted master data (skills, items, missions) isn't readable here; the
game shows those texts live, and the live translation handles them.
"""
import re
from pathlib import Path

from . import unity
from .templating import templatize

JP = re.compile(r"[぀-ヿ㐀-鿿ｦ-ﾟ]")
UI_FIELDS = re.compile(r"(ItemName|GroupTitleName|OpenWindowTitle|ItemGroupName|presetName)$")
PLACEHOLDERS = {"選択肢1", "選択肢2"}


def files(game_dir):
    """(path, local) for every data file that may hold text: the client's own first."""
    d = Path(game_dir) / "ShinoviNexus_Data"
    out = []
    aa = d / "StreamingAssets" / "aa" / "StandaloneWindows64"
    if aa.is_dir():
        out += [(p, True) for p in sorted(aa.iterdir()) if p.is_file()]
    if (d / "data.unity3d").is_file():
        out.append((d / "data.unity3d", True))
    res = d / "com.unity.addressables" / "Prd" / "Resource"
    if res.is_dir():
        out += [(p, False) for p in sorted(res.iterdir()) if p.is_file()]
    return out


def scan(game_dir, progress=None, cancel=None):
    """Records of every Japanese string: {kind, asset, path|key, text, bundle, local}.
    progress(done, total); cancel: an Event that stops the scan early (records so far)."""
    found = files(game_dir)
    records, notes = [], {}
    for n, (path, local) in enumerate(found, 1):
        if cancel is not None and cancel.is_set():
            break
        try:
            recs = unity.bundle_texts(path, notes)
        except (OSError, ValueError, IndexError) as e:     # a file being replaced by the game, a damaged one
            notes[f"unreadable: {type(e).__name__}"] = notes.get(f"unreadable: {type(e).__name__}", 0) + 1
            recs = []
        for r in recs:
            r["bundle"] = path.name
            r["local"] = local
        records += recs
        if progress and (n % 50 == 0 or n == len(found)):
            progress(n, len(found))
    return records


def collect(records, gl, local_sheets=None, local_prefab=None):
    """Ordered list of items {text, origin, ref}; each text once. Story lines carry the speaker
    (with the glossary's English name) and the line before as context.

    records: from scan() (local files' sheets and labels count as the client's own), or from the
    research scan (tools/scan_downloaded_text.py) with the client's sheets and labels given apart:
    local_sheets {sheet: {"entries": {key: text}}}, local_prefab [{"ja": text}] (build_pack.py)."""
    items, seen = [], set()

    def add(text, origin, ref=""):
        if text and JP.search(text) and text not in seen and text not in PLACEHOLDERS:
            seen.add(text)
            items.append({"text": text, "origin": origin, "ref": ref})

    scenes, sheets, ui, choices, home, speakers = {}, [], [], [], [], []
    own_sheets, own_labels, master = [], [], []
    for r in records:
        path = r.get("path") or ""
        if r["kind"] == "master":            # the game's master data (maintainer tool): one entry per
            tpl = templatize(r["text"])      # number pattern, as the hook looks them up
            master.append((tpl[0] if tpl else r["text"], r.get("ref", "")))
            continue
        if r["kind"] == "sheet":
            (own_sheets if r.get("local") else sheets).append((r["asset"], r.get("key", ""), r["text"]))
            continue
        if r.get("local"):
            if r["kind"] == "mono" and re.search(r"(^|\.)m_[tT]ext$", path):
                own_labels.append(r["text"])
            continue
        m = re.match(r"_text\[(\d+)\]\.(message|name)$", path)
        if m and r["asset"].startswith("Text_ADV_") and not r["asset"].startswith("Text_ADV_TEST"):
            scene = scenes.setdefault(r["asset"], {})
            scene.setdefault(int(m.group(1)), {})[m.group(2)] = r["text"]
        elif re.match(r"rows\[\d+\]\.message$", path):
            home.append(r["text"])
        elif path in ("_message1", "_message2"):
            choices.append(r["text"])
        elif path in ("m_text", "m_Text") or UI_FIELDS.search(path):
            ui.append(r["text"])

    def english_name(ja):
        terms = [t for t in gl.matches(ja) if t.kind == "name"]
        return f" ({terms[0].en})" if terms else ""

    for scene in scenes.values():
        for line in scene.values():
            if line.get("name"):
                speakers.append(line["name"])
    for name in speakers:
        add(name, "speaker")
    for sheet, data in (local_sheets or {}).items():
        for key, text in data["entries"].items():
            add(text, "sheet", f"{sheet}/{key}")
    for sheet, key, text in own_sheets:
        add(text, "sheet", f"{sheet}/{key}")
    for sheet, key, text in sheets:
        add(text, "sheet", f"{sheet}/{key}")
    for item in local_prefab or []:
        add(item["ja"], "prefab")
    for text in sorted(set(own_labels)):
        add(text, "prefab")
    for text in ui:
        add(text, "ui")
    for text in choices:
        add(text, "choice")
    for text in home:
        add(text, "home")
    for name in sorted(scenes):
        prev = ""
        for i in sorted(scenes[name]):
            line = scenes[name][i]
            msg, who = line.get("message", ""), line.get("name", "")
            if not msg:
                continue
            ref = f"Speaker: {who}{english_name(who)}." if who else "Narration."
            if prev:
                # labelled as context only: as "Previous line:", the model now and then translated it too
                ref += (" For context only, the line before (translated separately; do not include it): "
                        + prev.replace("<br>", "")[:160])
            add(msg, "story", ref)
            prev = msg
    for text, ref in master:
        add(text, "master", ref)
    return items
