"""
Generate a 1000-row stratified random sample of pairs that the rule-based
spurious filter currently labels as REAL (i.e., they survive to be
counted in the desk-reject rate). The purpose is to measure the rule's
FN rate (how many "real" calls the rule got wrong, missing a same-person
pattern) so we can publish a conservative LOWER BOUND on the
desk-reject rate.

Stratified by subclass, with a floor of 50 per subclass so smaller
buckets are still inspectable.

Output: examples/rule_lb_validation.csv  (1000 rows)
"""
from __future__ import annotations
import csv, json, random, sys
from pathlib import Path
from collections import defaultdict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import (RESULTS_T1_VERSIONED, SUBCLASSED, ARXIV, S2_T1, EXAMPLES)
from analyze import different_person as dp
from classify.spurious_rules import is_spurious

DESK_REJECT_SUBCLASSES = {
    "family_disagree", "given_substitution",
    "given_truncated", "given_extended", "given_typo",
    "family_compound_split",
}
dp.INCLUDED = DESK_REJECT_SUBCLASSES; dp.TIER = 2

OUT = EXAMPLES / "rule_lb_validation.csv"
TARGET = 1000
MIN_PER = 50
SEED = 9001

def main():
    random.seed(SEED)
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
    sub = {}
    with SUBCLASSED.open() as f:
        for ln in f:
            r = json.loads(ln)
            sub[(r["arxiv_id"], r["arxiv_name"], r["s2_name"])] = r["subclass"]

    survivors: dict[str, list[dict]] = defaultdict(list)
    with RESULTS_T1_VERSIONED.open() as f:
        for ln in f:
            r = json.loads(ln)
            for p in r.get("pairs", []):
                if p.get("label") != "wrong_name": continue
                if p.get("version_drift"): continue
                sc = sub.get((r["arxiv_id"], p["arxiv"], p["s2"]))
                if sc not in DESK_REJECT_SUBCLASSES: continue
                if not dp.is_different_person(p["arxiv"], p["s2"], sc): continue
                if is_spurious(p["arxiv"], p["s2"],
                               arxiv_full=arxiv_authors.get(r["arxiv_id"]),
                               s2_full=s2_authors.get(r["arxiv_id"])):
                    continue  # skip spurious-by-rule
                survivors[sc].append({
                    "arxiv_id": r["arxiv_id"],
                    "subclass": sc,
                    "arxiv_position": p.get("i"),
                    "s2_position": p.get("j"),
                    "arxiv_name": p["arxiv"],
                    "s2_name": p["s2"],
                    "title": (r.get("title_arxiv") or "")[:160],
                })

    total = sum(len(v) for v in survivors.values())
    print(f"total surviving real pairs: {total}")
    for sc, v in survivors.items():
        print(f"  {sc:24s} {len(v):>5d}")

    raw = {sc: max(MIN_PER, int(round(TARGET * len(v) / total))) for sc, v in survivors.items()}
    while sum(raw.values()) > TARGET:
        biggest = max(raw, key=lambda k: raw[k])
        if raw[biggest] > MIN_PER: raw[biggest] -= 1
        else: break
    while sum(raw.values()) < TARGET:
        biggest = max(raw, key=lambda k: raw[k])
        raw[biggest] += 1
    print("\nallocation:")
    for sc, n in raw.items():
        print(f"  {sc:24s} {n:>4d}")

    sampled = []
    for sc, n in raw.items():
        pool = survivors[sc]
        sampled.extend(random.sample(pool, min(n, len(pool))))
    random.shuffle(sampled)

    fields = ["row","arxiv_id","subclass","arxiv_position","arxiv_name",
              "s2_position","s2_name","arxiv_url","s2_url",
              "arxiv_full_authors","s2_full_authors","title",
              "verdict","reviewer_note"]
    with OUT.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for i, r in enumerate(sampled, 1):
            aid = r["arxiv_id"]
            w.writerow({
                "row": i, "arxiv_id": aid, "subclass": r["subclass"],
                "arxiv_position": r["arxiv_position"], "arxiv_name": r["arxiv_name"],
                "s2_position": r["s2_position"], "s2_name": r["s2_name"],
                "arxiv_url": f"https://arxiv.org/abs/{aid}",
                "s2_url": f"https://www.semanticscholar.org/paper/arXiv:{aid}",
                "arxiv_full_authors": " | ".join(arxiv_authors.get(aid, [])),
                "s2_full_authors": " | ".join(s2_authors.get(aid, [])),
                "title": r["title"], "verdict": "", "reviewer_note": "",
            })
    print(f"\nwrote {OUT} with {len(sampled)} rows")

if __name__ == "__main__":
    main()
