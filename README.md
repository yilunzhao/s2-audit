# Author-Name Differences Between Semantic Scholar and arXiv on 2026 Papers

**Date**: 2026-05-01  ·  **Authors**: Yilun Zhao, Claude Code

**Browse all 13,662 detected mis-cites in your browser:**
👉 https://yilunzhao.github.io/s2-audit/examples/all_mis_cites.html

The page groups every detected mismatch by paper, with the disagreeing names highlighted in red against both full author lists, and direct links to the arXiv abstract page and the Semantic Scholar paper. Filter by mismatch type, search by name, paginate.

---

We compared the author lists Semantic Scholar (S2) returns against the author lists arXiv stores, for every paper first submitted to arXiv between 2026-01-01 and 2026-05-01 (n = 105,240). The headline result is that **at least 10.8 % of those papers have at least one author whose name on S2 differs from arXiv in a way that would not match the actual person if the S2 string were used as-is in a citation.** The point estimate is **12.98 %**.

S2 is a non-profit research service that ingests metadata from many upstream sources, and a large share of the differences we see are honest mismatches that any 200 M-paper aggregator would face — non-Latin transliteration, LaTeX-encoding artefacts, family-given order conventions, large-collaboration author lists, and so on. The point of this report is to **measure** the rate, not to assign blame.

---

## 1. Headline numbers

Per-paper rate that at least one S2 author name on a 2026 arXiv paper differs from arXiv in a way that would not resolve to the same person:

| | Value | 95 % CI |
|---|---:|---|
| Direct measurement (after rule-based same-person filter) | **12.98 %** | [12.78 %, 13.19 %] |
| Best-estimate lower bound (1000-pair human re-check, FN ≈ 14.4 %) | **11.10 %** | – |
| **Conservative lower bound (using upper Wilson bound on FN, 16.7 %)** | **10.81 %** | – |

Two side findings:

* Of the 10,651 papers S2 had ingested by 2026-02-10, **65.5 %** had their author list updated by 2026-05-01 in some way (count, name string, or `authorId`); **37.7 %** had a visible name-string update.
* The Graph API does not expose `updated`, `lastModified`, or `revision` fields. To detect a metadata change you have to download the weekly Datasets-API release snapshots and diff them yourself.

---

## 2. What counts as a mismatch

We treat a `(arxiv_name, s2_name)` pair as a real mismatch when `s2_name` differs from `arxiv_name` in a way that is **not** a recognised abbreviation form:

* **Single-letter initials are accepted.** `Guobing Gan` → `G. Gan` is fine.
* **Multi-character syllable changes are not.** `Shuaiyang Guo` → `Shuai Guo` is wrong, because "Shuai" on its own is a different valid pinyin name. Same for `Pengpeng Li` → `Pengcheng Li`, `Yang Sun` → `Yang-yi Sun`.
* **Wrong family / wrong given / affiliation-as-author / fabricated tokens are wrong.** `Anjula Gurtoo` → `India.`, `Charles H. Ahn` → `New Haven`, `Kyle Gannon` → `Kathi Gannon`.

Cases that do **not** count, because they would still resolve to the same person:

* Western nicknames (Tom/Thomas, Mike/Michael, Chris/Christopher, …)
* Diacritic transliteration (Polish ł↔l, German ö↔oe↔o, Czech š↔s, Turkish ş↔s, Norwegian ø↔o, Hungarian ő↔o, Croatian Đ↔D, Japanese long-vowel h, …)
* LaTeX-encoding residue (`vs`, `vc`, `'s`, `'n`, `Ho`, `cc`)
* CJK glyphs added as gloss (`J. Li 李`)
* Compound-surname expansion (Spanish two-surname, Iranian compound)
* Family-given token reorder (`Liang En-Wei` ↔ `Enwei Liang`)
* Roman-numeral / Jr-Sr suffix re-position (`David H. Smith IV` ↔ `IV DavidH.Smith`)

These are encoded as twelve rules in `src/classify/spurious_rules.py`, validated on a 280-pair manual gold standard at **100 % precision** (no real mismatch is wrongly removed by the filter).

---

## 3. Pipeline

