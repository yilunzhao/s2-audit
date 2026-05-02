"""
Sub-classify the wrong_name pairs from line (a) into finer categories.

Reads all aligned author pairs labelled `wrong_name` in
data/results_T1.jsonl and routes each pair into one of the buckets
below, in priority order:

  family_compound_split  arXiv has a multi-token surname (e.g. "Lanza de
                         Cristoforis"); S2 keeps only the last token.
  family_typo            Surnames differ but are within edit distance 2
                         of each other after loose normalization.
  family_disagree        Surnames differ by more than that (probably
                         attributed to a different person).
  given_truncated        Family matches; S2's first given is a strict
                         loose-prefix of arXiv's first given (S2 lost
                         characters from the end). E.g. Shuaiyang -> Shuai.
  given_extended         Family matches; arXiv's first given is a strict
                         loose-prefix of S2's first given (S2 added extra
                         characters). E.g. Yuan -> Yuanfei.
  given_typo             Family matches; first given tokens disagree but
                         within edit distance <=2 with neither a prefix
                         of the other. E.g. Wenjun -> Wenju (also Hongyan
                         -> Hongyang via a single insertion).
  given_substitution     Family matches; first given tokens disagree
                         beyond edit distance 2 and neither is a prefix.
                         E.g. Yanghua -> Yang (where Yang is *not* a
                         prefix of Yanghua under loose form: actually
                         Yanghua -> Yang IS a prefix; this bucket catches
                         the residual cases such as Junkai -> Jun where
                         Jun IS a 3-letter prefix of Junkai... handled
                         under given_truncated. The substitution bucket
                         picks up things like Jianbo vs Jian (also
                         prefix). True substitution example: Sheng vs
                         Shenglan -> extended; Nanshu vs Na -> truncated;
                         leaves cases where neither prefix nor typo).
  given_token_reorder    Both names share the same multiset of given
                         tokens but in a different order.
  other                  Anything we did not classify above.

Output:
  - console summary with counts and 95% Wilson CIs
  - data/intermediate/subclassed_pairs.jsonl with per-pair labels for downstream
"""
from __future__ import annotations
import json, math, sys, re, unicodedata
from pathlib import Path
from collections import Counter, defaultdict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import RESULTS_T1, SUBCLASSED

IN = RESULTS_T1
OUT = SUBCLASSED

def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s or "")

def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s or "")
                   if not unicodedata.combining(c))

_ws = re.compile(r"\s+")
def loose(s: str) -> str:
    s = strip_accents(nfc(s)).lower()
    s = s.replace("-", " ").replace("'", "").replace(".", " ")
    return _ws.sub(" ", s).strip()

def edit_distance(a: str, b: str) -> int:
    if a == b: return 0
    if not a: return len(b)
    if not b: return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[-1] + 1, prev[j-1] + (ca != cb)))
        prev = cur
    return prev[-1]

def split_full(name: str) -> tuple[str, str, list[str]]:
    """Return (given_loose, family_loose, all_tokens_loose). Family = last token."""
    n = loose(name)
    if not n: return "", "", []
    toks = n.split()
    if len(toks) == 1: return "", toks[0], toks
    return " ".join(toks[:-1]), toks[-1], toks

def first_token(s: str) -> str:
    s = s.strip()
    if not s: return ""
    return s.split()[0]

