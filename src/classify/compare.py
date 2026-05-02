"""
Compare arXiv vs S2 author lists per paper, classify discrepancies.

Inputs:  data/raw/arxiv.jsonl, data/raw/s2_<TAG>.jsonl
Output:  data/intermediate/results_<TAG>.jsonl (per-paper diagnosis)

Categories per paper (multi-label):
  exact_match        : every aligned pair is identical (after NFC + whitespace)
  count_mismatch     : len(arxiv.authors) != len(s2.authors)
  wrong_name         : aligned pair whose surnames don't match (after norm)
  alignment_swap     : Hungarian aligner cross-paired authors who are in
                       fact correctly preserved on each side at different
                       positions; paper-level flag is dropped on those pairs
  initialized        : aligned pair where S2 truncates first name to initial(s)
  diacritics_lost    : aligned pair differs only in diacritics/case
  order_swap         : authors permuted (same set, different order)
  not_found          : S2 has no record for this arXiv id
  s2_missing_authors : S2 returned record but authors list empty
"""
from __future__ import annotations
import json, re, sys, unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import ARXIV, DATA_RAW, DATA_INTER

TAG = sys.argv[1] if len(sys.argv) > 1 else "T1"
S2 = DATA_RAW / f"s2_{TAG}.jsonl"
OUT = DATA_INTER / f"results_{TAG}.jsonl"

def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s or "")

def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s or "")
                   if not unicodedata.combining(c))

_ws = re.compile(r"\s+")
def norm(s: str) -> str:
    return _ws.sub(" ", nfc(s).strip())

def norm_loose(s: str) -> str:
    """Lowercased, accents stripped, hyphens to spaces, punctuation removed."""
    s = strip_accents(nfc(s)).lower()
    s = s.replace("-", " ").replace("'", "").replace(".", " ")
    return _ws.sub(" ", s).strip()

def split_name_arxiv(a: dict) -> tuple[str, str]:
    """arXiv gives keyname (≈ surname) and forenames. Return (given, family) loose-normalized."""
    return norm_loose(a.get("forenames", "")), norm_loose(a.get("keyname", ""))

def split_name_s2(name: str) -> tuple[str, str]:
    """S2 gives a single string; assume last token is family name."""
    n = norm(name or "")
    if not n:
        return "", ""
    parts = n.split(" ")
    if len(parts) == 1:
        return "", norm_loose(parts[0])
    return norm_loose(" ".join(parts[:-1])), norm_loose(parts[-1])

def is_initialized(arxiv_given: str, s2_given: str) -> bool:
    """E.g., arxiv='guobing' vs s2='g' or 'g b'."""
    if not arxiv_given or not s2_given:
        return False
    a_toks = arxiv_given.split()
    s_toks = s2_given.split()
    if not s_toks: return False
    a_initials = [t[0] for t in a_toks if t]
    s_initials = []
    for t in s_toks:
        t2 = t.replace(".", "")
        if len(t2) > 1:
            return False
        s_initials.append(t2)
    if not s_initials:
        return False
    n = min(len(a_initials), len(s_initials))
    if n == 0: return False
    return a_initials[:n] == s_initials[:n]

def given_compatible(a_given: str, s_given: str) -> str:
    """Classify the relationship between two given-name strings.

    Returns one of:
      'same'        - identical
      'initialized' - S2 reduced first name(s) to initials
      'middle_diff' - first given token equal; difference is only in middle
                       names/initials (extra or missing). Same person.
      'differ'      - first given tokens differ in a non-initial way
    """
    if a_given == s_given:
        return "same"
    a = a_given.split()
    s = s_given.split()
    if not a and not s: return "same"
    if not a or not s: return "differ"
    if is_initialized(a_given, s_given):
        return "initialized"
    # First given token equal -> treat middle differences as same person
    if a[0] == s[0]:
        # extras are middle tokens added/removed; allow any of them being
        # short (<=3 chars => initial-like) OR full tokens (extra middle name)
        return "middle_diff"
    # Allow the case where one side's first token is the initial of the other
    if len(a[0]) == 1 and a[0] == s[0][:1]:
        return "initialized"
    if len(s[0]) == 1 and s[0] == a[0][:1]:
        return "initialized"
    return "differ"

