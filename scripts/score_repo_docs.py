"""Score predictions on data/repo_docs_g4 (open-source documentation set).

Gold lines, trap lines and predicted line ranges are mapped to the same document units (paragraph, list item,
table row, code line, heading) and compared at that level. The origin unit named in the request is removed from
gold and prediction. Each predicted edit needs {"file": ..., "lines": [start, end]} in the parent-commit documents.

Usage:
  python scripts/score_repo_docs.py results/<run>/predictions
"""
import argparse
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CASES = REPO / "data" / "repo_docs_g4" / "cases"

LIST_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)]|#\.)\s+")
TABLE_RE = re.compile(r"^\s*(?:\|.*\||\+[-=+]+\+)\s*$")
RST_UNDER = re.compile(r"^([=\-~^\"'`#*+])\1{2,}\s*$")
FENCE_RE = re.compile(r"^\s*(```|~~~)")


def units(lines):
    """lines -> [(first line, last line, kind)], 1-based and inclusive. Blank lines are not units."""
    out, i, n = [], 0, len(lines)
    in_code, code_indent = False, None
    while i < n:
        ln = lines[i]
        s = ln.strip()
        if FENCE_RE.match(ln):
            in_code = not in_code
            i += 1
            continue
        if in_code:
            if s:
                out.append((i + 1, i + 1, "code"))
            i += 1
            continue
        if not s:
            i += 1
            continue
        if code_indent is not None and (ln.startswith(" " * code_indent) or ln.startswith("\t")):
            out.append((i + 1, i + 1, "code"))
            i += 1
            continue
        code_indent = None
        if s.startswith("#") or (i + 1 < n and RST_UNDER.match(lines[i + 1].strip()) and len(lines[i + 1].strip()) >= len(s) * 0.5):
            out.append((i + 1, i + 1, "heading"))
            i += 2 if not s.startswith("#") else 1
            continue
        if RST_UNDER.match(s):
            i += 1
            continue
        if TABLE_RE.match(ln):
            out.append((i + 1, i + 1, "table"))
            i += 1
            continue
        kind = "list" if LIST_RE.match(ln) else "para"
        j = i + 1
        while j < n and lines[j].strip() and not LIST_RE.match(lines[j]) and not TABLE_RE.match(lines[j]) \
                and not FENCE_RE.match(lines[j]) and not lines[j].strip().startswith("#") \
                and not (j + 1 < n and RST_UNDER.match(lines[j + 1].strip())):
            j += 1
        out.append((i + 1, j, kind))
        if s.endswith("::"):  # rst literal block: the indented lines that follow are code lines
            code_indent = 2
        i = j
    return out


def unit_of_line(us, line):
    for k, (a, b, _) in enumerate(us):
        if a <= line <= b:
            return k
    return None


def score_case(case_dir, pred, exclude_origin=True):
    case_dir = Path(case_dir)
    gold = json.loads((case_dir / "gold" / "gold.json").read_text(encoding="utf-8"))
    us = {}

    def u(f):
        if f not in us:
            p = case_dir / "input" / f
            us[f] = units(p.read_text(encoding="utf-8").splitlines()) if p.exists() else []
        return us[f]

    def key(f, line):
        k = unit_of_line(u(f), line)
        return None if k is None else (f, k)

    origin = key(gold["origin"]["file"], gold["origin"]["line"])
    g = {key(x["file"], x["line"]) for x in gold["changed"]} - {None}
    t = {key(x["file"], x["line"]) for x in gold["traps"]} - {None} - g
    p = set()
    for e in pred.get("edits", []):
        f, lines = e.get("file"), e.get("lines")
        if not f or not lines:
            continue
        for k, (a, b, _) in enumerate(u(f)):
            if a <= lines[1] and lines[0] <= b:
                p.add((f, k))
    if exclude_origin:
        g, t, p = g - {origin}, t - {origin}, p - {origin}
    tp, fp, fn = len(p & g), len(p - g), len(g - p)
    prec = tp / (tp + fp) if tp + fp else (1.0 if not g else 0.0)
    rec = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {"case_id": gold["case_id"], "tp": tp, "fp": fp, "fn": fn, "precision": round(prec, 4),
            "recall": round(rec, 4), "f1": round(f1, 4), "n_gold": len(g), "n_traps": len(t),
            "trap_rate": round(len(p & t) / len(t), 4) if t else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pred_dir", help="folder with <case>.json predictions")
    ap.add_argument("--cases", default=str(CASES))
    ap.add_argument("--json", default="", help="write the summary and per-case rows to this .json file")
    a = ap.parse_args()
    rows = []
    for cdir in sorted(Path(a.cases).iterdir()):
        pf = Path(a.pred_dir) / f"{cdir.name}.json"
        if not pf.exists():
            continue
        pred = json.loads(pf.read_text(encoding="utf-8"))
        r = score_case(cdir, pred)
        r.update({k: pred.get(k) for k in ("input_tokens", "output_tokens", "n_calls", "seconds", "error")})
        rows.append(r)
    if not rows:
        raise SystemExit(f"no predictions found in {a.pred_dir}")

    def mean(k):
        vals = [r[k] for r in rows if r[k] is not None]
        return round(sum(vals) / max(1, len(vals)), 4)
    tp, fp, fn = (sum(r[k] for r in rows) for k in ("tp", "fp", "fn"))
    summary = {"n": len(rows), "f1_macro": mean("f1"), "precision_macro": mean("precision"),
               "recall_macro": mean("recall"), "trap_rate": mean("trap_rate"),
               "f1_micro": round(2 * tp / (2 * tp + fp + fn), 4) if tp + fp + fn else None,
               "tokens_in": mean("input_tokens"), "tokens_out": mean("output_tokens"),
               "errors": sum(1 for r in rows if r["error"])}
    print(f"n={summary['n']} F1 {summary['f1_macro']:.3f}  P {summary['precision_macro']:.3f}  "
          f"R {summary['recall_macro']:.3f}  trap rate {summary['trap_rate']}")
    if a.json:
        Path(a.json).write_text(json.dumps({**summary, "cases": rows}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