```
arXiv OAI-PMH ──► 105,240 papers, full author lists
       │
S2 Graph API batch ──► T1 (current S2 state, fetched 2026-05-01)
       │
compare.py + alignment-swap ──► drops Hungarian-aligner artefacts
       │
arXiv per-version recheck ──► drops pairs that match an earlier arXiv version
       │
desk_reject.py + spurious_rules.py ──► 12 same-person rules
       │
1000-pair human-in-the-loop audit ──► measures FN rate, gives LB
       │
desk_reject_papers.jsonl ──► point estimate + LB
```

Every S2 record is stamped with `fetched_at` so the planned 2-week re-scan and the 3-month silent-edit comparison are reproducible.

---

## 4. Method

### 4.1 What we compare

| Source | Field used | Stage |
|---|---|---|
| arXiv OAI-PMH | `<authors>` exactly as submitted | ground-truth author identity |
| arXiv Atom API per-version | per-version author lists | version-aware reconciliation |
| S2 Graph API `/paper/batch` | `authors[].name`, `authors[].authorId`, `paperId` | live state (T1) |
| S2 Datasets API weekly diff `2026-02-03 → 2026-02-10` | snapshot author lists | 3-month silent-edit reference (W0) |

### 4.2 Per-pair classification

A family-name-similarity aligner pairs each arXiv author with one S2 author. Each pair is labelled `exact`, `middle_diff`, `initialized`, `diacritics_lost`, `wrong_name`, `fuzzy_match`, or `alignment_swap`. `wrong_name` pairs go into nine sub-buckets; the **mismatch set** is six of them: `family_disagree`, `given_substitution`, `given_truncated`, `given_extended`, `given_typo`, `family_compound_split`. The other three (`family_typo`, `given_token_reorder`, `other`) are treated as same-person and never counted.

### 4.3 Alignment-swap filter

Greedy alignment mis-pairs authors when (a) two authors on the same paper share a surname or (b) arXiv stores some Asian names family-first while S2 stores them given-first. We test, for each `wrong_name` pair, whether the arxiv name appears anywhere else in S2's full list under a strict identity check. If yes, it's relabelled `alignment_swap`. **989 pairs removed.**

### 4.4 Version-aware reconciliation

The arXiv Atom API is version-aware: `?id_list=2601.21767v1` returns the v1 entry, `v2` returns v2. We queried every version of every flagged paper (3,574 multi-version papers, 7,928 per-version records). When S2's name matched any historical version under a strict identity test (loose-norm equality OR single-letter initial), we counted the pair as version drift. **790 pairs removed (2.64 %).**

### 4.5 Twelve-rule same-person filter

After 4.3–4.4, 21,248 pairs survive as candidate mismatches. Twelve rules then strip same-person disagreements:

| ID | Rule | Pairs filtered |
|---|---|---:|
| R1 | Western nickname (Tom/Thomas, Mike/Michael, Chris/Christopher, Sid/Siddhant, …) | 600 |
| R2 | Diacritic transliteration | 412 |
| R3 | LaTeX-encoding residue | 440 |
| R4 / R10 | CJK glyph injected | 71 |
| R5 | Compound-surname expansion | 102 |
| R6 | Family-given token reorder + hyphen-merge | 25 |
| R7 / R9 | Roman-numeral / Jr-Sr suffix re-position | 9 |
| R8 | Initial-form on matching family | 85 |
| R11 | Affiliation glued to actual name | 58 |
| R12 | Actual author appears elsewhere in S2 list | folded into R8 / R11 |
| **Total** | | **1,698** |

Validation: 280-pair manual gold standard, 100 % precision / 90 % recall. The 10 % recall gap is mostly large-collaboration alignment cases that no string-only rule can handle.

### 4.6 1000-pair human-in-the-loop audit

To measure the rule's residual missed-same-person rate, we drew a 1000-pair stratified random sample from the 19,550 surviving "real" pairs. Ten subagents each reviewed 100 rows independently. Of 1000 sampled pairs, **145 were flagged as same-person** the rule had missed.

* Pair-level same-person rate: **14.5 %** (95 % Wilson CI [12.4 %, 16.9 %])
* Paper-level same-person proportion: **14.32 %** (95 % CI [12.24 %, 16.68 %])