def diacritics_only_diff(arx_full: str, s2_full: str) -> bool:
    if arx_full == s2_full:
        return False
    return strip_accents(arx_full).lower() == strip_accents(s2_full).lower()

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

def hungarian_align(arxiv_authors: list[dict], s2_authors: list[dict]) -> list[tuple[int,int,int]]:
    """Greedy alignment by family-name edit distance (Hungarian-lite, fine for small N)."""
    n = len(arxiv_authors); m = len(s2_authors)
    if n == 0 or m == 0:
        return []
    # Cost matrix on family-name loose-norm edit distance, tie-broken by full
    a_fam = [split_name_arxiv(a)[1] for a in arxiv_authors]
    s_fam = [split_name_s2(s.get("name","") )[1] for s in s2_authors]
    pairs = []
    for i in range(n):
        for j in range(m):
            d = edit_distance(a_fam[i], s_fam[j])
            pairs.append((d, i, j))
    pairs.sort()
    used_a, used_s = set(), set()
    out = []
    for d, i, j in pairs:
        if i in used_a or j in used_s: continue
        used_a.add(i); used_s.add(j)
        out.append((i, j, d))
        if len(out) == min(n, m): break
    return out

def is_order_swap(arxiv_authors: list[dict], s2_authors: list[dict]) -> bool:
    if len(arxiv_authors) != len(s2_authors):
        return False
    a_set = sorted(norm_loose(a.get("keyname","")) for a in arxiv_authors)
    s_set = sorted(split_name_s2(s.get("name","") )[1] for s in s2_authors)
    if a_set != s_set: return False
    a_seq = [norm_loose(a.get("keyname","")) for a in arxiv_authors]
    s_seq = [split_name_s2(s.get("name","") )[1] for s in s2_authors]
    return a_seq != s_seq

