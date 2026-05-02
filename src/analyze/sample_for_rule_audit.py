"""
Generate two stratified samples for subagent audit of the rule-based
spurious filter:

  Sample A — rule-flagged-as-SPURIOUS  (FP check)
      150 random pairs that the rule labelled as same-person.
      Goal: confirm the rule did not falsely promote a real error to
      "spurious".

  Sample B — rule-says-REAL              (FN check)
      150 random pairs that survived the rule and remain in desk-reject.
      Goal: confirm the surviving pairs are genuinely desk-reject worthy
      (no missed spurious patterns).

Both samples are stratified by the spurious_label (for A) or by the
subclass (for B) so each pattern is represented.

Outputs:
    examples/rule_audit_FP_sample.csv     (150 rows; reviewer fills "verdict")
    examples/rule_audit_FN_sample.csv     (150 rows)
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

OUT_FP = EXAMPLES / "rule_audit_FP_sample.csv"
OUT_FN = EXAMPLES / "rule_audit_FN_sample.csv"

SAMPLE_SIZE = 150
MIN_PER_BUCKET = 8
SEED = 7

def main():
    random.seed(SEED)

    # arxiv / S2 full author lists for context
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

    sub = {}
    with SUBCLASSED.open() as f:
        for ln in f:
            r = json.loads(ln)
            sub[(r["arxiv_id"], r["arxiv_name"], r["s2_name"])] = r["subclass"]

    flagged_spurious_by_label: dict[str, list[dict]] = defaultdict(list)
    survived_by_subclass: dict[str, list[dict]] = defaultdict(list)

    with RESULTS_T1_VERSIONED.open() as f:
        for ln in f:
            r = json.loads(ln)
            for p in r.get("pairs", []):
                if p.get("label") != "wrong_name": continue
                if p.get("version_drift"): continue
                sc = sub.get((r["arxiv_id"], p["arxiv"], p["s2"]))
                if sc not in DESK_REJECT_SUBCLASSES: continue
                if not dp.is_different_person(p["arxiv"], p["s2"], sc): continue
                spur_label = is_spurious(p["arxiv"], p["s2"])
                row = {
                    "arxiv_id": r["arxiv_id"],
                    "subclass": sc,
                    "rule_label": spur_label or "",
                    "arxiv_position": p.get("i"),
                    "s2_position": p.get("j"),
                    "arxiv_name": p["arxiv"],
                    "s2_name": p["s2"],
                    "title": (r.get("title_arxiv") or "")[:160],
                }
                if spur_label:
                    # bucket by the *rule family*, not the per-token label, so
                    # nicknames like "tom<->thomas" share a stratum
                    family = spur_label.split("(")[0]
                    flagged_spurious_by_label[family].append(row)
                else:
                    survived_by_subclass[sc].append(row)

    def alloc(buckets, target, min_each):
        total = sum(len(v) for v in buckets.values())
        raw = {k: max(min_each, int(round(target * len(v) / total))) for k, v in buckets.items()}
        # trim/pad to target
        while sum(raw.values()) > target:
            biggest = max(raw, key=lambda k: raw[k])
            if raw[biggest] > min_each:
                raw[biggest] -= 1
            else:
                break
        while sum(raw.values()) < target:
            biggest = max(raw, key=lambda k: raw[k])
            raw[biggest] += 1
        return raw

    fp_alloc = alloc(flagged_spurious_by_label, SAMPLE_SIZE, MIN_PER_BUCKET)
    fn_alloc = alloc(survived_by_subclass, SAMPLE_SIZE, MIN_PER_BUCKET)

    print("FP sample allocation (rule_label -> n):")
    for k, n in fp_alloc.items():
        print(f"  {k:32s} {n:>4d}  (pool size {len(flagged_spurious_by_label[k])})")
    print("\nFN sample allocation (subclass -> n):")
    for k, n in fn_alloc.items():
        print(f"  {k:24s} {n:>4d}  (pool size {len(survived_by_subclass[k])})")

    fp_rows = []
    for k, n in fp_alloc.items():
        pool = flagged_spurious_by_label[k]
        fp_rows.extend(random.sample(pool, min(n, len(pool))))
    fn_rows = []
    for k, n in fn_alloc.items():
        pool = survived_by_subclass[k]
        fn_rows.extend(random.sample(pool, min(n, len(pool))))
    random.shuffle(fp_rows); random.shuffle(fn_rows)

    fields = ["row","arxiv_id","subclass","rule_label","arxiv_position",
              "arxiv_name","s2_position","s2_name",
              "arxiv_url","s2_url","arxiv_full_authors","s2_full_authors",
              "title","verdict","reviewer_note"]
    def write(path, rows, label):
        with path.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            for i, r in enumerate(rows, 1):
                aid = r["arxiv_id"]
                w.writerow({
                    "row": i,
                    "arxiv_id": aid,
                    "subclass": r["subclass"],
                    "rule_label": r["rule_label"],
                    "arxiv_position": r["arxiv_position"],
                    "arxiv_name": r["arxiv_name"],
                    "s2_position": r["s2_position"],
                    "s2_name": r["s2_name"],
                    "arxiv_url": f"https://arxiv.org/abs/{aid}",
                    "s2_url": f"https://www.semanticscholar.org/paper/arXiv:{aid}",
                    "arxiv_full_authors": " | ".join(arxiv_authors.get(aid, [])),
                    "s2_full_authors": " | ".join(s2_authors.get(aid, [])),
                    "title": r["title"],
                    "verdict": "",
                    "reviewer_note": "",
                })
        print(f"wrote {path}  ({len(rows)} rows, {label})")

    write(OUT_FP, fp_rows, "FP audit (rule says spurious)")
    write(OUT_FN, fn_rows, "FN audit (rule says real)")

if __name__ == "__main__":
    main()
