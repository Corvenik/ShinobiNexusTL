"""Command line for the translation service.

  run.py import-corpus --version 1.0.2          load extracted game text into the translation memory
  run.py import-xunity FILE [--status locked]   load manual translations (XUnity format)
  run.py sample --n 40 --seed 7 --out FILE      deterministic, stratified sample for quality checks
  run.py translate --ids-file FILE | --limit N  translate with a provider (default: local llama.cpp)
  run.py report --ids-file FILE --out FILE.md   review table for a sample
  run.py export --out FILE                      XUnity-format dictionary for the hook
  run.py set --source JA --translation EN       manual translation (locked)
  run.py show --source JA | --id N              entry, occurrences and history
  run.py stats
"""
import argparse
import json
import random
import re
import sys
import time
from pathlib import Path

from . import pipeline, xunity
from .db import RANK, TM
from .glossary import Glossary
from .languages import LANGUAGES
from .paths import ROOT
from .protect import MARKUP_RE
from .providers import ProviderError, for_style
JP = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uff66-\uff9f]")
sys.stdout.reconfigure(encoding="utf-8")


def open_all(a):
    return TM(a.db, a.lang), Glossary(a.glossary)


def first_occurrence(tm, entry_id):
    occ = tm.occurrences(entry_id)
    return (occ[0]["origin"], occ[0]["ref"]) if occ else ("runtime", "")


def cmd_import_corpus(a):
    tm, _ = open_all(a)
    base = ROOT / "corpus" / a.version
    n = 0
    sheets = json.loads((base / "ui_sheets.json").read_text(encoding="utf-8-sig"))
    for sheet, data in sheets.items():
        for key, text in data["entries"].items():
            if JP.search(text):
                tm.add_source(text, "sheet", f"{sheet}/{key}", {"sheet": sheet}, a.version)
                n += 1
    for item in json.loads((base / "prefab_texts.json").read_text(encoding="utf-8-sig")):
        tm.add_source(item["ja"], "prefab", ",".join(item["bundles"]), None, a.version)
        n += 1
    tm.commit()
    print(f"imported {n} occurrences from {base}; memory now: {tm.stats()}")


def cmd_import_xunity(a):
    tm, _ = open_all(a)
    table = xunity.read_file(a.file)
    changed = 0
    for src, dst in table.items():
        eid = tm.add_source(src, "manual", Path(a.file).name)
        changed += tm.set_translation(eid, dst, a.status, "manual", note=f"import {Path(a.file).name}")
    tm.commit()
    print(f"{len(table)} entries read, {changed} set as {a.status}")


def cmd_sample(a):
    tm, gl = open_all(a)
    rows = tm.con.execute(
        "SELECT e.id, e.source, o.origin, o.ref FROM entries e JOIN occurrences o ON o.entry_id=e.id "
        "WHERE o.origin IN ('sheet','prefab') ORDER BY e.id, o.origin, o.ref").fetchall()
    first = {}
    for r in rows:
        first.setdefault(r["id"], r)
    cands = [r for r in first.values() if JP.search(r["source"])]
    rng = random.Random(a.seed)
    rng.shuffle(cands)
    picked, why = [], {}

    def take(pred, k, label):
        got = 0
        for r in cands:
            if got >= k:
                break
            if r["id"] not in why and pred(r):
                why[r["id"]] = label
                picked.append(r["id"])
                got += 1

    sheet = lambda r: r["ref"].split("/", 1)[0]
    take(lambda r: "<" in r["source"] and MARKUP_RE.search(r["source"]), 5, "rich-text tags")
    take(lambda r: re.search(r"\{\d", r["source"]), 6, "placeholders")
    take(lambda r: "\n" in r["source"], 5, "multi-line")
    take(lambda r: gl.matches(r["source"]), 4, "glossary term")
    take(lambda r: len(r["source"]) <= 6, 8, "short label")
    take(lambda r: r["origin"] == "sheet" and sheet(r) == "Tutorial", 5, "tutorial")
    take(lambda r: r["origin"] == "prefab", 3, "prefab label")
    take(lambda r: True, max(0, a.n - len(picked)), "random")
    out = [{"id": i, "why": why[i]} for i in picked[:a.n]]
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(out)} entries -> {a.out}")


