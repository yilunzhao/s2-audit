"""
Re-evaluate every flagged author pair against ALL historical versions of
the arXiv paper, not just the latest one. Any S2 author name that matches
ANY version of the same paper is downgraded from "error" to
"version_drift" (S2 captured a valid earlier version that arXiv has since
revised).

Inputs:
  data/results_T1.jsonl                  current S2 vs latest-arXiv classification
  data/wrong_name_subclass.jsonl         per-pair subclass labels
  data/arxiv_version_counts.jsonl        max_version per flagged paper
  data/arxiv_per_version_authors.jsonl   author list per (arxiv_id, version)
  data/s2_T1.jsonl                       live S2 author lists

Decision rule per flagged pair (paper P, position i, S2 name S):
  Look at every version v in {1..max_version(P)} that we have authors for.
  If ANY version has an author at position i whose loose-norm matches S's
  loose-norm, OR S's name appears anywhere in version v's author list
  under loose-norm comparison, mark the pair as version_drift.

Position-based matching is the primary test (the per-pair flag is anchored
to the same position as the S2 list), but we also check whole-list
membership for robustness against position shifts caused by added/removed
co-authors between versions.

Outputs:
  data/version_drift_pairs.jsonl         pairs reclassified as drift
  data/results_T1_versioned.jsonl        copy of results_T1 with two new
                                         per-paper fields:
                                           pairs[i].version_drift: bool
                                           flags_after_versions: revised
                                                set of paper-level flags

Console summary: how many pairs were reclassified, broken down by
original subclass; new Tier 1, Tier 2, hard-error rates.
"""
from __future__ import annotations
import json, math, sys, re, unicodedata
from pathlib import Path
from collections import Counter, defaultdict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import (RESULTS_T1, SUBCLASSED, ARXIV_VERSION_COUNTS,
                   ARXIV_PER_VERSION_AUTHORS, S2_T1, VERSION_DRIFT,
                   RESULTS_T1_VERSIONED)

RESULTS = RESULTS_T1
SUBCLASS = SUBCLASSED
VC = ARXIV_VERSION_COUNTS
PV = ARXIV_PER_VERSION_AUTHORS
S2 = S2_T1

OUT_DRIFT = VERSION_DRIFT
OUT_RES = RESULTS_T1_VERSIONED

HARD = {"wrong_name", "count_mismatch", "s2_missing_authors"}

# ---- name normalization (mirror compare.py) ----
def nfc(s: str) -> str: return unicodedata.normalize("NFC", s or "")
def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s or "")
                   if not unicodedata.combining(c))
_ws = re.compile(r"\s+")
def loose(s: str) -> str:
    s = strip_accents(nfc(s)).lower()
    s = s.replace("-", " ").replace("'", "").replace(".", " ")
    return _ws.sub(" ", s).strip()

def names_match_loose(a: str, b: str) -> bool:
    """Strict version-drift identity check.

    A pair is treated as the same author across versions only when one of
    the following holds:

      (1) Loose-norm equal (NFKD-decomposed accent strip, lowercase,
          hyphens-to-spaces, punctuation removed). Catches diacritic and
          hyphenation edits between versions.

      (2) S2 has compressed the given tokens to single-letter initials
          while the family token still matches (e.g. arXiv "Guobing Gan"
          vs S2 "G. Gan"). Used in EITHER direction.

    We deliberately do NOT accept:
      - "family token equal AND first given token equal" — that admits
        every "Tim X" vs "Timothy J. X" pair and so over-matches whenever
        v_max and v_matched have hyphenation or particle differences.
      - "concatenated given equal" — same problem.

    These looser branches were used in an earlier revision and produced
    ~73% false-positive drift attributions on a manual sample.
    """
    if not a or not b: return False
    la, lb = loose(a), loose(b)
    if la == lb:
        return True
    ta, tb = la.split(), lb.split()
    if not ta or not tb:
        return False
    # initial-form: family must match, given on at least one side is purely
    # initials, initials are a prefix of the other side's full given tokens.
    if ta[-1] != tb[-1]:
        return False
    ga, gb = ta[:-1], tb[:-1]
    if not ga or not gb:
        return False
    def _is_all_initials(toks):
        # token like "g" or "g." after our loose-norm becomes "g"
        return all(len(t) == 1 for t in toks)
    if _is_all_initials(gb):
        ia = [t[0] for t in ga if t]
        ib = list(gb)
        n = min(len(ia), len(ib))
        return n >= 1 and ia[:n] == ib[:n]
    if _is_all_initials(ga):
        ib = [t[0] for t in gb if t]
        ia = list(ga)
        n = min(len(ia), len(ib))
        return n >= 1 and ib[:n] == ia[:n]
    return False