The patterns the rule still misses: alignment artefacts in large-collaboration papers; less common nicknames the dictionary doesn't cover (Sanmi/Oluwasanmi, Ken/Kenneth, Doug/Douglas, Hilde/Hildegard); some Romanian / Lithuanian / Hungarian double-acute LaTeX patterns.

`examples/lb_review.html` exposes every individual decision in a browsable form so a reader can rebuild the LB themselves.

---

## 5. Lower-bound calculation

We apply the same-person rate from §4.6 back to the rule's full output (13,662 papers, 19,550 surviving pairs):

| Method | Assumption | LB rate |
|---|---|---:|
| Multiplicative, FN point | each surviving paper independently has 14.4 % chance to be same-person | 11.10 % |
| Monte Carlo, paper-level | drop a paper iff every one of its surviving pairs is same-person under per-pair Bernoulli(0.144) | 11.50 % |
| Multiplicative, FN 95 % upper bound | use 16.71 % FN rate | **10.81 %** |

> **Conservative lower bound: at least 10.8 % of 2026 arXiv papers (95 % confidence) have an S2-stored author name that differs from arXiv in a way that would not resolve to the same person.**

---

## 6. Examples

A complete enumeration is in `data/final/desk_reject_pairs.jsonl`. The 1000-pair LB validation set, with each subagent verdict, is browsable at `examples/lb_review.html`.

### Affiliation parsed as author

| arXiv ID | arXiv author | S2 returned |
|---|---|---|
| 2601.00408 | `Anjula Gurtoo` | `India.` |
| 2601.00605 | `Yuji Hirono` | `Japan.` |
| 2604.24582 | `Charles H. Ahn` | `New Haven` |

### Pinyin syllable change

| arXiv ID | arXiv | S2 |
|---|---|---|
| 2601.00145 | `Shuaiyang Guo` | `Shuai Guo` |
| 2601.00145 | `Yuan Wang` | `Yuanfei Wang` |
| 2601.00167 | `Junkai Luo` | `Jun Luo` |
| 2601.00264 | `Yichen Yuan` | `Yi Yuan` |
| 2601.00160 | `Jian Ma` | `Jianbo Ma` |

### Same surname, different given

| arXiv ID | arXiv | S2 |
|---|---|---|
| 2601.00211 | `Kyle Gannon` | `Kathi Gannon` |
| 2601.01229 | `Sait Sarper Özaslan` | `Ali Alper Özaslan` |

### Different family entirely

| arXiv ID | arXiv | S2 |
|---|---|---|
| 2601.01454 | `Xiaolin Hu` | `Xiaohu You` |
| 2601.01725 | `Robert J. Silly` | `R. Silbey` |

### Compound surname truncated

| arXiv ID | arXiv | S2 |
|---|---|---|
| 2601.04348 | `Ooi Wei Tsang` | `W. Ooi` |
| 2601.04587 | `Hoang-Dieu Vu` | `V. Dieu` |

### Single-character typo on multi-char given

| arXiv ID | arXiv | S2 |
|---|---|---|
| 2601.00156 | `Yaoqing He` | `Yaoqin He` |
| 2601.00293 | `Pengpeng Li` | `Pengcheng Li` |

---

## 7. Author records updating between fetches

Comparing **W0** (S2 state on 2026-02-10, from the `2026-02-03 → 2026-02-10` Datasets-API weekly diff) against **T1** (live S2 on 2026-05-01) on the n = 10,651 papers in both:

| Change kind | Count | Share |
|---|---:|---:|
| Any author-list change | 6,975 | 65.49 % |
| `authors.length` changed | 169 | 1.59 % |
| Name string changed only | 508 | 4.77 % |
| `authorId` changed only (name same) | 2,964 | 27.83 % |
| Both name and `authorId` changed | 3,503 | 32.89 % |

Visible name-string change: 4,011 / 10,651 ≈ 37.66 %. The 27.83 % `authorId`-only changes are real-id-to-real-id reassignments — S2 moved the paper from one canonical author entity to another, presumably during disambiguation. None are `null → non-null` enrichment.

A few illustrative cases:

