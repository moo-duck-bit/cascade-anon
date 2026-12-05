# Data

Three parts: the main benchmark built from the documentation of a fictitious medical device software product (180 cases), a smaller set built from real open-source project documentation (24 cases), and the public regulatory guideline corpus that methods may retrieve from.

## Rules for methods

A method may read only `cases/<case>/input/` and `regulation_corpus/`. Everything else is for scoring and analysis: `gold/`, `meta.json`, `cases/index.json`, `rules/`, `splits/` and `repo_docs_g4/manifest.json`. `meta.json` and `index.json` contain gold statistics (cells per path), and `rules/dataset_rules.json` contains the rules that generated the T2 gold, so giving any of them to a method leaks the answer.

## sleepcoach_v0.3.1: main benchmark

### Documents

The product is a fictitious insomnia CBT app regulated as medical device software. Each case contains one to three of its regulatory documents as .docx: MDSR (software requirements specification), MDDR (software design specification) and XXCS (cybersecurity verification report). A requirement (Req) is defined in MDSR, designed under the same number in MDDR, and verified in the XXCS rows of the security items it is linked to (item ids such as IA-01 or SI-06). All documents are in Korean.

### Case types

- T1, value change (72 cases). The value of one fact changes, for example the account lock time from 15 to 20 minutes. Every other cell that states the same fact must change too; cells that hold the same value but state a different fact are traps.
- T2, attribute change (36 cases). A cybersecurity attribute of the product changes, for example whether it is linked to an automated process. Under the exemption rules of the cybersecurity guideline, the applicability of XXCS security items and the related cells change. Some cases change one to three attributes at once.
- T3, requirement addition or deletion (72 cases): 30 deletions, 24 additions, 9 additions combined with a value change and 9 additions combined with an attribute change. A deletion marks the Req cells as deleted ('삭제') and removes the Req number from link cells. An addition creates a new Req block and adds its number to the link cells.

The 135-case primary set (`splits/t1_t3_135.txt`) is T1 plus T3 without attribute changes.

### Case folder

- `input/request.txt`: the structured change request in one line, e.g. `Req. 2 '계정 잠금'의 계정 잠금 시간을 15분에서 20분으로 변경한다.` Compound requests are joined with '또한'.
- `input/request_nl.txt`: the same request in free natural language.
- `input/*.docx`: the documents before the change.
- `input/site_index.md`: every cell address with its text, one per line, so methods need not parse .docx themselves.
- `gold/impact.json`: cells that must change. Each item has site, doc, item, cell, path, op (modify or insert) and new_value (the gold text or value). `neutral` lists cells whose editing is neither right nor wrong; they are excluded from scoring.
- `gold/must_not_touch.json`: trap cells, each with the reason it must stay unchanged (same value but a different fact, or linked but unaffected).
- `meta.json`: type, subtype, documents, gold cells per path, trap count, the request and the review status.

### Cell addresses

A cell is written `[doc | item | cell]`, e.g. `[MDSR | Req. 2 | 기준#p1]` is the first paragraph of the criteria cell of Req. 2 in MDSR. `#pN` is the N-th paragraph inside a cell and `#cN` the N-th column of a table row. Cells of a newly added Req use the new number, e.g. `[MDSR | Req. 19 | 제목]`.

### Propagation paths

Every gold cell carries the path through which it has to be found. Over the 180 cases there are 1,673 gold cells and 878 trap cells (1,254 and 574 in the 135-case set).

- origin (563): MDSR cells of the requirement named in the request.
- same_id (178): MDDR cells of the requirement with the same number.
- trace (397): XXCS rows linked to that requirement.
- same_value (208): other cells stating the same fact (other requirements, the general constraints section of MDSR, unlinked XXCS rows).
- rule (327): XXCS cells that change because an exemption rule applies (T2).

### Splits and rules

`splits/` holds `all_180.txt`, `t1_t3_135.txt`, `T1.txt`, `T2.txt`, `T3.txt` and `pending_human_review.txt`. `rules/dataset_rules.json` lists the current attribute values of the product, the eight rules that generated the T2 gold (R01 to R07 and R11) and three rules dropped after review (R08 to R10) with the reason; every rule cites the guideline clause it comes from. `rules/guide3_exceptions.csv` lists all 15 security items with an exemption in the guideline and how each maps to the product and to the dataset rules.

### Pending human review

Rule R11, the 20 T2 cases that were replaced in v0.3.1 (T2_37 to T2_56) and three T3 cases (T3_64, T3_68, T3_69) were selected by rule and passed the automatic checks but have not been reviewed by a person yet. Their gold may still change. They are listed in `splits/pending_human_review.txt` and marked in `review_status` of `meta.json`. None of them is in the 135-case primary set.

### Versions

v0.3 (180 cases) was the first test release. v0.3.1 aligned the T2 rules with the guideline text: rules R08 to R10 were dropped and R11 added, 20 T2 cases were replaced and three T3 cases revised. The 135 cases of the primary set have the same inputs and gold in both versions. The 36-case development set used to tune CASCADE is not included.

### Known limitations

The base documents and cases were generated with Qwen3-32B-FP8, the same model family as the main backbone in the paper. The attribute name of rule R11 (automation_link) is the same as in the CASCADE rule table and cannot be called independent of it; the other attribute names existed in the dataset first. The 23 cases above await human review.

## repo_docs_g4: open-source documentation

24 real commits from three Python projects (requests 5, flask 7, httpx 12) that changed the same value (a version number, a URL, a file name) in several places of the documentation. It checks whether a method works on ordinary text documents.

- `input/docs/`: documentation files (rst, md, ...) at the parent commit.
- `input/request.txt`: the origin location and the value change.
- `gold/gold.json`: old and new value, origin (file, line), the lines the commit changed, and trap lines that contain the same string but must not change.
- `meta.json` and `manifest.json`: repository, commit, parent commit and changed files.

Scoring is done on document units (paragraphs, list items, table rows, code lines) with `scripts/score_repo_docs.py`; the origin unit is excluded. Most commits replace the same string everywhere, so this set does not test telling apart cells with the same value but a different fact. The paper's results on this set used the settings `domain_pack=generic_text`, `graph_mode=generic` and `retrieval=false`, i.e. `python scripts/run_cascade.py --cases-dir data/repo_docs_g4/cases --split all --name repo_docs --set domain_pack=generic_text graph_mode=generic retrieval=false`.

## regulation_corpus

- `guides/`: the three public guideline PDFs of the Korean medical device regulator: cybersecurity (guide3), digital medical device software (guide4) and supplementary review cases (guide5).
- `regs.jsonl`: the PDFs split into 495 clause-level chunks (chunk_id, clause_id, source, source_title, page, section, text).
- `clause_ids.csv`: clause ids such as `첨부3-SI-06-예외`, which the dataset rules and the gold rationale refer to.
- `regs.sha256`: hash of regs.jsonl; all experiments used this corpus.
- `cache/`: BGE-M3 embeddings of the chunks used by dense retrieval.
- `build_corpus.py`: rebuilds regs.jsonl from the PDFs (needs pypdf).

Page numbers printed in guide3 are the PDF page minus 5.
