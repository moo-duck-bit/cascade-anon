"""Run CASCADE on dataset cases and save one prediction and one log per case.

Only the case's input/ folder is passed to CASCADE; the read guard inside the package blocks gold files.
Cases that already have a prediction are skipped, so an interrupted run can be resumed.

Examples:
  python scripts/run_cascade.py --split t1_t3_135 --name cascade_full
  python scripts/run_cascade.py --cases T1_01,T3_12 --name smoke
  python scripts/run_cascade.py --split all_180 --name no_verifier --set verifier=false
  python scripts/run_cascade.py --split all_180 --name full_b --base-url http://127.0.0.1:8102/v1

Output: results/<name>/predictions/<case>.json and results/<name>/logs/<case>.json
"""
import argparse
import json
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from cascade import config as cfg  # noqa: E402
from cascade.run import run_case  # noqa: E402

DATA = REPO / "data" / "sleepcoach_v0.3.1"


def parse_set(items):
    out = {}
    for it in items:
        k, _, v = it.partition("=")
        try:
            out[k] = json.loads(v)
        except json.JSONDecodeError:
            out[k] = v
    return out


def case_ids(args):
    if args.cases:
        return args.cases.split(",")
    if args.split == "all":  # every case folder under --cases-dir (e.g. data/repo_docs_g4/cases)
        return sorted(p.name for p in Path(args.cases_dir).iterdir() if (p / "input").is_dir())
    return (DATA / "splits" / f"{args.split}.txt").read_text(encoding="utf-8").split()


def run_one(cid, cases_dir, config, name, out, work_root, keep_work):
    pred_path = out / "predictions" / f"{cid}.json"
    if pred_path.exists():
        return cid, None
    work = work_root / name / cid
    shutil.rmtree(work, ignore_errors=True)
    pred, log = run_case(cases_dir / cid / "input", config, work_dir=work, case_id=cid, method=name)
    log_path = out / "logs" / f"{cid}.json"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    pred["log_path"] = str(log_path.relative_to(out))
    pred_path.parent.mkdir(parents=True, exist_ok=True)
    pred_path.write_text(json.dumps(pred, ensure_ascii=False, indent=1), encoding="utf-8")
    if not keep_work:
        shutil.rmtree(work, ignore_errors=True)
    return cid, pred


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True, help="run name; output goes to results/<name>/")
    ap.add_argument("--split", default="t1_t3_135",
                    help="case list in data/sleepcoach_v0.3.1/splits/, or 'all' for every case under --cases-dir")
    ap.add_argument("--cases", default="", help="comma-separated case ids (overrides --split)")
    ap.add_argument("--cases-dir", default=str(DATA / "cases"))
    ap.add_argument("--preset", default="full", help="config preset (see src/cascade/config.py)")
    ap.add_argument("--set", nargs="*", default=[], help="config overrides key=value (value read as JSON)")
    ap.add_argument("--base-url", default="", help="OpenAI-compatible chat endpoint (default from config)")
    ap.add_argument("--embed-url", default="", help="query embedding endpoint for dense retrieval")
    ap.add_argument("--out", default=str(REPO / "results"))
    ap.add_argument("--work", default=str(REPO / "work"), help="scratch folder for edited document copies")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--keep-work", action="store_true")
    a = ap.parse_args()

    over = parse_set(a.set)
    if a.base_url:
        over["base_url"] = a.base_url
    if a.embed_url:
        over["embed_url"] = a.embed_url
    config = cfg.preset(a.preset, **over)
    out = Path(a.out).resolve() / a.name
    cids = case_ids(a)
    t0 = time.time()
    job = lambda c: run_one(c, Path(a.cases_dir), config, a.name, out, Path(a.work).resolve(), a.keep_work)  # noqa: E731
    with ThreadPoolExecutor(a.workers) as ex:
        for cid, pred in ex.map(job, cids):
            if pred is None:
                print(f"{cid} skip (exists)", flush=True)
                continue
            print(f"{cid} edits={pred['n_pred']} calls={pred['n_calls']} tok={pred['input_tokens']}+"
                  f"{pred['output_tokens']} {pred['seconds']}s stop={pred['stop_reason']} err={pred['error']}", flush=True)
    print(f"{a.name}: {len(cids)} cases, {time.time() - t0:.0f}s, config {config.hash()}", flush=True)


if __name__ == "__main__":
    main()
