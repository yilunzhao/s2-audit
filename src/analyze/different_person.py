"""
Filter the wrong_name pairs down to those where S2 is attributing the paper
to a person other than the one arXiv lists, then compute paper-level rates.

We provide two tiers, controlled by --tier:

TIER 1 (--tier 1, default) — STRICT
    Only family_disagree + given_substitution survive, with the additional
    constraint that the disagreement is not just a dropped honorific
    (Md, Mr, Dr, Sri), a name particle (de, van, bin), or a token
    re-ordering. This is the most defensible "completely different person"
    rate.

TIER 2 (--tier 2) — INCLUSIVE
    Adds given_truncated, given_extended, given_typo, and
    family_compound_split. The rationale is the user-facing rule: a
    single-letter initial ("G." for "Guobing") is an accepted academic
    abbreviation, but a multi-character form that disagrees with the
    arXiv name is wrong — whether it is a truncated syllable
    (Shuaiyang -> Shuai), an extended pseudo-name (Yuan -> Yuanfei), a
    typo (Yaoqing -> Yaoqin), or the wrong piece of a compound surname
    (Hoang-Dieu Vu -> V. Dieu). All such cases would mis-cite the paper
    if copied verbatim into a bibliography.

Both tiers exclude:
  - family_typo: transliteration of accented or non-Latin characters
    (Tanış -> Tanics, Weiß -> Weiss). Same person.
  - given_token_reorder: name written family-first vs given-first
    (Eng Siong Chng <-> Chng Eng Siong). Same person.
  - other: encoding artifacts (smart quotes, LaTeX residue,
    NFC/NFD differences). Same person.
  - initialized (not part of wrong_name to begin with): one-letter initial
    abbreviations like "G." for "Guobing". Accepted convention.

Inputs:  data/results_T1.jsonl, data/wrong_name_subclass.jsonl
Outputs: data/final/different_person_papers_tier{1,2}.jsonl  (per pair)
         console summary with paper-level + pair-level rates and 95% Wilson CI
"""
from __future__ import annotations
import json, math, re, sys, unicodedata
from pathlib import Path
from collections import Counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import RESULTS_T1, SUBCLASSED, DATA_FINAL

RESULTS = RESULTS_T1
SUBCLASS = SUBCLASSED

# CLI: optional --tier N (default 1)
TIER = 1
for i, a in enumerate(sys.argv):
    if a == "--tier" and i + 1 < len(sys.argv):
        TIER = int(sys.argv[i+1])
if TIER not in (1, 2):
    print("usage: python -m src.analyze.different_person [--tier 1|2]", file=sys.stderr); sys.exit(2)
OUT = DATA_FINAL / f"different_person_papers_tier{TIER}.jsonl"

TIER1_SUBCLASSES = {"family_disagree", "given_substitution"}
TIER2_SUBCLASSES = TIER1_SUBCLASSES | {
    "given_truncated", "given_extended", "given_typo", "family_compound_split"
}
INCLUDED = TIER1_SUBCLASSES if TIER == 1 else TIER2_SUBCLASSES

HONORIFICS = {"md", "md.", "mr", "mr.", "mrs", "mrs.", "ms", "ms.",
              "dr", "dr.", "prof", "prof.", "sri", "smt", "shri",
              "hon", "hon.", "pr", "pr.", "saint", "st", "st."}
PARTICLES = {"de", "del", "della", "di", "da", "do", "dos", "das",
             "von", "van", "der", "den", "le", "la", "el", "al",
             "bin", "ibn", "ben", "abu", "abdul"}

def loose(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = s.replace("-", " ").replace("'", "").replace(".", " ")
    return re.sub(r"\s+", " ", s).strip()

def edit_distance(a: str, b: str) -> int:
    if a == b: return 0
    if not a: return len(b)
    if not b: return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j]+1, cur[-1]+1, prev[j-1] + (ca != cb)))
        prev = cur
    return prev[-1]

def split_full(name: str):
    n = loose(name)
    if not n: return "", "", []
    toks = n.split()
    if len(toks) == 1: return "", toks[0], toks
    return " ".join(toks[:-1]), toks[-1], toks

def is_substantive_token(tok: str) -> bool:
    if not tok: return False
    if len(tok) <= 1: return False
    if tok in HONORIFICS: return False
    if tok in PARTICLES: return False
    return True

