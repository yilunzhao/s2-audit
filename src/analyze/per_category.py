"""
Aggregate stats from data/intermediate/results_<TAG>.jsonl.

- Overall flag rates with 95% Wilson CIs.
- "Hard error" rate = papers with any of {wrong_name, count_mismatch, s2_missing_authors}.
- Per primary-category breakdown (distinct-paper counts, not flag-sum).
- Top-N egregious wrong_name examples written to examples/.
"""
from __future__ import annotations
import json, math, sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import DATA_INTER, EXAMPLES, FIGS

TAG = sys.argv[1] if len(sys.argv) > 1 else "T1"
RES = DATA_INTER / f"results_{TAG}.jsonl"
OUT_DIR = FIGS

HARD = {"wrong_name", "count_mismatch", "s2_missing_authors"}

def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0: return (0.0, 0.0)
    p = k / n
    denom = 1 + z*z/n
    centre = (p + z*z/(2*n)) / denom
    half = (z * math.sqrt(p*(1-p)/n + z*z/(4*n*n))) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))

def main():
    if not RES.exists():
        print(f"missing {RES}", file=sys.stderr); sys.exit(1)
    flag_counts = Counter()
    by_cat = defaultdict(lambda: Counter())
    by_cat_total = Counter()
    by_cat_hard = Counter()  # distinct papers per category with >=1 HARD flag
    total = 0
    hard_total = 0
    egregious = []  # for tweet
    not_found_count = 0
    with RES.open() as f:
        for ln in f:
            try: r = json.loads(ln)
            except json.JSONDecodeError: continue
            total += 1
            cat = r["categories"][0] if r["categories"] else "unknown"
            primary = cat.split(".")[0] if "." in cat else cat
            by_cat_total[primary] += 1
            paper_is_hard = any(fl in HARD for fl in r["flags"])
            for fl in r["flags"]:
                flag_counts[fl] += 1
                by_cat[primary][fl] += 1
            if paper_is_hard:
                hard_total += 1
                by_cat_hard[primary] += 1
            if "not_found" in r["flags"]:
                not_found_count += 1
            if "wrong_name" in r["flags"]:
                wrong_pairs = [p for p in r.get("pairs", []) if p["label"] == "wrong_name"]
                if wrong_pairs:
                    egregious.append((r["arxiv_id"], r["title_arxiv"], wrong_pairs))

    print(f"\n=== Audit summary (TAG={TAG}) ===")
    print(f"Total papers compared: {total}")
    print(f"Not found on S2: {not_found_count} ({not_found_count/total:.1%})")
    print(f"\n-- Flag rates (over total {total}) --")
    rows = sorted(flag_counts.items(), key=lambda kv: -kv[1])
    for fl, k in rows:
        lo, hi = wilson(k, total)
        print(f"  {fl:22s} {k:>7d}  {k/total:6.2%}  [{lo:.2%}, {hi:.2%}]")
    lo, hi = wilson(hard_total, total)
    print(f"\nHard-error rate (wrong_name | count_mismatch | s2_missing_authors):")
    print(f"  {hard_total}/{total} = {hard_total/total:.2%}  [{lo:.2%}, {hi:.2%}]")

    print("\n-- By primary arXiv category (>=200 papers) --")
    for cat, n in sorted(by_cat_total.items(), key=lambda kv: -kv[1]):
        if n < 200: continue
        c = by_cat[cat]
        hard_c = by_cat_hard[cat]  # distinct papers with >=1 HARD flag
        lo, hi = wilson(hard_c, n)
        print(f"  {cat:6s} n={n:>6d}  hard={hard_c/n:6.2%}  [{lo:.2%},{hi:.2%}]   "
              f"wrong_name={c['wrong_name']/n:5.2%} count_mm={c['count_mismatch']/n:5.2%} "
              f"init={c['initialized']/n:5.2%}")

    # Top egregious cases
    out_egr = EXAMPLES / f"raw_wrong_name_dump_{TAG}.md"
    with out_egr.open("w") as f:
        f.write(f"# Top wrong_name examples ({TAG})\n\n")
        for aid, title, pairs in egregious[:50]:
            f.write(f"- **{aid}** — {title}\n")
            for p in pairs:
                f.write(f"    - arXiv: `{p['arxiv']}` → S2: `{p['s2']}`\n")
            f.write(f"  - https://arxiv.org/abs/{aid}\n")
            f.write(f"  - https://api.semanticscholar.org/graph/v1/paper/ARXIV:{aid}?fields=authors\n\n")
    print(f"\n[wrote] {out_egr}  ({len(egregious)} wrong_name cases total)")

    # Try to plot if matplotlib available
    try:
        import matplotlib.pyplot as plt
        labels = [k for k,_ in rows]
        vals = [flag_counts[k]/total for k in labels]
        plt.figure(figsize=(8,4))
        plt.barh(labels, vals)
        plt.gca().invert_yaxis()
        plt.xlabel("Share of papers")
        plt.title(f"S2 author-metadata flag rates ({TAG}, n={total})")
        plt.tight_layout()
        plt.savefig(OUT_DIR / f"flag_rates_{TAG}.png", dpi=150)
        print(f"[wrote] {OUT_DIR / f'flag_rates_{TAG}.png'}")
    except ImportError:
        pass

if __name__ == "__main__":
    main()