def translate_one(tm, gl, prov, row, status):
    origin, ref = first_occurrence(tm, row["id"])
    text, checks = pipeline.translate(prov, gl, row["source"], origin, ref)
    if text is None:
        tm.set_checks(row["id"], checks)
        return False, checks
    tm.set_translation(row["id"], text, status, f"{prov.name}:{prov.model}", prov.name, prov.model, checks, gl.version)
    return True, checks


def cmd_translate(a):
    tm, gl = open_all(a)
    prov = for_style(a.style, a.server, temperature=a.temperature, target_code=a.lang)
    if a.ids_file:
        ids = [x["id"] for x in json.loads(Path(a.ids_file).read_text(encoding="utf-8-sig"))]
        rows = [tm.get(i) for i in ids]
        rows = [r for r in rows if r["status"] == "new" or a.retranslate and r["status"] != "locked"]
    else:
        rows = tm.pending(a.limit)
    print(f"provider {prov.name} model={prov.model}; {len(rows)} entries to translate")
    ok = failed = 0
    started = time.perf_counter()
    for n, row in enumerate(rows, 1):
        try:
            good, checks = translate_one(tm, gl, prov, row, a.status)
        except ProviderError as e:
            print(f"provider error: {e}")
            break
        ok += good
        failed += not good
        flag = "OK " if good and not checks["warnings"] else ("WARN" if good else "FAIL")
        print(f"[{n}/{len(rows)}] {flag} {checks['seconds']:>5}s  {row['source'][:40].replace(chr(10), ' / ')}")
        if n % 10 == 0:
            tm.commit()
    tm.commit()
    print(f"done: {ok} stored, {failed} rejected, {time.perf_counter() - started:.1f}s total")


def md(s):
    return (s or "").replace("|", "\\|").replace("\n", "<br>")


def cmd_report(a):
    tm, gl = open_all(a)
    items = json.loads(Path(a.ids_file).read_text(encoding="utf-8-sig"))
    lines, secs, nerr, nwarn = [], [], 0, 0
    for k, it in enumerate(items, 1):
        r = tm.get(it["id"])
        origin, ref = first_occurrence(tm, r["id"])
        ch = json.loads(r["checks"]) if r["checks"] else {}
        secs.append(ch.get("seconds", 0))
        nerr += bool(ch.get("errors"))
        nwarn += bool(ch.get("warnings"))
        notes = "; ".join(ch.get("errors", []) + ch.get("warnings", []))
        en = r["translation"] if r["translation"] else f"(rejected) {ch.get('rejected_output', '')}"
        lines.append(f"| {k} | {it['why']} | {origin}:{ref.split('/')[0]} | {md(r['source'])} | {md(en)} | {md(notes)} |")
    head = [
        f"# Quality check: {a.title}", "",
        f"- Entries: {len(items)}; rejected (markup broken twice): {nerr}; with warnings: {nwarn}",
        f"- Seconds per entry: avg {sum(secs) / max(1, len(secs)):.2f}, max {max(secs or [0]):.2f}",
        f"- Glossary version: {gl.version}", "",
        "| # | Why sampled | Where | Japanese | English | Checks |", "|---|---|---|---|---|---|",
    ]
    Path(a.out).write_text("\n".join(head + lines) + "\n", encoding="utf-8")
    print(f"report -> {a.out}")


def cmd_export(a):
    tm, _ = open_all(a)
    rows = tm.translated(RANK[a.min_status])
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    body = [f"// Exported from {a.db} ({len(rows)} entries, min status {a.min_status}). Do not edit; use run.py set."]
    body += [xunity.line(r["source"], r["translation"]) for r in rows]
    out.write_text("\n".join(body) + "\n", encoding="utf-8")
    for r in rows:  # self-check: every line must read back exactly
        assert xunity.decode(xunity.line(r["source"], r["translation"])) == [r["source"], r["translation"]], r["source"]
    print(f"{len(rows)} entries -> {out}")


