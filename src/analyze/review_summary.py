"""
Read examples/desk_reject_sample.csv after the reviewer has filled in the
`verdict` column for each row (real | spurious | unsure | blank), and:

  - report per-subclass precision: real / (real + spurious),
  - report counts of each verdict per subclass,
  - print a Wilson 95% CI on each subclass precision,
  - apply the empirical precision back to the full audit and print the
    corrected paper-level desk-reject rate, with bootstrap-style upper
    and lower bounds derived from the per-subclass CIs.

Re-run as the reviewer makes progress; partial fills are fine — rows with
empty `verdict` are reported as not-yet-reviewed and excluded from the
precision computation.
"""
from __future__ import annotations
import csv, json, math, sys
from pathlib import Path
from collections import Counter, defaultdict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import EXAMPLES, RESULTS_T1_VERSIONED, SUBCLASSED
from analyze import different_person as dp

DESK_REJECT_SUBCLASSES = {
    "family_disagree", "given_substitution",
    "given_truncated", "given_extended", "given_typo",
    "family_compound_split",
}
dp.INCLUDED = DESK_REJECT_SUBCLASSES
dp.TIER = 2

CSV_IN = EXAMPLES / "desk_reject_sample.csv"

def wilson(k: int, n: int, z: float = 1.96):
    if n == 0: return (0.0, 0.0)
    p = k / n; denom = 1 + z*z/n
    centre = (p + z*z/(2*n)) / denom
    half = (z * math.sqrt(p*(1-p)/n + z*z/(4*n*n))) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))

def main():
    if not CSV_IN.exists():
        print(f"ERROR: {CSV_IN} not found. Run src.analyze.sample_for_review first.", file=sys.stderr)
        sys.exit(1)

    by_sc_total = Counter()
    by_sc_verdict = defaultdict(Counter)
    rows_reviewed = 0
    rows_total = 0
    with CSV_IN.open() as f:
        for row in csv.DictReader(f):
            rows_total += 1
            sc = row["subclass"]
            v = (row.get("verdict") or "").strip().lower()
            by_sc_total[sc] += 1
            if v in {"real", "spurious", "unsure"}:
                rows_reviewed += 1
                by_sc_verdict[sc][v] += 1

    print(f"reviewed {rows_reviewed}/{rows_total} rows\n")

    print(f"{'subclass':24s}  {'real':>5s} {'spuri':>5s} {'unsur':>5s} {'blank':>5s}  "
          f"{'precision':>9s}  {'95% CI'}")
    sc_precision = {}
    for sc in sorted(by_sc_total, key=lambda k: -by_sc_total[k]):
        cs = by_sc_verdict[sc]
        real = cs["real"]; spur = cs["spurious"]; unsure = cs["unsure"]
        blank = by_sc_total[sc] - real - spur - unsure
        denom = real + spur
        prec = real / denom if denom else float("nan")
        if denom:
            lo, hi = wilson(real, denom)
            sc_precision[sc] = (real, denom, prec, lo, hi)
            ci_str = f"[{lo:.3f}, {hi:.3f}]"
        else:
            sc_precision[sc] = (0, 0, float("nan"), 0, 1)
            ci_str = "(no reviewed yet)"
        print(f"  {sc:22s}  {real:>5d} {spur:>5d} {unsure:>5d} {blank:>5d}  "
              f"{prec*100 if denom else 0:>8.2f}%  {ci_str}")

    if rows_reviewed == 0:
        print("\nno rows reviewed yet; fill in the `verdict` column and re-run.")
        return

    # Apply empirical precision per subclass back to the full audit.
    sub = {}
    with SUBCLASSED.open() as f:
        for ln in f:
            r = json.loads(ln)
            sub[(r["arxiv_id"], r["arxiv_name"], r["s2_name"])] = r["subclass"]

    n_papers = 0
    n_dr_papers_uncorrected = 0
    paper_subclass_pairs: dict[str, Counter] = defaultdict(Counter)
    with RESULTS_T1_VERSIONED.open() as f:
        for ln in f:
            r = json.loads(ln); n_papers += 1
            paper_has = False
            for p in r.get("pairs", []):
                if p.get("label") != "wrong_name": continue
                if p.get("version_drift"): continue
                sc = sub.get((r["arxiv_id"], p["arxiv"], p["s2"]))
                if sc not in DESK_REJECT_SUBCLASSES: continue
                if not dp.is_different_person(p["arxiv"], p["s2"], sc): continue
                paper_subclass_pairs[r["arxiv_id"]][sc] += 1
                paper_has = True
            if paper_has: n_dr_papers_uncorrected += 1

    raw_rate = n_dr_papers_uncorrected / n_papers
    print(f"\nUNCORRECTED desk-reject rate: {n_dr_papers_uncorrected}/{n_papers} = {raw_rate:.4%}")

    # Per-paper "is at least one pair real" probability under independence
    # within paper, using empirical per-subclass precisions.
    point = lo_total = hi_total = 0
    for aid, sc_counts in paper_subclass_pairs.items():
        # P(this paper still has >=1 real pair) under per-pair Bernoulli with p=precision
        def pp(use):  # use(sc) -> precision value
            prob_no_real = 1.0
            for sc, k in sc_counts.items():
                if sc in sc_precision:
                    _, denom, prec, lo, hi = sc_precision[sc]
                    if denom == 0: continue
                    p_use = use(sc, prec, lo, hi)
                    prob_no_real *= (1 - p_use) ** k
            return 1 - prob_no_real
        point += pp(lambda sc, prec, lo, hi: prec)
        lo_total += pp(lambda sc, prec, lo, hi: lo)
        hi_total += pp(lambda sc, prec, lo, hi: hi)

    print(f"\nCORRECTED desk-reject rate (apply per-subclass precision):")
    print(f"  point estimate: {point/n_papers:.4%}")
    print(f"  conservative (lower-bound CI): {lo_total/n_papers:.4%}")
    print(f"  optimistic    (upper-bound CI): {hi_total/n_papers:.4%}")

if __name__ == "__main__":
    main()
