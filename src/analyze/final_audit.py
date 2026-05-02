"""
Compute the final, version-reconciled audit numbers. A pair is excluded
from the error count whenever it was matched against any historical
version of the paper (i.e. its `version_drift` flag is True in
results_T1_versioned.jsonl). Hard-error / Tier 1 / Tier 2 paper-level
rates are then re-derived from the same logic used in
different_person.py, but only over pairs that survived the version-drift
filter.

Outputs:
  - Console summary of the final rates with 95% Wilson CIs.
"""
from __future__ import annotations
import json, math, sys
from pathlib import Path
from collections import Counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import RESULTS_T1_VERSIONED, SUBCLASSED
from analyze.different_person import is_different_person  # noqa: E402

RES = RESULTS_T1_VERSIONED
SUBCLASS = SUBCLASSED

HARD = {"wrong_name", "count_mismatch", "s2_missing_authors"}
TIER1 = {"family_disagree", "given_substitution"}
TIER2 = TIER1 | {"given_truncated", "given_extended", "given_typo", "family_compound_split"}

def wilson(k: int, n: int, z: float = 1.96):
    if n == 0: return (0.0, 0.0)
    p = k / n; denom = 1 + z*z/n
    centre = (p + z*z/(2*n)) / denom
    half = (z * math.sqrt(p*(1-p)/n + z*z/(4*n*n))) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))

def main():
    sub_idx = {}
    with SUBCLASS.open() as f:
        for ln in f:
            r = json.loads(ln)
            sub_idx[(r["arxiv_id"], r["arxiv_name"], r["s2_name"])] = r["subclass"]

    n_papers = 0
    pair_total_after_drift = 0
    drift_pairs = 0
    hard_after = 0
    tier1_pairs = 0; tier2_pairs = 0
    tier1_papers = 0; tier2_papers = 0
    pair_subclass_after = Counter()
    drift_by_subclass = Counter()

    # Re-run the classification ourselves so we can pick which subclass set
    # each pair contributes to, after dropping version_drift pairs.
    import importlib
    df_mod = importlib.import_module("analyze.different_person")

    for tier_label, tier_set in [("tier1", TIER1), ("tier2", TIER2)]:
        df_mod.INCLUDED = tier_set
        df_mod.TIER = 1 if tier_label == "tier1" else 2
        n_papers_local = 0
        n_papers_diff = 0
        n_pairs_diff = 0
        with RES.open() as f:
            for ln in f:
                r = json.loads(ln)
                n_papers_local += 1
                paper_has_diff = False
                for p in r.get("pairs", []):
                    if p.get("label") != "wrong_name": continue
                    if p.get("version_drift"): continue
                    sc = sub_idx.get((r["arxiv_id"], p["arxiv"], p["s2"]), "?")
                    if df_mod.is_different_person(p["arxiv"], p["s2"], sc):
                        n_pairs_diff += 1
                        paper_has_diff = True
                if paper_has_diff:
                    n_papers_diff += 1
        if tier_label == "tier1":
            tier1_pairs, tier1_papers = n_pairs_diff, n_papers_diff
        else:
            tier2_pairs, tier2_papers = n_pairs_diff, n_papers_diff
        n_papers = n_papers_local

    # Hard-error rate from the versioned flags
    with RES.open() as f:
        for ln in f:
            r = json.loads(ln)
            for p in r.get("pairs", []):
                if p.get("label") != "wrong_name": continue
                if p.get("version_drift"):
                    drift_pairs += 1
                    sc = sub_idx.get((r["arxiv_id"], p["arxiv"], p["s2"]), "?")
                    drift_by_subclass[sc] += 1
                else:
                    pair_total_after_drift += 1
                    sc = sub_idx.get((r["arxiv_id"], p["arxiv"], p["s2"]), "?")
                    pair_subclass_after[sc] += 1
            flags = set(r.get("flags_after_versions", r.get("flags", [])))
            if flags & HARD:
                hard_after += 1

    pair_total_orig = pair_total_after_drift + drift_pairs

    print("=" * 60)
    print(f"FINAL AUDIT (after version-aware reconciliation)")
    print("=" * 60)
    print(f"Total papers:                 {n_papers}")
    print(f"Wrong-name pairs (original):  {pair_total_orig}")
    print(f"Wrong-name pairs (drift):     {drift_pairs}  ({drift_pairs/pair_total_orig:.2%})")
    print(f"Wrong-name pairs (kept):      {pair_total_after_drift}")

    print(f"\n-- Drift breakdown by subclass --")
    for sc, k in drift_by_subclass.most_common():
        print(f"  {sc:24s} {k:>5d}")

    print(f"\n-- Surviving pair subclass distribution --")
    for sc, k in pair_subclass_after.most_common():
        print(f"  {sc:24s} {k:>6d}  ({k/pair_total_after_drift:.2%})")

    lo, hi = wilson(hard_after, n_papers)
    print(f"\n-- Hard-error rate (after) --")
    print(f"  {hard_after}/{n_papers} = {hard_after/n_papers:.4%}  95% CI [{lo:.4%}, {hi:.4%}]")

    lo, hi = wilson(tier1_papers, n_papers)
    print(f"\n-- Tier 1 different-person (after) --")
    print(f"  {tier1_papers}/{n_papers} = {tier1_papers/n_papers:.4%}  95% CI [{lo:.4%}, {hi:.4%}]")
    print(f"  pairs kept: {tier1_pairs}")

    lo, hi = wilson(tier2_papers, n_papers)
    print(f"\n-- Tier 2 non-abbreviation disagreement (after) --")
    print(f"  {tier2_papers}/{n_papers} = {tier2_papers/n_papers:.4%}  95% CI [{lo:.4%}, {hi:.4%}]")
    print(f"  pairs kept: {tier2_pairs}")

    # Compare to pre-reconciliation
    print(f"\n-- BEFORE vs AFTER --")
    print(f"  hard-error rate:       19.02%  ->  {hard_after/n_papers:.2%}")
    print(f"  Tier 1 different:      1.88%   ->  {tier1_papers/n_papers:.2%}")
    print(f"  Tier 2 disagreement:   14.46%  ->  {tier2_papers/n_papers:.2%}")

if __name__ == "__main__":
    main()