def diagnose(arx: dict, s2: dict | None) -> dict:
    base = {
        "arxiv_id": arx["arxiv_id"],
        "title_arxiv": arx["title"],
        "categories": arx.get("categories", []),
        "n_arxiv": len(arx.get("authors", [])),
    }
    flags = []
    examples = []
    if s2 is None or not s2.get("found"):
        flags.append("not_found")
        return {**base, "n_s2": 0, "flags": flags, "pairs": []}
    s2_authors = s2.get("authors") or []
    base["n_s2"] = len(s2_authors)
    if len(s2_authors) == 0:
        flags.append("s2_missing_authors")
        return {**base, "flags": flags, "pairs": []}

    arx_authors = arx.get("authors", [])
    if len(arx_authors) != len(s2_authors):
        flags.append("count_mismatch")

    # Order swap (only when counts match)
    if not flags or "count_mismatch" not in flags:
        if is_order_swap(arx_authors, s2_authors):
            flags.append("order_swap")

    # Position-aligned pair-wise classification (use Hungarian to align even on count mismatch)
    aligned = hungarian_align(arx_authors, s2_authors)
    pair_recs = []
    has_wrong = has_init = has_diacr = False
    has_exact_when_paired = True
    for i, j, _d in aligned:
        a = arx_authors[i]
        s = s2_authors[j]
        a_full = norm(a.get("full",""))
        s_full = norm(s.get("name",""))
        a_g, a_f = split_name_arxiv(a)
        s_g, s_f = split_name_s2(s_full)
        pair = {
            "i": i, "j": j,
            "arxiv": a_full, "s2": s_full,
            "label": "match",
        }
        if a_full == s_full:
            pair["label"] = "exact"
        elif diacritics_only_diff(a_full, s_full):
            pair["label"] = "diacritics_lost"; has_diacr = True
            has_exact_when_paired = False
        else:
            # Compare family-name agreement first.
            fam_match = bool(a_f and s_f and a_f == s_f)
            given_rel = given_compatible(a_g, s_g) if (a_g or s_g) else "same"
            if fam_match and given_rel == "initialized":
                pair["label"] = "initialized"; has_init = True
                has_exact_when_paired = False
            elif fam_match and given_rel in ("same", "middle_diff"):
                # Same first given token; only middle names/initials differ -> same person
                pair["label"] = "middle_diff" if given_rel == "middle_diff" else "exact"
                if given_rel == "middle_diff":
                    has_exact_when_paired = False
            elif not fam_match:
                # Surnames disagree
                if a_f and s_f and edit_distance(a_f, s_f) <= 1 and given_rel in ("same","middle_diff","initialized"):
                    pair["label"] = "fuzzy_match"
                    has_exact_when_paired = False
                else:
                    pair["label"] = "wrong_name"; has_wrong = True
                    has_exact_when_paired = False
            else:
                # fam matches but given differs in a real way
                pair["label"] = "wrong_name"; has_wrong = True
                has_exact_when_paired = False
        pair_recs.append(pair)

    # Post-hoc alignment-swap filter. Hungarian alignment by family-name
    # edit distance can mis-pair authors in two ways:
    #
    # (1) Same-family swap: arXiv lists "Shunbo Zhou" + "Weimin Zhou" and S2
    #     lists "Weimin Zhou" + "Shunbo Zhou"; the aligner cross-pairs them
    #     and emits two wrong_name pairs even though both names are
    #     correctly preserved.
    # (2) Family/given order swap: arXiv "Eng Siong Chng" stored with
    #     keyname="Chng" gets aligned against S2 "Chng Eng Siong" (S2's
    #     auto-tokenizer takes the last token as family). Tokens are the
    #     same multiset on each side; only ordering differs.
    #
    # For each wrong_name pair, we test whether (a) the arXiv author's
    # exact loose-norm full name appears anywhere in S2's full list AND the
    # S2 author's exact loose-norm full name appears anywhere in arXiv's
    # full list, OR (b) the multiset of loose tokens of the arXiv author is
    # also a multiset of tokens of some S2 author AND vice versa. In
    # either case both names are correctly preserved on each side at a
    # different position; we relabel as `alignment_swap`.
    arx_loose_full = [norm_loose(norm(a.get("full", ""))) for a in arx_authors]
    s2_loose_full = [norm_loose(norm(s.get("name", ""))) for s in s2_authors]
    arx_loose_set = {x for x in arx_loose_full if x}
    s2_loose_set = {x for x in s2_loose_full if x}
    arx_token_multisets = {tuple(sorted(x.split())) for x in arx_loose_full if x}
    s2_token_multisets = {tuple(sorted(x.split())) for x in s2_loose_full if x}
    has_align_swap = False
    for pair in pair_recs:
        if pair["label"] != "wrong_name":
            continue
        a_loose = norm_loose(pair["arxiv"])
        s_loose = norm_loose(pair["s2"])
        if not (a_loose and s_loose):
            continue
        exact_swap = (a_loose in s2_loose_set) and (s_loose in arx_loose_set)
        a_tokens = tuple(sorted(a_loose.split()))
        s_tokens = tuple(sorted(s_loose.split()))
        token_swap = (
            len(a_tokens) >= 2 and len(s_tokens) >= 2
            and a_tokens in s2_token_multisets
            and s_tokens in arx_token_multisets
        )
        if exact_swap or token_swap:
            pair["label"] = "alignment_swap"
            has_align_swap = True
    # Recompute has_wrong from final pair labels
    has_wrong = any(p["label"] == "wrong_name" for p in pair_recs)

    if has_wrong: flags.append("wrong_name")
    if has_init: flags.append("initialized")
    if has_diacr: flags.append("diacritics_lost")
    if has_align_swap: flags.append("alignment_swap")

    if not flags and has_exact_when_paired and len(arx_authors) == len(s2_authors):
        flags.append("exact_match")

    return {**base, "flags": flags, "pairs": pair_recs}

def main():
    if not ARXIV.exists() or not S2.exists():
        print(f"need {ARXIV} and {S2}", file=sys.stderr); sys.exit(1)
    s2_idx: dict[str, dict] = {}
    with S2.open() as f:
        for ln in f:
            try: rec = json.loads(ln)
            except json.JSONDecodeError: continue
            s2_idx[rec["arxiv_id"]] = rec
    n = 0
    with ARXIV.open() as fin, OUT.open("w", encoding="utf-8") as fout:
        for ln in fin:
            try: arx = json.loads(ln)
            except json.JSONDecodeError: continue
            s2 = s2_idx.get(arx["arxiv_id"])
            diag = diagnose(arx, s2)
            fout.write(json.dumps(diag, ensure_ascii=False) + "\n")
            n += 1
    print(f"[compare] wrote {n} diagnoses to {OUT}")

if __name__ == "__main__":
    main()