def wilson(k: int, n: int, z: float = 1.96):
    if n == 0: return (0.0, 0.0)
    p = k / n; denom = 1 + z*z/n
    centre = (p + z*z/(2*n)) / denom
    half = (z * math.sqrt(p*(1-p)/n + z*z/(4*n*n))) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))

# ---- load per-version authors ----
def load_per_version() -> dict[str, dict[int, list[str]]]:
    """arxiv_id -> {version: [author names]}"""
    out: dict[str, dict[int, list[str]]] = defaultdict(dict)
    if not PV.exists(): return out
    with PV.open() as f:
        for ln in f:
            r = json.loads(ln)
            if not r.get("found"): continue
            aid = r["arxiv_id"]; v = r["version"]
            out[aid][v] = r["authors"] or []
    return out

# ---- load s2 records (we need authorIds + raw name strings) ----
def load_s2() -> dict[str, list[dict]]:
    out = {}
    with S2.open() as f:
        for ln in f:
            r = json.loads(ln)
            if r.get("found"):
                out[r["arxiv_id"]] = r.get("authors") or []
    return out

# ---- load subclass per pair ----
def load_subclass() -> dict[tuple[str,str,str], str]:
    out = {}
    with SUBCLASS.open() as f:
        for ln in f:
            r = json.loads(ln)
            out[(r["arxiv_id"], r["arxiv_name"], r["s2_name"])] = r["subclass"]
    return out

