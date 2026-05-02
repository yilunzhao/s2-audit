"""
Compare the W0 reference snapshot (S2 state on some early-2026 release date)
against T1 (current S2 state, fetched today) for the same set of arXiv papers.

Any author-list disagreement here is, by definition, a SILENT metadata edit
that S2 made between W0 and T1 — i.e. line (b) of the audit.

Inputs:  data/raw/s2_W0.jsonl, data/raw/s2_T1.jsonl
Output:  data/intermediate/silent_edits_W0_T1.jsonl + console summary
"""
from __future__ import annotations
import json, sys
from pathlib import Path
from collections import Counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import S2_W0, S2_T1, SILENT_EDITS_W0_T1

W0 = S2_W0
T1 = S2_T1
OUT = SILENT_EDITS_W0_T1

def names(rec) -> list[str]:
    if rec is None or not rec.get("authors"): return []
    return [(a.get("name") or "") for a in rec["authors"]]

def author_ids(rec) -> list[str]:
    if rec is None or not rec.get("authors"): return []
    return [(a.get("authorId") or "") for a in rec["authors"]]

def load(p: Path) -> dict[str, dict]:
    out = {}
    if not p.exists(): return out
    with p.open() as f:
        for ln in f:
            try: r = json.loads(ln)
            except json.JSONDecodeError: continue
            if r.get("arxiv_id"):
                # Keep latest if dup
                out[r["arxiv_id"]] = r
    return out

def main():
    w0 = load(W0); t1 = load(T1)
    common = sorted(set(w0) & set(t1))
    print(f"W0 papers: {len(w0)}   T1 papers: {len(t1)}   common: {len(common)}")
    n_changed = 0
    n_count_diff = 0
    n_name_only = 0
    n_id_only = 0
    n_both = 0
    samples = []
    with OUT.open("w") as out:
        for aid in common:
            w = w0[aid]; t = t1[aid]
            wn, tn = names(w), names(t)
            wi, ti = author_ids(w), author_ids(t)
            name_diff = wn != tn
            id_diff = wi != ti
            if not name_diff and not id_diff: continue
            n_changed += 1
            if len(wn) != len(tn): n_count_diff += 1
            if name_diff and id_diff: n_both += 1
            elif name_diff: n_name_only += 1
            elif id_diff: n_id_only += 1
            row = {
                "arxiv_id": aid,
                "release_W0": w.get("release"),
                "fetched_T1_at": t.get("fetched_at"),
                "W0_names": wn, "T1_names": tn,
                "W0_ids": wi,   "T1_ids": ti,
                "title": w.get("title") or t.get("title"),
            }
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            if len(samples) < 30 and name_diff:
                samples.append(row)

    print(f"\nSilent edits between W0 and T1:")
    print(f"  any author-list change: {n_changed}/{len(common)} = {n_changed/max(1,len(common)):.2%}")
    print(f"    - author count diff: {n_count_diff}")
    print(f"    - name string diff only: {n_name_only}")
    print(f"    - authorId diff only:    {n_id_only}")
    print(f"    - both name & id diff:   {n_both}")
    print(f"\nFirst 10 name-changed examples:")
    for s in samples[:10]:
        print(f"  arXiv:{s['arxiv_id']}  W0={s['release_W0']}")
        for w, t in zip(s["W0_names"], s["T1_names"]):
            if w != t:
                print(f"      W0: {w!r:40s}  ->  T1: {t!r}")
    print(f"\nFull diff written to {OUT}")

if __name__ == "__main__":
    main()
