# CASCADE

This repository accompanies the paper submission. It contains the change-propagation benchmark built from medical device software documentation, the CASCADE framework, the scorer, and the predictions and logs of the CASCADE run reported in the paper.

A case gives a change request (for example, the account lock time of one requirement changes from 15 to 20 minutes) and the documents before the change. The task is to find every cell across the documents that must change, write the new text, and leave alone the cells that only look related (same value but a different fact, or linked but unaffected). CASCADE builds a cell graph from the documents, collects candidate cells through trace links, shared requirement ids and a normalized value index, asks the LLM to judge relevance in one batch, edits through typed operations, and re-checks the result with deterministic verifiers.

## Layout

```
data/
  sleepcoach_v0.3.1/     main benchmark, 180 cases (see data/README.md)
  repo_docs_g4/          24 cases from open-source project documentation (generality check)
  regulation_corpus/     public regulatory guidelines used for retrieval, chunked, with the embedding cache
  SHA256SUMS
src/cascade/             the framework (Python package)
  domain_packs/          document conventions per domain (ec_sw for the benchmark, generic_text for plain text)
  prompts/               LLM prompts
  FROZEN.json            hashes of the frozen configuration, prompts, rule tables and code
scripts/
  run_cascade.py         run CASCADE on cases
  score.py               score predictions
server/                  vLLM and embedding server launchers
results/cascade_full/    predictions and logs of the paper run (Qwen3-32B-FP8, all 180 cases)
tests/                   unit and integration tests (mock LLM, no GPU needed)
```

Documents, prompts and code comments are in Korean, since the benchmark documents are Korean regulatory documents.

## Setup

Python 3.11.

```bash
pip install -r requirements.txt
```

Running CASCADE itself also needs an OpenAI-compatible LLM endpoint and, for dense retrieval, a BGE-M3 query embedding endpoint. The paper used vLLM 0.8.5 with Qwen3-32B-FP8 on one 48GB GPU:

```bash
GPU=0 PORT=8100 server/serve_llm.sh
CUDA_VISIBLE_DEVICES=1 python server/embed_server.py serve --port 8101
```

The embedding server needs `FlagEmbedding`. The corpus chunk embeddings are already in `data/regulation_corpus/cache/`, so the server only embeds queries.

## Checks without a GPU

```bash
PYTHONPATH=src python -m pytest tests -q
PYTHONPATH=src python -m cascade.freeze --check
python scripts/score.py results/cascade_full/predictions --split all_180
python scripts/score.py results/cascade_full/predictions --split t1_t3_135
```

The scorer prints the numbers of the paper run: cell F1 0.944 on all 180 cases, and 0.929 on the 135-case primary set (T1 and T3 without attribute changes; trap rate 0.059, content accuracy 0.901).

Deletion cases need no LLM call, so they can be rerun end to end without any server:

```bash
python scripts/run_cascade.py --name delete_check --cases T3_01,T3_02,T3_03 \
  --base-url http://127.0.0.1:9/v1 --embed-url http://127.0.0.1:9/embed
```

The edits match `results/cascade_full/predictions` exactly.

## Running CASCADE

```bash
python scripts/run_cascade.py --split all_180 --name rerun
python scripts/score.py results/rerun/predictions --split all_180
```

`--split` takes a case list from `data/sleepcoach_v0.3.1/splits/` (`all_180`, `t1_t3_135`, `T1`, `T2`, `T3`), and `--cases` takes explicit ids. Runs resume: cases that already have a prediction are skipped. Use `--base-url` to point at another server and `--workers` to set concurrency.

Ablations are config presets or overrides:

```bash
python scripts/run_cascade.py --split t1_t3_135 --name no_relevance --preset no_relevance
python scripts/run_cascade.py --split t1_t3_135 --name no_value_index --preset no_value_index
python scripts/run_cascade.py --split t1_t3_135 --name no_verifier --preset no_verifier
python scripts/run_cascade.py --split t1_t3_135 --name ledger_like --preset ledger_like
```

Other presets are `no_rules`, `no_retrieval` and `fake_feedback`. Single flags can be overridden with `--set key=value` (for example `--set loop_k=0`); all flags are in `src/cascade/config.py`. The `full` preset with the default endpoints has config hash `31fb367887edac80`, the value recorded in `FROZEN.json` and in every log of the paper run.

Decoding is greedy (temperature 0, fixed seed), but vLLM batching still changes some outputs between runs. Three full runs on the 180 cases gave cell F1 0.944 ± 0.002.

## Answer isolation

CASCADE reads only the case `input/` folder, its own package files and the regulation corpus. `src/cascade/guard.py` enforces this with an allowlist and a Python audit hook on every `open` during a run; gold files, case metadata, dataset rules and splits, the scorer and results are on a deny list. Each log records the files read and any violation; the paper run has none.

## Data

See `data/README.md` for the case format, the gold annotation, the propagation paths and the rules for using the data. Verify file integrity with `cd data && sha256sum -c SHA256SUMS`.
