"""Score predictions against the gold annotations of data/sleepcoach_v0.3.1.

A prediction file is results/<run>/predictions/<case>.json with an "edits" list. Each edit names a cell
("site", or doc/item/field) and may carry "new_text". Scoring follows the paper:

- cell P/R/F1: predicted cells vs gold cells (gold/impact.json). Neutral cells are removed from both sides.
- trap rate: share of predicted cells that are trap cells (gold/must_not_touch.json).
- path recall: recall of gold cells grouped by propagation path (origin, same_id, trace, same_value, rule).
- content accuracy: among correctly located gold cells, share whose new text is right
  (value cells: new value present and old value gone, compared on normalized values; list cells: same Req set;
  delete marks: '삭제'; inserted cells: non-empty, number cell equal).

Usage:
  python scripts/score.py results/cascade_full/predictions
  python scripts/score.py results/cascade_full/predictions --split t1_t3_135 --per-case out.jsonl
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
from cascade import values  # noqa: E402  (value normalization, used as a measuring tool for every method)

DATA = REPO / "data" / "sleepcoach_v0.3.1"
CASES = DATA / "cases"
PATHS = ("origin", "same_id", "trace", "same_value", "rule")
LEAD_RE = re.compile(r"^\s*\[(MDSR|MDDR|XXCS)\s*\|\s*([^|\]]+?)\s*\|\s*([^\]]+?)\s*\]")
LINE_RE = re.compile(r"^\[(MDSR|MDDR|XXCS) \| ([^|\]]+?) \| ([^\]]+?)\]\s?(.*)$")
SITE_RE = re.compile(r"^\[(MDSR|MDDR|XXCS) \| (.+?) \| (.+?)\]$")
REQ_ID = re.compile(r"Req\.\s?\d+")


# ---------------------------------------------------------------- dataset access

def load_cases():
    """case_id -> metadata from cases/index.json."""
    return {m["case_id"]: m for m in json.loads((CASES / "index.json").read_text(encoding="utf-8"))}


def read_input(cid, name):
    return (CASES / cid / "input" / name).read_text(encoding="utf-8")


def load_gold(cid):
    """(impact.json, must_not_touch.json)."""
    gold = CASES / cid / "gold"
    return (json.loads((gold / "impact.json").read_text(encoding="utf-8")),
            json.loads((gold / "must_not_touch.json").read_text(encoding="utf-8")))


def parse_index(text):
    """site_index.md -> {"[doc | item | cell]": text}."""
    out = {}
    for ln in text.splitlines():
        m = LINE_RE.match(ln)
        if m:
            out[f"[{m.group(1)} | {m.group(2)} | {m.group(3)}]"] = m.group(4)
    return out


def case_sites(cid):
    return list(parse_index(read_input(cid, "site_index.md")))


def item_of(site):
    m = SITE_RE.match(site)
    return f"{m.group(1)}|{m.group(2)}" if m else site


def norm_edit(e):
    """One predicted edit -> cell address. A full "[doc | item | cell]" header in any field wins."""
    for key in ("field", "item", "doc"):
        m = LEAD_RE.match(str(e.get(key) or ""))
        if m:
            return f"[{m.group(1)} | {m.group(2)} | {m.group(3)}]"
    # join doc | item | field and read the first three parts
    joined = " | ".join(str(e.get(k) or "").strip("[] ") for k in ("doc", "item", "field"))
    parts = [x.strip() for x in joined.split("|") if x.strip()]
    if len(parts) < 3 or parts[0].upper() not in ("MDSR", "MDDR", "XXCS"):
        return None
    field = LEAD_RE.sub("", parts[2]).strip() or parts[2]
    return f"[{parts[0].upper()} | {parts[1]} | {field}]"


# ---------------------------------------------------------------- structured request parser (for content check)

T1_RE = re.compile(r"^(Req\. \d+) '(.+?)'의 (.+?)[을를] (.+?)에서 (.+?)(?:\(으\)로|으로|로) 변경한다\.?$")
ADD_RE = re.compile(r"^(?:(.+?) 요구사항 )?(Req\. \d+) '(.+?)'을\(를\) 신규 추가한다\. 내용: (.+)$")
DEL_RE = re.compile(r"^(Req\. \d+) '(.+?)' 요구사항을 삭제한다\.(?: 요구사항 번호는 유지하고 '(.+?)'로 표기한다\.)?$")
T2_RE = re.compile(r"^제품 사이버보안 속성 '(.+?)'\((\w+)\)을 (\S+)에서 (\S+)로 변경한다\.(.*)$")


def _parse_one(t):
    t = t.strip()
    if m := T1_RE.match(t):
        return {"kind": "T1", "req": m.group(1), "title": m.group(2), "attr": m.group(3), "old": m.group(4),
                "new": m.group(5), "text": t}
    if m := ADD_RE.match(t):
        return {"kind": "T3_add", "component": m.group(1) or "", "req": m.group(2), "title": m.group(3),
                "content": m.group(4), "text": t}
    if m := DEL_RE.match(t):
        return {"kind": "T3_delete", "req": m.group(1), "title": m.group(2), "mark": m.group(3) or "삭제", "text": t}
    if m := T2_RE.match(t):
        return {"kind": "T2", "attr_ko": m.group(1), "attr": m.group(2), "old": m.group(3), "new": m.group(4), "text": t}
    return None


def parse_request(text):
    """Request -> list of changes. A '또한' compound is split only when both sides parse."""
    one = _parse_one(text)
    if one:
        return [one]
    for m in re.finditer(r"\s또한\s", text):
        a, b = text[:m.start()], text[m.end():]
        pa = _parse_one(a)
        if pa:
            rest = parse_request(b)
            if rest:
                return [pa] + rest
    return []


def has_value(text, v):
    k = values.key_of(v)
    if k is None:
        return values.loose_contains(text or "", v)
    return k in {m.key for m in values.mentions(text or "")}


# ---------------------------------------------------------------- per-case scoring

def prf(pred, gold):
    tp = len(pred & gold)
    p = tp / len(pred) if pred else 0.0
    r = tp / len(gold) if gold else 0.0
    return {"precision": p, "recall": r, "f1": 2 * p * r / (p + r) if p + r else 0.0, "tp": tp,
            "n_pred": len(pred), "n_gold": len(gold)}


def score_case(rec, cid, meta, method="run"):
    imp, mnt = load_gold(cid)
    gold = {e["site"]: e["path"] for e in imp["items"]}
    traps = {e["site"]: e["path"] for e in mnt["items"]}
    neutral = {e["site"] for e in imp.get("neutral", [])}
    sites = case_sites(cid)
    pred, invalid = set(), []
    for e in rec.get("edits", []):
        s = norm_edit(e)
        if s is None:
            invalid.append(e)
        else:
            pred.add(s)
    exists = set(sites) | set(gold)  # inserted gold cells do not exist in the input documents yet
    nonexist = sorted(pred - exists)
    gset, tset = set(gold), set(traps)
    neutral_pred = pred & neutral
    pred = pred - neutral
    cell = prf(pred, gset)
    gitems = {item_of(s) for s in gset}
    titems = {item_of(s) for s in tset} - gitems
    nitems = {item_of(s) for s in neutral} - gitems - titems
    pitems = {item_of(s) for s in pred | neutral_pred} - nitems
    item = prf(pitems, gitems)
    by_path_gold, by_path_trap = defaultdict(set), defaultdict(set)
    for s, p in gold.items():
        by_path_gold[p].add(s)
    for s, p in traps.items():
        by_path_trap[p].add(s)
    return {
        "method": method, "case_id": cid, "case_type": meta["case_type"], "n_docs": meta["n_docs"],
        "cell": cell, "item": item,
        "trap_rate_cell": len(pred & tset) / len(pred) if pred else 0.0,
        "trap_rate_item": len(pitems & titems) / len(pitems) if pitems else 0.0,
        "trap_hits": sorted(pred & tset),
        "extra_cells": sorted(pred - gset - tset - neutral),
        "neutral_cells": sorted(neutral_pred),
        "path_gold": {p: len(v) for p, v in by_path_gold.items()},
        "path_tp": {p: len(v & pred) for p, v in by_path_gold.items()},
        "trap_path_total": {p: len(v) for p, v in by_path_trap.items()},
        "trap_path_hit": {p: len(v & pred) for p, v in by_path_trap.items()},
        "missed": sorted(gset - pred), "invalid_edits": len(invalid), "nonexistent_sites": nonexist,
        "n_pred_raw": len(rec.get("edits", [])),
        "input_tokens": rec.get("input_tokens") or 0, "output_tokens": rec.get("output_tokens") or 0,
        "n_calls": rec.get("n_calls"), "seconds": rec.get("seconds") or 0.0, "error": rec.get("error"),
        "content": content_check(cid, rec, imp["items"]),
    }


def content_check(cid, rec, gold_items):
    """Content of correctly located gold cells, judged from the gold new_value and the request."""
    req = read_input(cid, "request.txt").strip()
    t1 = [c for c in parse_request(req) if c["kind"] == "T1"]
    pred = {}
    for e in rec.get("edits", []):
        s = norm_edit(e)
        if s:
            pred[s] = e
    out = {"tp": 0, "ok": 0, "by_kind": defaultdict(lambda: [0, 0]), "t1_new": 0, "t1_old_left": 0, "t1_n": 0,
           "n_judge": sum(1 for g in gold_items if str(g.get("new_value") or "").strip()),
           "na": bool(rec.get("edits")) and all(e.get("new_text") is None for e in rec.get("edits", []))}
    for g in gold_items:
        e = pred.get(g["site"])
        if e is None or e.get("new_text") is None:
            continue
        text = str(e.get("new_text") or "")
        nv = str(g.get("new_value") or "")
        if not nv.strip():
            continue
        if g.get("op") == "insert":
            kind = "insert"
            ok = bool(text.strip()) and (text.strip() == nv.strip() if g["cell"] == "번호" else True)
        elif REQ_ID.search(nv) and g["path"] in ("trace", "same_id") and not t1:
            kind = "req_list"
            ok = set(re.sub(r"\s", "", x) for x in REQ_ID.findall(text)) == set(re.sub(r"\s", "", x) for x in REQ_ID.findall(nv))
        elif nv.strip() == "삭제":
            kind = "delete_mark"
            ok = text.strip() == "삭제"
        elif t1 and any(has_value(nv, c["new"]) or nv == c["new"] for c in t1):
            kind = "value"
            c = next(c for c in t1 if has_value(nv, c["new"]) or nv == c["new"])
            has_new, old_left = has_value(text, c["new"]), has_value(text, c["old"]) and not has_value(c["new"], c["old"])
            ok = has_new and not old_left
            out["t1_n"] += 1
            out["t1_new"] += has_new
            out["t1_old_left"] += old_left
        elif REQ_ID.search(nv):
            kind = "req_list"
            ok = set(re.sub(r"\s", "", x) for x in REQ_ID.findall(text)) == set(re.sub(r"\s", "", x) for x in REQ_ID.findall(nv))
        else:
            kind = "other"
            ok = re.sub(r"\s", "", text) == re.sub(r"\s", "", nv)
        out["tp"] += 1
        out["ok"] += ok
        out["by_kind"][kind][0] += 1
        out["by_kind"][kind][1] += ok
    out["by_kind"] = dict(out["by_kind"])
    return out


# ---------------------------------------------------------------- aggregation

def mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else None


def summarize(rows):
    ctp = sum(r["content"]["tp"] for r in rows)
    return {"n": len(rows),
            "cell_f1": mean(r["cell"]["f1"] for r in rows),
            "cell_precision": mean(r["cell"]["precision"] for r in rows),
            "cell_recall": mean(r["cell"]["recall"] for r in rows),
            "item_f1": mean(r["item"]["f1"] for r in rows),
            "trap_rate_cell": mean(r["trap_rate_cell"] for r in rows),
            "content_accuracy": sum(r["content"]["ok"] for r in rows) / ctp if ctp else None,
            "missed_cell_rate": 1 - sum(r["cell"]["tp"] for r in rows) / max(1, sum(r["cell"]["n_gold"] for r in rows)),
            "tokens_in": mean(r["input_tokens"] for r in rows), "tokens_out": mean(r["output_tokens"] for r in rows),
            "llm_calls": mean(r["n_calls"] or 0 for r in rows), "seconds": mean(r["seconds"] for r in rows),
            "errors": sum(1 for r in rows if r["error"])}


def aggregate(rows):
    out = {"overall": summarize(rows), "by_type": {}, "by_path": {}, "by_ndocs": {}}
    for t in ("T1", "T2", "T3"):
        tr = [r for r in rows if r["case_type"] == t]
        if tr:
            out["by_type"][t] = summarize(tr)
    for p in PATHS:
        g = sum(r["path_gold"].get(p, 0) for r in rows)
        tp = sum(r["path_tp"].get(p, 0) for r in rows)
        tt = sum(r["trap_path_total"].get(p, 0) for r in rows)
        th = sum(r["trap_path_hit"].get(p, 0) for r in rows)
        out["by_path"][p] = {"gold": g, "recall": tp / g if g else None, "traps": tt,
                             "trap_hit_ratio": th / tt if tt else None}
    for n in (1, 2, 3):
        nr = [r for r in rows if r["n_docs"] == n]
        if nr:
            out["by_ndocs"][n] = {"n": len(nr), "cell_f1": mean(r["cell"]["f1"] for r in nr)}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pred_dir", help="folder with <case>.json predictions")
    ap.add_argument("--split", default="all_180", help="case list in data/sleepcoach_v0.3.1/splits/")
    ap.add_argument("--per-case", default="", help="write per-case rows to this .jsonl file")
    ap.add_argument("--json", default="", help="write the aggregate to this .json file")
    a = ap.parse_args()

    metas = load_cases()
    cids = (DATA / "splits" / f"{a.split}.txt").read_text(encoding="utf-8").split()
    pred_dir = Path(a.pred_dir)
    rows, missing = [], []
    for cid in cids:
        p = pred_dir / f"{cid}.json"
        if not p.exists():
            missing.append(cid)
            continue
        rows.append(score_case(json.loads(p.read_text(encoding="utf-8")), cid, metas[cid], method=pred_dir.parent.name))
    if missing:
        print(f"warning: {len(missing)} cases have no prediction and are skipped: {missing[:5]}")
    agg = aggregate(rows)
    o = agg["overall"]
    print(f"{a.split}: n={o['n']} cell F1 {o['cell_f1']:.3f}  P {o['cell_precision']:.3f}  "
          f"R {o['cell_recall']:.3f}  trap rate {o['trap_rate_cell']:.3f}  content acc {o['content_accuracy']:.3f}  "
          f"missed cells {o['missed_cell_rate']:.3f}")
    for t, s in agg["by_type"].items():
        print(f"  {t}: n={s['n']} cell F1 {s['cell_f1']:.3f}  trap rate {s['trap_rate_cell']:.3f}")
    print("  path recall: " + ", ".join(f"{p} {v['recall']:.3f} ({v['gold']})" for p, v in agg["by_path"].items() if v["gold"]))
    print(f"  per case: LLM calls {o['llm_calls']:.2f}, input tokens {o['tokens_in']:.0f}, output tokens {o['tokens_out']:.0f}")
    if a.per_case:
        with open(a.per_case, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    if a.json:
        Path(a.json).write_text(json.dumps(agg, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
