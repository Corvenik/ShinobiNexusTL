"""The game's displayable Japanese text, found in its files (DMM install): what the translation
workshop scans and the ready-made translation files are built from (tools/build_pack.py).

  records = scan(game_dir)           every Japanese string in the game's data files (unity.py)
  items = collect(records, glossary) the texts a player sees, in a useful order, each with what
                                     kind of text it is and, for story lines, who speaks and the
                                     line before (context for the model), and where it is
  sections(items, lang)              those texts in reading order under headings: story episodes,
                                     home lines, names, menus, labels, game data (the translation
                                     files' `// == … ==` lines)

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
    """Ordered list of items {text, origin, ref, section, seq}; each text once. Story lines carry the
    speaker (with the glossary's English name) and the line before as context. section: where in the
    game the text is (a story scene, a character's home lines, a menu sheet, a game data table…: see
    SECTIONS); seq: its place there (a story line's number). sections() puts them in reading order.

    records: from scan() (local files' sheets and labels count as the client's own), or from the
    research scan (tools/scan_downloaded_text.py) with the client's sheets and labels given apart:
    local_sheets {sheet: {"entries": {key: text}}}, local_prefab [{"ja": text}] (build_pack.py)."""
    items, seen = [], set()

    def add(text, origin, ref="", section="", seq=0):
        if text and JP.search(text) and text not in seen and text not in PLACEHOLDERS:
            seen.add(text)
            items.append({"text": text, "origin": origin, "ref": ref, "section": section or origin, "seq": seq})

    scenes, sheets, ui, choices, home, speakers = {}, [], [], [], [], []
    own_sheets, own_labels, master = [], [], []
    scene_of = {}                            # bundle container -> its story scene (a choice's scene)
    for r in records:
        path = r.get("path") or ""
        if r["kind"] == "master":            # the game's master data (maintainer tool): one entry per
            tpl = templatize(r["text"])      # number pattern, as the hook looks them up
            master.append((tpl[0] if tpl else r["text"], r.get("ref", ""), r.get("asset", "")))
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
            if r.get("container"):
                scene_of.setdefault(r["container"], r["asset"])
        elif re.match(r"rows\[\d+\]\.message$", path):
            m = re.match(r"rows\[(\d+)\]", path)
            home.append((r["text"], r.get("asset", ""), int(m.group(1))))
        elif path in ("_message1", "_message2"):
            choices.append((r["text"], r.get("container", "")))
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
        add(name, "speaker", section="names")
    for sheet, data in (local_sheets or {}).items():
        for key, text in data["entries"].items():
            add(text, "sheet", f"{sheet}/{key}", f"menu:{sheet}")
    for sheet, key, text in own_sheets:
        add(text, "sheet", f"{sheet}/{key}", f"menu:{sheet}")
    for sheet, key, text in sheets:
        add(text, "sheet", f"{sheet}/{key}", f"menu:{sheet}")
    for item in local_prefab or []:
        add(item["ja"], "prefab", section="labels")
    for text in sorted(set(own_labels)):
        add(text, "prefab", section="labels")
    for text in ui:
        add(text, "ui", section="labels")
    for n, (text, container) in enumerate(choices):          # after their scene's lines
        scene = scene_of.get(container)
        add(text, "choice", section=f"scene:{scene}" if scene else "choices", seq=1_000_000 + n)
    for text, asset, row in home:
        add(text, "home", section=f"home:{asset}", seq=row)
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
            add(msg, "story", ref, f"scene:{name}", i)
            prev = msg
    for text, ref, table in master:
        add(text, "master", ref, f"master:{table}")
    return items


# ---------------------------------------------------------------- sections (reading order)
# Game data tables by what they hold, in this order; tables not named here go to "other".
DATA_GROUPS = (
    ("characters", ("character_mst", "card_mst", "belong_organization_group", "force_group", "role_group",
                    "style_group", "status_group", "rarity_group", "weapon_type_group")),
    ("skills", ("skill_mst", "skill_level_mst")),
    ("passives", ("passive_skill_mst",)),
    ("items", ("item_mst", "item_category_group", "amulet_mst")),
    ("costumes", ("costume_mst", "costume_genre_mst")),
    ("missions", ("mission_mst", "quest_mission_mst", "spa_seat_unlock_cond_mst")),
    ("quests", ("quest_mst", "quest_special_rule_mst", "quest_campaign_mst", "event_mst", "shinobi_road_stage_mst",
                "demon_box_quest_mst", "demon_box_stage_mst", "demon_box_box_mst", "demon_box_npc_relief_mst")),
    ("enemies", ("enemy_mst", "enemy_skill_mst")),
    ("story", ("main_story_arc_mst", "main_story_quest_adv_mst", "story_shinobi_story_mst", "story_extra_story_mst",
               "menu_comic_mst")),
    ("shop", ("shop_mst", "shop_genre_mst", "shop_item_mst", "paid_product_mst", "paid_product_item_set_mst",
              "pass_mst", "gacha_mst", "box_gacha_mst", "tutorial_gacha_mst")),
)
_TABLE_GROUP = {t: (n, g) for n, (g, tables) in enumerate(DATA_GROUPS) for t in tables}
# The words of the section headings, per language (others: English). Titles of episodes, names of
# characters come from the translation itself (tools/build_pack.py).
WORDS = {
    "en": {"main": "Main story", "character": "Character story", "extra": "Extra story", "scene": "Other scenes",
           "choices": "Choices", "home": "Home screen lines", "names": "Names (who speaks)", "menus": "Menus",
           "labels": "Screen labels", "data": "Game data", "more": "More lines", "episode": "Episode {0}",
           "characters": "characters", "skills": "skills", "passives": "passive and leader skills",
           "items": "items", "costumes": "costumes", "missions": "missions", "quests": "quests and stages",
           "enemies": "enemies", "story": "story titles", "shop": "shop and summons", "other": "other"},
    "pt-BR": {"main": "História principal", "character": "História de personagem", "extra": "História extra",
              "scene": "Outras cenas", "choices": "Escolhas", "home": "Falas da tela inicial",
              "names": "Nomes (quem fala)", "menus": "Menus", "labels": "Textos da interface",
              "data": "Dados do jogo", "more": "Outras linhas", "episode": "Episódio {0}",
              "characters": "personagens", "skills": "habilidades", "passives": "habilidades passivas e de líder",
              "items": "itens", "costumes": "trajes", "missions": "missões", "quests": "missões de batalha e fases",
              "enemies": "inimigos", "story": "títulos da história", "shop": "loja e convocações",
              "other": "outros"},
}
_MS = re.compile(r"^Text_ADV_MS_(\d\d)(\d\d)(\d\d)_(\d+)$")       # part, chapter, school, episode
_CH = re.compile(r"^Text_ADV_CH_(\d{3})(\d{3})_(\d+)$")           # character, story set, episode
_EX = re.compile(r"^Text_ADV_EX_(\d{3})(\d{3})_(\d+)")


def words(lang):
    return WORDS.get(lang) or WORDS["en"]


def section_heading(key, lang="en", titles=None):
    """(heading, rank) of a section key from collect(): the rank sorts sections in reading order —
    the main story, character stories, extra stories, other scenes, home-screen lines, names, menus,
    screen labels, game data. titles {key: (heading, rank)}: proper ones (episode titles from the
    game data, tools/build_pack.py); without them the heading is made from the key itself."""
    if titles and key in titles:
        return titles[key]
    w = words(lang)
    kind, _, name = key.partition(":")
    if kind == "scene":
        short = name.replace("Text_ADV_", "")
        m = _MS.match(name)
        if m:
            p, c, s, e = map(int, m.groups())
            return f"{w['main']} · {short}", (0, p, 1000 + c * 10 + s, e, name)
        m = _CH.match(name)
        if m:
            ch, st, e = map(int, m.groups())
            return f"{w['character']} · {short}", (1, ch, st, e, name)
        m = _EX.match(name)
        if m:
            a, b, e = map(int, m.groups())
            return f"{w['extra']} · {short}", (2, a, b, e, name)
        return f"{w['scene']} · {short}", (3, 0, 0, 0, name)
    if kind == "choices":
        return w["choices"], (4, 0, 0, 0, "")
    if kind == "home":
        cid = name.split("_")[0]
        return f"{w['home']} · {cid}", (5, int(cid) if cid.isdigit() else 0, 0, 0, name)
    if kind == "names":
        return w["names"], (6, 0, 0, 0, "")
    if kind == "menu":
        return f"{w['menus']} · {name}", (7, 0, 0, 0, name)
    if kind == "labels":
        return w["labels"], (8, 0, 0, 0, "")
    if kind == "master":
        if name in _TABLE_GROUP:
            n, group = _TABLE_GROUP[name]
            return f"{w['data']} · {w[group]}", (9, n, DATA_GROUPS[n][1].index(name), 0, "")
        return f"{w['data']} · {w['other']}", (9, len(DATA_GROUPS), 0, 0, name)
    return w["more"], (10, 0, 0, 0, key)


def sections(items, lang="en", titles=None):
    """[(heading, [item, …]), …] in reading order: sections by section_heading's rank (keys with the
    same heading, like the tables of one kind of game data, become one section), lines by their
    key's rank, their place in the section, then as collected."""
    groups = {}
    for n, it in enumerate(items):
        heading, rank = section_heading(it.get("section") or it.get("origin") or "", lang, titles)
        g = groups.setdefault(heading, [rank, []])
        g[0] = min(g[0], rank)
        g[1].append((rank, it.get("seq", 0), n, it))
    out = sorted(groups.items(), key=lambda kv: kv[1][0])
    return [(heading, [x[3] for x in sorted(lines, key=lambda x: x[:3])]) for heading, (_, lines) in out]
