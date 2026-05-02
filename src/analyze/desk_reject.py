"""
Compute the desk-reject-risk rate.

A pair is "desk-reject worthy" if S2's stored author name, used as-is in a
bibliography, would not correctly identify the actual author of the paper.
Concretely we count any sub-class that represents a non-abbreviation
disagreement on the author's name string:

    family_disagree         different surname (incl. affiliation strings)
    given_substitution      same surname, completely different given name
    given_truncated         multi-character truncation (Shuaiyang -> Shuai)
                            -- a complete pinyin syllable IS a different name
    given_extended          invented extension (Yuan -> Yuanfei)
    given_typo              single-character typo on multi-char given
                            (Yaoqing -> Yaoqin, Pengpeng -> Pengcheng)
    family_compound_split   multi-token surname collapsed to wrong piece
                            (Hoang-Dieu Vu -> V. Dieu)

We deliberately exclude:
    initialized             "G." for "Guobing" -- accepted academic abbreviation
    family_typo             pure transliteration (Tanis -> Tanics) -- same person
    other                   encoding artifacts -- same person
    given_token_reorder     same multiset, different order -- same person
    alignment_swap          Hungarian artefact -- already not a wrong_name

Pairs marked `version_drift` (S2 matches some earlier arXiv version of the
paper) are also excluded.

We then compute, for various bibliography sizes N (number of cited
papers), the probability that at least one citation is desk-reject worthy
under the simplifying assumption that all N references are 2026 arXiv
papers and errors are independent across them. This is the headline
"if you build your ICLR bib from S2..." statistic.

Inputs:
    data/intermediate/results_T1_versioned.jsonl   (post-alignment-swap, with version_drift annotations)
    data/intermediate/subclassed_pairs.jsonl       (per-pair subclass labels)

Outputs:
    data/final/desk_reject_papers.jsonl
    data/final/desk_reject_pairs.jsonl
    data/final/propagation_table.csv
    Console summary.
"""
from __future__ import annotations
import csv, json, math, sys
from pathlib import Path
from collections import Counter, defaultdict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import (RESULTS_T1_VERSIONED, SUBCLASSED, ARXIV, S2_T1,
                   DESK_REJECT_PAPERS, DESK_REJECT_PAIRS,
                   PROPAGATION_TABLE_CSV)
from analyze import different_person as dp
from classify.spurious_rules import is_spurious

DESK_REJECT_SUBCLASSES = {
    "family_disagree",
    "given_substitution",
    "given_truncated",
    "given_extended",
    "given_typo",
    "family_compound_split",
}

# Use the same admission logic as `different_person.py --tier 2`: hyphenation-
# only differences (`Zhengjun` <-> `Zheng-Jun`) and dropped honorifics /
# particles (`Md Mahbub Hasan` <-> `Mahbub Hasan`) are excluded as same-person
# so they are NOT counted as desk-reject worthy.
dp.INCLUDED = DESK_REJECT_SUBCLASSES
dp.TIER = 2

def wilson(k: int, n: int, z: float = 1.96):
    if n == 0: return (0.0, 0.0)
    p = k / n; denom = 1 + z*z/n
    centre = (p + z*z/(2*n)) / denom
    half = (z * math.sqrt(p*(1-p)/n + z*z/(4*n*n))) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))