def main():
    pv = load_per_version()
    s2_by_paper = load_s2()
    sub_idx = load_subclass()
    print(f"papers with per-version data: {len(pv)}")
    print(f"papers with s2 data:          {len(s2_by_paper)}")
    print(f"per-pair subclass labels:     {len(sub_idx)}")

    # Counts
    n_papers = 0
    n_papers_drift_only = 0      # paper had errors, all dissolved by version match
    n_pairs_total_flagged = 0    # original wrong_name pairs across all flagged papers
    n_pairs_drift = 0
    drift_by_subclass = Counter()
    examples = []

    # Recomputed paper-level flags for downstream Tier 1 / Tier 2 stats
    recomputed_flags = {}        # arxiv_id -> set of flags after version reconciliation

    out_drift = OUT_DRIFT.open("w", encoding="utf-8")
    out_res = OUT_RES.open("w", encoding="utf-8")

    with RESULTS.open() as fin:
        for ln in fin:
            r = json.loads(ln)
            n_papers += 1
            aid = r["arxiv_id"]
            versions = pv.get(aid, {})
            # iterate over pairs
            new_pairs = []
            paper_had_wrong_name = "wrong_name" in r["flags"]
            paper_had_count_mm = "count_mismatch" in r["flags"]
            had_any_real_error = False
            wrong_name_remaining = False
            for p in r.get("pairs", []):
                p_new = dict(p)
                p_new["version_drift"] = False
                if p["label"] == "wrong_name":
                    n_pairs_total_flagged += 1
                    s2_name = p["s2"]
                    drift = False
                    drift_match_v = None
                    for v, vauthors in versions.items():
                        # 1) position-aligned check (same index as in S2 list, if available)
                        i = p.get("j", p.get("i"))
                        if i is not None and 0 <= i < len(vauthors):
                            if names_match_loose(vauthors[i], s2_name):
                                drift = True; drift_match_v = v; break
                        # 2) whole-list membership check (handles position shifts)
                        if any(names_match_loose(va, s2_name) for va in vauthors):
                            drift = True; drift_match_v = v; break
                    if drift:
                        n_pairs_drift += 1
                        sc = sub_idx.get((aid, p["arxiv"], p["s2"]), "?")
                        drift_by_subclass[sc] += 1
                        p_new["version_drift"] = True
                        p_new["matched_version"] = drift_match_v
                        out_drift.write(json.dumps({
                            "arxiv_id": aid,
                            "subclass": sc,
                            "arxiv_name_latest": p["arxiv"],
                            "s2_name": s2_name,
                            "matched_version": drift_match_v,
                            "max_version": max(versions) if versions else None,
                        }, ensure_ascii=False) + "\n")
                        if len(examples) < 25:
                            examples.append({
                                "arxiv_id": aid,
                                "subclass": sc,
                                "matched_v": drift_match_v,
                                "max_v": max(versions) if versions else None,
                                "arxiv_latest": p["arxiv"],
                                "s2": s2_name,
                            })
                    else:
                        wrong_name_remaining = True
                        had_any_real_error = True
                new_pairs.append(p_new)

            # Re-evaluate count_mismatch under version awareness
            count_mm_after = paper_had_count_mm
            if paper_had_count_mm and versions:
                s2_authors = s2_by_paper.get(aid, [])
                s2_n = len(s2_authors)
                # If any version had the same n_authors as S2, drop the count_mismatch
                if any(len(va) == s2_n for va in versions.values()):
                    count_mm_after = False
            if count_mm_after:
                had_any_real_error = True

            new_flags = set(r["flags"])
            if "wrong_name" in new_flags and not wrong_name_remaining:
                new_flags.discard("wrong_name")
            if "count_mismatch" in new_flags and not count_mm_after:
                new_flags.discard("count_mismatch")
            # If any pair is still labelled wrong_name, keep flag
            if any(p.get("label")=="wrong_name" and not p.get("version_drift") for p in new_pairs):
                new_flags.add("wrong_name")

            # Re-add exact_match if everything resolved
            if not new_flags & HARD and "exact_match" not in new_flags:
                # Only add if there are no remaining non-exact pairs (other than drift-resolved)
                everything_resolved = all(
                    p.get("label") == "exact" or p.get("version_drift", False)
                    for p in new_pairs
                ) and r.get("n_arxiv", 0) == r.get("n_s2", 0)
                if everything_resolved:
                    new_flags.add("exact_match")

            if (paper_had_wrong_name or paper_had_count_mm) and not had_any_real_error:
                n_papers_drift_only += 1

            r_out = dict(r)
            r_out["pairs"] = new_pairs
            r_out["flags_after_versions"] = sorted(new_flags)
            r_out["max_version"] = max(versions) if versions else (r.get("max_version") or 1)
            recomputed_flags[aid] = new_flags
            out_res.write(json.dumps(r_out, ensure_ascii=False) + "\n")

    out_drift.close(); out_res.close()

    # Summary
    print(f"\n=== Version-aware re-evaluation ===")
    print(f"Total papers in audit:        {n_papers}")
    print(f"Wrong-name pairs originally:  {n_pairs_total_flagged}")
    print(f"Pairs reclassified as drift:  {n_pairs_drift} ({n_pairs_drift/max(1,n_pairs_total_flagged):.2%})")
    print(f"Papers fully cleared by drift:{n_papers_drift_only}")
    print(f"\nDrift breakdown by original subclass:")
    for sc, k in drift_by_subclass.most_common():
        print(f"  {sc:24s} {k:>5d}")

    # Recompute paper-level rates
    n_hard = sum(1 for fl in recomputed_flags.values() if fl & HARD)
    lo, hi = wilson(n_hard, n_papers)
    print(f"\nHard-error rate after version reconciliation:")
    print(f"  {n_hard}/{n_papers} = {n_hard/n_papers:.4%}  95% CI [{lo:.4%}, {hi:.4%}]")

    n_wn = sum(1 for fl in recomputed_flags.values() if "wrong_name" in fl)
    n_cm = sum(1 for fl in recomputed_flags.values() if "count_mismatch" in fl)
    print(f"  wrong_name remaining:    {n_wn}")
    print(f"  count_mismatch remaining:{n_cm}")

    print(f"\nFirst {len(examples)} drift examples:")
    for e in examples:
        print(f"  {e['arxiv_id']}  [{e['subclass']}]  matched v{e['matched_v']} of v{e['max_v']}")
        print(f"    arXiv-latest: {e['arxiv_latest']!r}  ->  S2: {e['s2']!r}")

    print(f"\nFull drift list: {OUT_DRIFT}")
    print(f"Re-flagged results: {OUT_RES}")

if __name__ == "__main__":
    main()
