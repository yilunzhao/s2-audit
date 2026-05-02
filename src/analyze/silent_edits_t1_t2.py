"""
Diff S2 metadata between T1 and T2 to quantify silent edits.

Inputs:  data/raw/s2_T1.jsonl, data/raw/s2_T2.jsonl
Output:  data/intermediate/silent_edits_T1_T2.jsonl + console summary
"""
from __future__ import annotations
import json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import S2_T1, S2_T2, DATA_INTER

T1 = S2_T1
T2 = S2_T2
OUT = DATA_INTER / "silent_edits_T1_T2.jsonl"

def load(p: Path) -> dict[str, dict]:
    out = {}
    with p.open() as f:
        for ln in f:
            try: r = json.loads(ln)
            except json.JSONDecodeError: continue
            out[r["arxiv_id"]] = r
    return out

def author_names(rec: dict) -> list[str]:
    if not rec or not rec.get("found"): return []
    return [(a.get("name") or "") for a in (rec.get("authors") or [])]

def main():
    if not T1.exists() or not T2.exists():
        print(f"need both {T1} and {T2}", file=sys.stderr); sys.exit(1)
    a, b = load(T1), load(T2)
    common = sorted(set(a) & set(b))
    n = len(common)
    n_changed = 0
    n_authors_changed = 0
    n_count_changed = 0
    n_appeared = n_disappeared = 0
    with OUT.open("w") as out:
        for aid in common:
            ra, rb = a[aid], b[aid]
            if ra.get("found") != rb.get("found"):
                if rb.get("found"): n_appeared += 1
                else: n_disappeared += 1
                n_changed += 1
                out.write(json.dumps({"arxiv_id": aid, "kind": "found_changed",
                                       "T1_found": ra.get("found"), "T2_found": rb.get("found"),
                                       "T1": author_names(ra), "T2": author_names(rb)}) + "\n")
                continue
            an, bn = author_names(ra), author_names(rb)
            if an == bn:
                continue
            n_changed += 1
            if len(an) != len(bn): n_count_changed += 1
            else: n_authors_changed += 1
            out.write(json.dumps({"arxiv_id": aid, "kind": "authors_changed",
                                   "T1": an, "T2": bn,
                                   "T1_at": ra.get("fetched_at"),
                                   "T2_at": rb.get("fetched_at")}) + "\n")
    print(f"common papers in T1∩T2: {n}")
    print(f"records with any change: {n_changed} ({n_changed/n:.2%})")
    print(f"  - author count changed:   {n_count_changed}")
    print(f"  - author name(s) changed: {n_authors_changed}")
    print(f"  - found→missing:          {n_disappeared}")
    print(f"  - missing→found:          {n_appeared}")
    print(f"wrote diff lines to {OUT}")

if __name__ == "__main__":
    main()
