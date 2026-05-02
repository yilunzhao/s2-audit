"""
Generate a stratified-random sample of 1000 desk-reject-worthy pairs for
manual human review. Each row carries everything the reviewer needs to
verify in seconds: full author lists from both sides, arXiv abs URL, and
the S2 lookup URL. A blank `verdict` column is left for the reviewer to
mark each pair as 'real' / 'spurious' / 'unsure'. Once filled in, run
src.analyze.review_summary to compute per-subclass precision.

Sampling strategy: proportional to each subclass's pair count, with a
floor of 50 per subclass so the smaller buckets are still inspectable.

Output:
    examples/desk_reject_sample.csv
"""
from __future__ import annotations
import csv, json, random, sys
from pathlib import Path
from collections import defaultdict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import (RESULTS_T1_VERSIONED, SUBCLASSED, ARXIV, S2_T1, EXAMPLES,
                   DESK_REJECT_PAIRS)
from analyze import different_person as dp

DESK_REJECT_SUBCLASSES = {
    "family_disagree",
    "given_substitution",
    "given_truncated",
    "given_extended",
    "given_typo",
    "family_compound_split",
}
dp.INCLUDED = DESK_REJECT_SUBCLASSES
dp.TIER = 2

TARGET_TOTAL = 1000
MIN_PER_SUBCLASS = 50
SEED = 42

OUT_CSV = EXAMPLES / "desk_reject_sample.csv"

def main():
    random.seed(SEED)

    # Index per-paper full arXiv + S2 author lists
    arxiv_authors: dict[str, list[str]] = {}
    arxiv_titles: dict[str, str] = {}
    with ARXIV.open() as f:
        for ln in f:
            r = json.loads(ln)
            arxiv_authors[r["arxiv_id"]] = [a.get("full") or "" for a in r.get("authors", [])]
            arxiv_titles[r["arxiv_id"]] = r.get("title", "")
    s2_authors: dict[str, list[str]] = {}
    with S2_T1.open() as f:
        for ln in f:
            r = json.loads(ln)
            if r.get("found"):
                s2_authors[r["arxiv_id"]] = [a.get("name") or "" for a in (r.get("authors") or [])]

    # Index subclass per pair
    sub = {}
    with SUBCLASSED.open() as f:
        for ln in f:
            r = json.loads(ln)
            sub[(r["arxiv_id"], r["arxiv_name"], r["s2_name"])] = r["subclass"]

    # Collect desk-reject pairs by subclass
    by_sc: dict[str, list[dict]] = defaultdict(list)
    with RESULTS_T1_VERSIONED.open() as f:
        for ln in f:
            r = json.loads(ln)
            for p in r.get("pairs", []):
                if p.get("label") != "wrong_name": continue
                if p.get("version_drift"): continue
                sc = sub.get((r["arxiv_id"], p["arxiv"], p["s2"]))
                if sc not in DESK_REJECT_SUBCLASSES: continue
                if not dp.is_different_person(p["arxiv"], p["s2"], sc): continue
                by_sc[sc].append({
                    "arxiv_id": r["arxiv_id"],
                    "subclass": sc,
                    "arxiv_position": p.get("i"),
                    "s2_position": p.get("j"),
                    "arxiv_name": p["arxiv"],
                    "s2_name": p["s2"],
                    "title": r.get("title_arxiv") or "",
                })

    total_pairs = sum(len(v) for v in by_sc.values())
    print(f"total desk-reject pairs available: {total_pairs}")
    for sc, lst in by_sc.items():
        print(f"  {sc:24s} {len(lst):>6d}")

    # Allocate sample sizes proportionally with floor MIN_PER_SUBCLASS
    raw_props = {sc: len(lst) / total_pairs for sc, lst in by_sc.items()}
    alloc = {sc: max(MIN_PER_SUBCLASS, int(round(TARGET_TOTAL * p))) for sc, p in raw_props.items()}
    # Trim to TARGET_TOTAL by reducing the largest buckets first
    while sum(alloc.values()) > TARGET_TOTAL:
        biggest = max(alloc, key=lambda k: alloc[k])
        alloc[biggest] -= 1
    while sum(alloc.values()) < TARGET_TOTAL:
        biggest = max(alloc, key=lambda k: alloc[k])
        alloc[biggest] += 1
    print(f"\nallocation:")
    for sc, n in alloc.items():
        print(f"  {sc:24s} {n:>4d}")

    sampled = []
    for sc, n in alloc.items():
        pool = by_sc[sc]
        n_eff = min(n, len(pool))
        sampled.extend(random.sample(pool, n_eff))

    random.shuffle(sampled)
    print(f"\nsampled {len(sampled)} rows")

    fields = [
        "row", "arxiv_id", "subclass",
        "arxiv_position", "arxiv_name",
        "s2_position", "s2_name",
        "arxiv_url", "s2_url", "s2_api_url",
        "arxiv_full_authors", "s2_full_authors",
        "title",
        "verdict",        # reviewer fills: real | spurious | unsure
        "reviewer_note",  # free text
    ]
    with OUT_CSV.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for i, r in enumerate(sampled, 1):
            aid = r["arxiv_id"]
            arxiv_full = arxiv_authors.get(aid, [])
            s2_full = s2_authors.get(aid, [])
            w.writerow({
                "row": i,
                "arxiv_id": aid,
                "subclass": r["subclass"],
                "arxiv_position": r["arxiv_position"],
                "arxiv_name": r["arxiv_name"],
                "s2_position": r["s2_position"],
                "s2_name": r["s2_name"],
                "arxiv_url": f"https://arxiv.org/abs/{aid}",
                "s2_url": f"https://www.semanticscholar.org/paper/arXiv:{aid}",
                "s2_api_url": f"https://api.semanticscholar.org/graph/v1/paper/ARXIV:{aid}?fields=authors",
                "arxiv_full_authors": " | ".join(arxiv_full),
                "s2_full_authors": " | ".join(s2_full),
                "title": r["title"][:160],
                "verdict": "",
                "reviewer_note": "",
            })

    print(f"\nwrote {OUT_CSV}")
    print(f"\nFor each row, the reviewer compares arXiv vs S2 and fills `verdict`:")
    print(f"  real      — the S2 name is genuinely wrong; would be a desk-reject risk")
    print(f"  spurious  — same person; classifier mistake (do not count)")
    print(f"  unsure    — cannot tell from the available data")
    print(f"After review, run src.analyze.review_summary for per-subclass precision.")

if __name__ == "__main__":
    main()