def classify(arx: str, s2: str) -> str:
    a_g, a_f, a_toks = split_full(arx)
    s_g, s_f, s_toks = split_full(s2)
    a1 = first_token(a_g)
    s1 = first_token(s_g)

    # 1. Token reorder: identical token multisets in different order. Catches
    #    Eastern-name family/given swaps like "Eng Siong Chng" vs "Chng Eng Siong".
    if a_toks and s_toks and sorted(a_toks) == sorted(s_toks) and a_toks != s_toks:
        return "given_token_reorder"

    # 2. Compound-surname collapse: arXiv has a longer multi-token surname
    #    whose last token equals S2's family. E.g. "Lanza de Cristoforis"
    #    -> "Cristoforis", or "M. K Megha Mariam" -> "Mariam".
    if a_f != s_f:
        if s_f in a_toks and len(a_toks) > len(s_toks):
            return "family_compound_split"
        if a_f in s_toks and len(s_toks) > len(a_toks):
            return "family_compound_split"

    # 3. Family-name layer.
    if a_f != s_f:
        d_fam = edit_distance(a_f, s_f) if (a_f and s_f) else max(len(a_f), len(s_f))
        # family_typo requires (a) small edit distance AND (b) the given names
        # also look like the same person, otherwise the small surname edit is
        # a coincidence between two unrelated authors.
        if a_f and s_f and d_fam <= 2 and abs(len(a_f)-len(s_f)) <= 2:
            # family_typo only when the given names strongly suggest the same
            # person: empty on both sides, equal first tokens, or strict prefix.
            # Edit-distance similarity on short pinyin given names is too noisy
            # to use as evidence of identity ("Li Feng" vs "Min Fang" share 1
            # edit on family and 2 on given but are unrelated people).
            given_same_person = (
                (not a1 and not s1)
                or (a1 and s1 and a1 == s1)
                or (a1 and s1 and (a1.startswith(s1) or s1.startswith(a1))
                    and min(len(a1), len(s1)) >= 2)
            )
            if given_same_person:
                return "family_typo"
        return "family_disagree"

    # 4. Family equal: dig into given-name disagreement.
    if not a1 and not s1:
        return "other"
    if a1 == s1:
        # First given token matches but pair was still wrong_name -> a later
        # token disagreed in some non-trivial way.
        return "other"
    # prefix relations on the first given token
    if a1 and s1 and a1.startswith(s1) and len(s1) < len(a1):
        return "given_truncated"
    if a1 and s1 and s1.startswith(a1) and len(a1) < len(s1):
        return "given_extended"
    # typo vs substitution by edit distance
    d = edit_distance(a1, s1)
    if d <= 2 and abs(len(a1) - len(s1)) <= 2:
        return "given_typo"
    return "given_substitution"

def wilson(k: int, n: int, z: float = 1.96) -> tuple[float,float]:
    if n == 0: return (0.0, 0.0)
    p = k / n; denom = 1 + z*z/n
    centre = (p + z*z/(2*n)) / denom
    half = (z * math.sqrt(p*(1-p)/n + z*z/(4*n*n))) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))

def main():
    pair_counts = Counter()
    paper_with_each = defaultdict(set)
    examples = defaultdict(list)
    n_pairs = 0
    n_papers_with_wrong = 0
    with IN.open() as fin, OUT.open("w") as fout:
        for ln in fin:
            r = json.loads(ln)
            if "wrong_name" not in r["flags"]:
                continue
            n_papers_with_wrong += 1
            for p in r.get("pairs", []):
                if p["label"] != "wrong_name":
                    continue
                n_pairs += 1
                bucket = classify(p["arxiv"], p["s2"])
                pair_counts[bucket] += 1
                paper_with_each[bucket].add(r["arxiv_id"])
                if len(examples[bucket]) < 8:
                    examples[bucket].append((r["arxiv_id"], p["arxiv"], p["s2"]))
                fout.write(json.dumps({
                    "arxiv_id": r["arxiv_id"],
                    "subclass": bucket,
                    "arxiv_name": p["arxiv"],
                    "s2_name": p["s2"],
                }, ensure_ascii=False) + "\n")

    print(f"papers with at least one wrong_name pair: {n_papers_with_wrong}")
    print(f"total wrong_name pairs:                  {n_pairs}")
    print(f"\n-- pair-level subclass counts --")
    order = ["family_compound_split", "family_typo", "family_disagree",
             "given_truncated", "given_extended",
             "given_typo", "given_substitution",
             "given_token_reorder", "other"]
    for b in order:
        k = pair_counts[b]
        if k == 0: continue
        lo, hi = wilson(k, n_pairs)
        print(f"  {b:24s} {k:>7d}  {k/n_pairs:6.2%}  [{lo:.2%},{hi:.2%}]")
    # paper-level (a paper with multiple buckets gets counted once per bucket)
    print(f"\n-- paper-level coverage (a paper may show up in multiple buckets) --")
    for b in order:
        s = paper_with_each[b]
        if not s: continue
        print(f"  {b:24s} {len(s):>7d}  {len(s)/n_papers_with_wrong:6.2%}")

    # Examples
    print(f"\n-- examples --")
    for b in order:
        if not examples[b]: continue
        print(f"\n  [{b}]")
        for aid, ax, s2 in examples[b]:
            print(f"    {aid}  arXiv: {ax!r:38s}  ->  S2: {s2!r}")

    print(f"\nFull per-pair subclass labels in {OUT}")

if __name__ == "__main__":
    main()