def cmd_repair_empty(a):
    """One-off: entries stored with an empty translation (before the empty-output guard) go back to 'new'."""
    tm, _ = open_all(a)
    rows = tm.con.execute("SELECT entry_id FROM translations WHERE lang=? AND translation IS NOT NULL "
                          "AND TRIM(translation) = ''", (a.lang,)).fetchall()
    for r in rows:
        tm.clear_translation(r[0], "repair", "empty translation stored before the empty-output guard")
    tm.commit()
    print(f"reset {len(rows)} entries with empty translations to 'new'")


def cmd_set(a):
    tm, _ = open_all(a)
    row = tm.lookup(a.source)
    eid = row["id"] if row else tm.add_source(a.source, "manual", "cli")
    tm.set_translation(eid, a.translation, "locked", "manual", note=a.note)
    tm.commit()
    print(f"locked: {a.source!r} -> {a.translation!r}")


def cmd_show(a):
    tm, _ = open_all(a)
    r = tm.get(a.id) if a.id else tm.lookup(a.source)
    if not r:
        sys.exit("not found")
    print(json.dumps(dict(r), ensure_ascii=False, indent=1))
    for o in tm.occurrences(r["id"]):
        print("seen:", dict(o))
    for h in tm.history(r["id"]):
        print("history:", dict(h))


def cmd_stats(a):
    tm, gl = open_all(a)
    print("entries by status:", tm.stats())
    print("occurrences by origin:", {r[0]: r[1] for r in tm.con.execute("SELECT origin, COUNT(*) FROM occurrences GROUP BY origin")})
    print(f"glossary: {len(gl.terms)} terms, version {gl.version}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="run.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=str(ROOT / "data" / "tm.sqlite"))
    ap.add_argument("--glossary", default=str(ROOT / "glossary" / "glossary.tsv"))
    ap.add_argument("--lang", default="en", choices=[l.code for l in LANGUAGES], help="target language")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("import-corpus"); p.add_argument("--version", required=True); p.set_defaults(f=cmd_import_corpus)
    p = sub.add_parser("import-xunity"); p.add_argument("file"); p.add_argument("--status", default="locked", choices=list(RANK)); p.set_defaults(f=cmd_import_xunity)
    p = sub.add_parser("sample"); p.add_argument("--n", type=int, default=40); p.add_argument("--seed", type=int, default=7); p.add_argument("--out", required=True); p.set_defaults(f=cmd_sample)
    p = sub.add_parser("translate")
    p.add_argument("--ids-file"); p.add_argument("--limit", type=int); p.add_argument("--retranslate", action="store_true")
    p.add_argument("--status", default="provisional", choices=["provisional", "final"])
    p.add_argument("--server", default="http://127.0.0.1:8080"); p.add_argument("--temperature", type=float, default=0.2)
    p.add_argument("--style", default="chat", choices=["chat", "plamo"], help="prompt style of the model the server runs")
    p.set_defaults(f=cmd_translate)
    p = sub.add_parser("report"); p.add_argument("--ids-file", required=True); p.add_argument("--out", required=True); p.add_argument("--title", default="sample"); p.set_defaults(f=cmd_report)
    p = sub.add_parser("export"); p.add_argument("--out", required=True); p.add_argument("--min-status", default="provisional", choices=list(RANK)); p.set_defaults(f=cmd_export)
    p = sub.add_parser("set"); p.add_argument("--source", required=True); p.add_argument("--translation", required=True); p.add_argument("--note"); p.set_defaults(f=cmd_set)
    p = sub.add_parser("show"); p.add_argument("--source"); p.add_argument("--id", type=int); p.set_defaults(f=cmd_show)
    p = sub.add_parser("stats"); p.set_defaults(f=cmd_stats)
    p = sub.add_parser("repair-empty"); p.set_defaults(f=cmd_repair_empty)
    a = ap.parse_args(argv)
    return a.f(a)