def is_different_person(arx: str, s2: str, subclass: str) -> bool:
    """Return True if the pair should be counted as a different-person error
    under the currently selected TIER."""
    if subclass not in INCLUDED:
        return False

    a_g, a_f, a_toks = split_full(arx)
    s_g, s_f, s_toks = split_full(s2)
    a1 = a_toks[0] if a_toks else ""
    s1 = s_toks[0] if s_toks else ""

    # rule A: surnames clearly disagree (typos and compound-splits already
    # routed to other subclasses). Reject cases where S2's tokens are a
    # re-shuffle of arXiv's tokens (token-reorder leak), and require both
    # family tokens to be substantive (not single chars, honorifics, particles).
    if subclass == "family_disagree":
        if s_toks and a_toks and set(s_toks) <= set(a_toks):
            return False
        if s_toks and a_toks and set(a_toks) <= set(s_toks):
            return False
        if s_f and s_f in a_toks[:-1]:
            return False
        if a_f and a_f in s_toks[:-1]:
            return False
        if not is_substantive_token(a_f) or not is_substantive_token(s_f):
            return False
        return True

    # rule B: same family, completely different given (not prefix, not typo,
    # both substantive tokens — excludes honorifics and bare initials).
    if subclass == "given_substitution":
        if a_f != s_f:
            return False
        if not (is_substantive_token(a1) and is_substantive_token(s1)):
            return False
        if set(s_toks) <= set(a_toks) or set(a_toks) <= set(s_toks):
            return False
        if a1 in s_toks or s1 in a_toks:
            return False
        return True

    # tier 2 buckets — multi-character disagreement on the given or family
    # name that is not a recognized abbreviation form. For these we first
    # filter out hyphenation-only differences: if joining every loose given
    # token edge-to-edge (no whitespace) yields the same string on both
    # sides, the only difference is whether the name was hyphenated or
    # tokenized differently (e.g. "Zheng-Jun" -> ["zheng","jun"] vs
    # "Zhengjun" -> ["zhengjun"]). Same person.
    if subclass in ("given_truncated", "given_extended", "given_typo"):
        a_given_concat = "".join(a_toks[:-1]) if len(a_toks) >= 2 else ""
        s_given_concat = "".join(s_toks[:-1]) if len(s_toks) >= 2 else ""
        if a_given_concat and s_given_concat and a_given_concat == s_given_concat:
            return False
        if not is_substantive_token(s1) or not is_substantive_token(a1):
            return False
        if subclass == "given_typo" and (len(s1) <= 1 or len(a1) <= 1):
            return False
        return True

    if subclass == "family_compound_split":
        # arXiv has a multi-token surname; S2 collapsed it to a single token,
        # often the wrong piece. Always counts as a wrong-person error
        # because the resulting bibliographic record cannot be matched back
        # to the actual author.
        return True

    return False

def wilson(k: int, n: int, z: float = 1.96):
    if n == 0: return (0.0, 0.0)
    p = k / n; denom = 1 + z*z/n
    centre = (p + z*z/(2*n)) / denom
    half = (z * math.sqrt(p*(1-p)/n + z*z/(4*n*n))) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))

def main():
    sub_idx: dict[tuple[str, str, str], str] = {}
    with SUBCLASS.open() as f:
        for ln in f:
            r = json.loads(ln)
            sub_idx[(r["arxiv_id"], r["arxiv_name"], r["s2_name"])] = r["subclass"]

    n_papers_total = 0
    n_papers_diffperson = 0
    n_pairs_total = 0
    n_pairs_diffperson = 0
    bucket_per_pair = Counter()
    examples = []

    with RESULTS.open() as fin, OUT.open("w") as fout:
        for ln in fin:
            r = json.loads(ln)
            n_papers_total += 1
            paper_has_diffperson = False
            for p in r.get("pairs", []):
                if p["label"] != "wrong_name":
                    continue
                n_pairs_total += 1
                key = (r["arxiv_id"], p["arxiv"], p["s2"])
                sc = sub_idx.get(key, "?")
                if not is_different_person(p["arxiv"], p["s2"], sc):
                    continue
                n_pairs_diffperson += 1
                bucket_per_pair[sc] += 1
                paper_has_diffperson = True
                if len(examples) < 40:
                    examples.append({
                        "arxiv_id": r["arxiv_id"],
                        "subclass": sc,
                        "title": (r.get("title_arxiv") or "")[:90],
                        "arxiv_name": p["arxiv"],
                        "s2_name": p["s2"],
                    })
                fout.write(json.dumps({
                    "arxiv_id": r["arxiv_id"],
                    "subclass": sc,
                    "arxiv_name": p["arxiv"],
                    "s2_name": p["s2"],
                }, ensure_ascii=False) + "\n")
            if paper_has_diffperson:
                n_papers_diffperson += 1

    print(f"=== Different-person rate (tier {TIER}) ===\n")
    print(f"  Tier {TIER} includes subclasses: {sorted(INCLUDED)}\n")
    print(f"Total papers in audit (n_arxiv): {n_papers_total}")
    print(f"Total wrong_name pairs:          {n_pairs_total}")
    print()
    lo, hi = wilson(n_papers_diffperson, n_papers_total)
    print(f"Papers with >=1 diff-person pair: {n_papers_diffperson} "
          f"({n_papers_diffperson/n_papers_total:.3%})  95% CI [{lo:.3%}, {hi:.3%}]")
    lo, hi = wilson(n_pairs_diffperson, n_pairs_total)
    print(f"Pairs flagged as diff-person:     {n_pairs_diffperson} "
          f"({n_pairs_diffperson/n_pairs_total:.3%} of wrong_name pairs)  "
          f"95% CI [{lo:.3%}, {hi:.3%}]")
    print()
    print("Pair-level breakdown by source bucket:")
    for sc, k in bucket_per_pair.most_common():
        print(f"  {sc:24s} {k:>6d}")

    print(f"\nSample diff-person examples (showing {len(examples)}):")
    for e in examples:
        print(f"  {e['arxiv_id']}  [{e['subclass']}]")
        print(f"    arXiv: {e['arxiv_name']!r}  ->  S2: {e['s2_name']!r}")

    print(f"\nFull list written to {OUT}")

if __name__ == "__main__":
    main()