def main():
    # subclass index
    sub = {}
    with SUBCLASSED.open() as f:
        for ln in f:
            r = json.loads(ln)
            sub[(r["arxiv_id"], r["arxiv_name"], r["s2_name"])] = r["subclass"]

    # arXiv / S2 full author lists (needed for R12 full-list spurious check)
    arxiv_authors: dict[str, list[str]] = {}
    with ARXIV.open() as f:
        for ln in f:
            r = json.loads(ln)
            arxiv_authors[r["arxiv_id"]] = [a.get("full") or "" for a in r.get("authors", [])]
    s2_authors: dict[str, list[str]] = {}
    with S2_T1.open() as f:
        for ln in f:
            r = json.loads(ln)
            if r.get("found"):
                s2_authors[r["arxiv_id"]] = [a.get("name") or "" for a in (r.get("authors") or [])]

    n_papers = 0
    desk_papers: set[str] = set()
    desk_pair_records = []
    by_subclass = Counter()
    spurious_by_rule = Counter()
    n_pre_rule_pairs = 0
    n_post_rule_pairs = 0
    paper_examples_per_subclass: dict[str, list] = defaultdict(list)

    with RESULTS_T1_VERSIONED.open() as f:
        for ln in f:
            r = json.loads(ln)
            n_papers += 1
            paper_has_dr = False
            for p in r.get("pairs", []):
                if p.get("label") != "wrong_name": continue
                if p.get("version_drift"): continue
                sc = sub.get((r["arxiv_id"], p["arxiv"], p["s2"]), "?")
                if sc not in DESK_REJECT_SUBCLASSES: continue
                if not dp.is_different_person(p["arxiv"], p["s2"], sc): continue
                n_pre_rule_pairs += 1
                # Apply rule-based spurious filter (with full author lists
                # so R12 can detect alignment-artefact pairs whose actual
                # author is present elsewhere in S2's list).
                spurious_label = is_spurious(
                    p["arxiv"], p["s2"],
                    arxiv_full=arxiv_authors.get(r["arxiv_id"], []),
                    s2_full=s2_authors.get(r["arxiv_id"], []),
                )
                if spurious_label:
                    spurious_by_rule[spurious_label] += 1
                    continue
                n_post_rule_pairs += 1
                desk_pair_records.append({
                    "arxiv_id": r["arxiv_id"],
                    "subclass": sc,
                    "arxiv_name": p["arxiv"],
                    "s2_name": p["s2"],
                    "title": (r.get("title_arxiv") or "")[:120],
                })
                by_subclass[sc] += 1
                paper_has_dr = True
                if len(paper_examples_per_subclass[sc]) < 5:
                    paper_examples_per_subclass[sc].append(
                        (r["arxiv_id"], p["arxiv"], p["s2"]))
            if paper_has_dr:
                desk_papers.add(r["arxiv_id"])

    # per-paper with metadata
    paper_to_pairs: dict[str, list] = defaultdict(list)
    for rec in desk_pair_records:
        paper_to_pairs[rec["arxiv_id"]].append(rec)

    # write outputs
    with DESK_REJECT_PAIRS.open("w") as f:
        for rec in desk_pair_records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    with DESK_REJECT_PAPERS.open("w") as f:
        for aid, pairs in paper_to_pairs.items():
            f.write(json.dumps({
                "arxiv_id": aid,
                "n_pairs": len(pairs),
                "pairs": [{k: v for k, v in p.items() if k != "arxiv_id"} for p in pairs],
            }, ensure_ascii=False) + "\n")

    # summary
    n_dr = len(desk_papers)
    rate = n_dr / n_papers if n_papers else 0
    lo, hi = wilson(n_dr, n_papers)

    print("=" * 60)
    print("DESK-REJECT RISK SUMMARY")
    print("=" * 60)
    print(f"Total papers in audit:                       {n_papers}")
    print(f"Pairs before spurious-rule filter:           {n_pre_rule_pairs}")
    print(f"Pairs filtered as spurious by rules:         {sum(spurious_by_rule.values())}")
    if spurious_by_rule:
        for label, k in spurious_by_rule.most_common():
            print(f"  {label:32s} {k:>6d}")
    print(f"Pairs after spurious-rule filter:            {n_post_rule_pairs}")
    print(f"Distinct papers with >=1 surviving pair:     {n_dr}")
    print(f"\nPER-PAPER DESK-REJECT RATE: {rate:.4%}  95% CI [{lo:.4%}, {hi:.4%}]\n")

    print("By contributing subclass:")
    for sc in sorted(DESK_REJECT_SUBCLASSES, key=lambda k: -by_subclass[k]):
        print(f"  {sc:24s} {by_subclass[sc]:>6d} pairs")

    # propagation table
    print(f"\nPROPAGATION: P(>= 1 desk-reject-worthy citation in N references)")
    print(f"{'N':>5}  {'P(>=1 DR)':>10}")
    rows = []
    p = rate
    for n in [5, 10, 15, 20, 25, 30, 40, 50, 75, 100, 150, 200]:
        prob = 1 - (1 - p)**n
        rows.append({"N": n, "p_per_paper": p, "p_at_least_one_dr": prob})
        print(f"{n:>5d}  {prob*100:>9.2f}%")

    with PROPAGATION_TABLE_CSV.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["N", "p_per_paper", "p_at_least_one_dr"])
        w.writeheader(); w.writerows(rows)

    # examples per subclass
    print("\nExamples per subclass:")
    for sc in sorted(DESK_REJECT_SUBCLASSES, key=lambda k: -by_subclass[k]):
        if not paper_examples_per_subclass[sc]: continue
        print(f"\n  [{sc}]")
        for aid, ax, s2 in paper_examples_per_subclass[sc][:3]:
            print(f"    {aid}  arXiv `{ax}`  ->  S2 `{s2}`")

    print(f"\nWrote: {DESK_REJECT_PAPERS}")
    print(f"Wrote: {DESK_REJECT_PAIRS}")
    print(f"Wrote: {PROPAGATION_TABLE_CSV}")

if __name__ == "__main__":
    main()