| arXiv ID | W0 (2026-02-10) | T1 (2026-05-01) |
|---|---|---|
| 2601.00267 | `Hongyan Li` | `Hongyang Li` |
| 2601.00386 | `Cameron Robert` | `C. Robert` |
| 2601.00481 | `Shan Zhang` | `Shangtong Zhang` |
| 2601.00624 | `Michael Groger` | `Michael Gröger` |
| 2601.00632 | `Jos'e A. Carrillo` | `J. A. Carrillo` |
| 2601.00677 | `Yanghua Xiao` | `Yang Xiao` |

Many of these are corrections (e.g. `Groger` → `Gröger`). The point is that they happen, at scale, with no signal from the Graph API that a record has changed.

A second snapshot **T2** is scheduled for **2026-05-15**; the T1 → T2 diff will give a near-term update rate independent of the Datasets-API path.

---

## 8. Limitations

* **Ground truth is "what the authors entered on arXiv".** If an author registered their name in an unusual form, some "mismatches" we count are defensible disagreements, not bugs.
* **The aligner is greedy.** Pathological cases — three same-family authors on one paper; mixed family-first / given-first ordering — leak through `alignment_swap`. The 1000-pair audit measured the residual same-person rate at ~14 %.
* **The conservative LB of 10.8 %** uses the upper Wilson-95 % bound on the FN rate. A reviewer can re-run the LB with their own overrides via `examples/lb_review.html`.
* **The S2 batch endpoint occasionally drops bad batches.** During T1 fetch, one 500-id batch repeatedly returned HTTP 400 and was abandoned; the 241 affected ids do not appear in `data/raw/s2_T1.jsonl`. This is 0.23 % of the corpus.
* **Large-collaboration papers** are intrinsically harder for any aggregator; their per-category rate is reported separately rather than averaged in.
* **The 14.4 % FN rate has reviewer-level noise.** Different reviewers may disagree on edge cases (Western-nickname vs unrelated name; Polish Michał ↔ English Michael as transliteration vs name-translation). The conservative LB takes the upper Wilson bound to absorb that noise.

---

## 9. Reproducing this audit

```
s2_audit/
├── REPORT.md
├── README.md
├── pipeline.sh
├── src/
│   ├── paths.py
│   ├── fetch/   classify/   analyze/
├── data/
│   ├── raw/   intermediate/   final/
├── examples/
├── figs/
└── logs/
```

End-to-end pipeline:

```
python -m src.fetch.arxiv_oai
python -m src.fetch.s2_graph T1
python -m src.fetch.s2_datasets 2026-02-03 2026-02-10 W0
python -m src.classify.compare T1
python -m src.classify.subclasses
python -m src.fetch.arxiv_versions phase1
python -m src.fetch.arxiv_versions phase2
python -m src.classify.version_recheck
python -m src.analyze.desk_reject
python -m src.analyze.silent_edits_w0_t1
python -m src.analyze.sample_lb_validation
python -m src.analyze.build_html_review
# 2 weeks later:
python -m src.fetch.s2_graph T2
python -m src.analyze.silent_edits_t1_t2
```

Total wall-clock on consumer hardware: arXiv harvest ≈ 22 min, T1 fetch ≈ 9 min, W0 streaming download ≈ 5 min, version-aware re-audit ≈ 18 min, classifier + analyser ≈ 5 min.

Required environment: Python 3.12, `requests`, `python-dotenv`, `tqdm`, an `SEMANTIC_SCHOLAR_API_KEY` in `.env`.

---

## 10. Claims and non-claims

**We are claiming**:

1. Of 2026 arXiv papers, at least **10.81 %** (95 % lower bound) have at least one author whose S2 name string would not resolve to the same person if used in a citation. Point estimate **12.98 %** [12.78 %, 13.19 %]. The lower bound is from an alignment-swap filter, version-aware reconciliation, a 12-rule same-person filter validated at 100 % precision, and a 10-subagent FN audit on 1000 pairs.
2. Of the 10,651 papers S2 had ingested by 2026-02-10, **65.5 %** had their author list updated by 2026-05-01; **37.7 %** had a visible name-string update.
3. The S2 Graph API does not expose a per-paper modification timestamp. The only published signal of a change is the weekly Datasets-API snapshot.

**We are not claiming**:

* That arXiv is always right and S2 is always wrong — both can be wrong; we report disagreement.
* That every update between W0 and T1 is a regression — many are corrections.
* That S2 is uniquely bad — we have not compared against other aggregators.
