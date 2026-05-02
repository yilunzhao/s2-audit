"""
Rule-based filter for "spurious" desk-reject pairs.

A pair is "spurious" when the S2 name string and the arXiv name string
refer to the same real person, but the upstream classifier still routed
the pair into the desk_reject set. Manual review of 280 sampled pairs
identified seven recurring patterns of spurious classification:

  R1  Western nickname / formal-name pairs
        Tom <-> Thomas, Mike <-> Michael, Don <-> Donald, ...
  R2  Diacritic / non-ASCII transliteration
        Pol l-stroke <-> l, German esszett <-> ss, Czech caron-letter <-> v+letter,
        Turkish s-cedilla <-> s, Norwegian/Danish o-stroke / ae <-> oe / ae,
        Japanese long-vowel h, ...
  R3  LaTeX-encoding residue
        s-caron rendered as 'vs' or 's', n-acute as "'n", c-cedilla as 'cc', ...
  R4  CJK glyph injected as gloss
        "J. Li 李", "Zifan Lin 林"
  R5  Compound-surname expansion
        Spanish two-surname, Iranian compound, etc.
  R6  Family-given token reorder
        "Liang En-Wei" vs "Enwei Liang"
  R7  Roman-numeral suffix re-position
        "David H. Smith IV" <-> "IV David H. Smith"

`is_spurious(arxiv_name, s2_name, full_arxiv, full_s2)` returns True iff
any rule fires. Each rule has its own helper that returns True with a
short label (used to populate a "spurious_reason" column in the audit
output).

This filter is applied in src.analyze.desk_reject after the existing
hyphenation and substantive-token filters, before the final per-paper
desk-reject count.
"""
from __future__ import annotations
import re, unicodedata

# ----------------------------------------------------------------------
# R1 — Western nicknames

# Each entry maps a casual/short form to its formal/long form (lower-case).
# When BOTH forms are name-tokens, both directions are accepted.
NICKNAME_PAIRS = [
    ("tom",   "thomas"),
    ("mike",  "michael"),
    ("mick",  "michael"),
    ("will",  "william"),
    ("bill",  "william"),
    ("billy", "william"),
    ("liam",  "william"),
    ("don",   "donald"),
    ("dan",   "daniel"),
    ("danny", "daniel"),
    ("dave",  "david"),
    ("davy",  "david"),
    ("rob",   "robert"),
    ("bob",   "robert"),
    ("bobby", "robert"),
    ("rick",  "richard"),
    ("rich",  "richard"),
    ("dick",  "richard"),
    ("rickey","richard"),
    ("jim",   "james"),
    ("jimmy", "james"),
    ("jamie", "james"),
    ("nick",  "nicholas"),
    ("nicky", "nicholas"),
    ("nico",  "nicholas"),
    ("chris", "christopher"),
    ("christ","christopher"),
    ("kit",   "christopher"),
    ("alex",  "alexander"),
    ("sasha", "alexander"),
    ("aleks", "aleksandr"),
    ("alex",  "alexey"),
    ("alex",  "aleksey"),
    ("tim",   "timothy"),
    ("timmy", "timothy"),
    ("ed",    "edward"),
    ("ned",   "edward"),
    ("eddie", "edward"),
    ("ted",   "theodore"),
    ("theo",  "theodore"),
    ("teddy", "theodore"),
    ("ben",   "benjamin"),
    ("benny", "benjamin"),
    ("benji", "benjamin"),
    ("sam",   "samuel"),
    ("sammy", "samuel"),
    ("matt",  "matthew"),
    ("matty", "matthew"),
    ("andy",  "andrew"),
    ("drew",  "andrew"),
    ("steve", "steven"),
    ("steve", "stephen"),
    ("steph", "stephen"),
    ("steph", "stephanie"),
    ("phil",  "philip"),
    ("phil",  "phillip"),
    ("greg",  "gregory"),
    ("joe",   "joseph"),
    ("joey",  "joseph"),
    ("ron",   "ronald"),
    ("ronnie","ronald"),
    ("jerry", "gerald"),
    ("gerry", "gerald"),
    ("hal",   "harold"),
    ("harry", "harold"),
    ("harry", "henry"),
    ("hank",  "henry"),
    ("frank", "francis"),
    ("frankie","francis"),
    ("fred",  "frederick"),
    ("fred",  "alfred"),
    ("freddie","frederick"),
    ("vic",   "victor"),
    ("walt",  "walter"),
    ("kev",   "kevin"),
    ("ant",   "anthony"),
    ("tony",  "anthony"),
    ("max",   "maxwell"),
    ("max",   "maximilian"),
    ("lou",   "louis"),
    ("louie", "louis"),
    ("art",   "arthur"),
    ("artie", "arthur"),
    ("dom",   "dominic"),
    ("zach",  "zachary"),
    ("zack",  "zachary"),
    ("nate",  "nathaniel"),
    ("nate",  "nathan"),
    ("al",    "albert"),
    ("al",    "alan"),
    ("bart",  "bartholomew"),
    ("norm",  "norman"),
    ("stan",  "stanley"),
    ("hans",  "johannes"),  # German
    ("hank",  "hendrick"),
    ("jess",  "jessica"),
    ("jesse", "jessica"),
    ("jessie","jessica"),
    ("jen",   "jennifer"),
    ("jenny", "jennifer"),
    ("becky", "rebecca"),
    ("liz",   "elizabeth"),
    ("beth",  "elizabeth"),
    ("betty", "elizabeth"),
    ("kate",  "katherine"),
    ("katie", "katherine"),
    ("kathy", "katherine"),
    ("kathi", "katherine"),
    ("cathy", "catherine"),
    ("trish", "patricia"),
    ("pat",   "patricia"),
    ("pat",   "patrick"),
    ("meg",   "margaret"),
    ("maggie","margaret"),
    ("peggy", "margaret"),
    ("annie", "anne"),
    ("annie", "anna"),
    ("susie", "susan"),
    ("sue",   "susan"),
    ("joey",  "josephine"),
    ("jo",    "joanna"),
    ("debbie","deborah"),
    ("debby", "deborah"),
    ("gabby", "gabrielle"),
    ("vicky", "victoria"),
    ("toni",  "antonia"),
    ("hanna", "hannaneh"),
    ("ron",   "aaron"),
    ("ronnie","aaron"),
    ("ryo",   "ryoh"),  # Japanese long vowel
    ("eric",  "ericson"),
    # additional pairs found via validation
    ("mark",  "marcus"),
    ("ercheng","eric"),  # Chinese-English given-name pairing
    ("hanna", "hannaneh"),
    ("hanna", "johanna"),
    ("eddy",  "edward"),
    ("micky", "michael"),
    ("trish", "patricia"),
    ("walt",  "walter"),
    ("mac",   "mackenzie"),
    ("becky", "rebecca"),
    ("elsa",  "elizabeth"),
    ("nat",   "nathaniel"),
    ("sandy", "alexandra"),
    # additional pairs from FN audit subagent
    ("sid",   "siddhant"),
    ("sid",   "sidney"),
    ("chris", "christos"),
    ("ola",   "olga"),
    ("kostya","konstantin"),
    ("dima",  "dmitry"),
    ("misha", "mikhail"),
    ("kolya", "nikolai"),
    ("vania", "vanessa"),
    ("ella",  "elizabeth"),
]

_NICKNAME_LOOKUP: dict[tuple[str, str], str] = {}
for short, long_ in NICKNAME_PAIRS:
    _NICKNAME_LOOKUP[(short, long_)] = "nickname"
    _NICKNAME_LOOKUP[(long_, short)] = "nickname"

# Hyphen-class regex (ASCII hyphen and the Unicode dashes).
_HYPHEN_RE = re.compile(r"[-‐‑‒–—―]")

def rule_nickname(a_first: str, s_first: str) -> str | None:
    """If a_first <-> s_first is a known nickname pair, return label."""
    if not a_first or not s_first: return None
    if (a_first, s_first) in _NICKNAME_LOOKUP:
        return f"R1_nickname({a_first}<->{s_first})"
    return None

# ----------------------------------------------------------------------
# R2 — non-ASCII / diacritic transliteration

# Map non-ASCII characters to their canonical ASCII transliteration
# (covering: Polish, German, French, Czech, Slovak, Hungarian, Norwegian,
# Danish, Swedish, Spanish, Portuguese, Turkish, Japanese, Vietnamese).
TRANSLIT = {
    "ł": "l", "Ł": "l",
    "ø": "o", "Ø": "o",
    "æ": "ae", "Æ": "ae",
    "œ": "oe", "Œ": "oe",
    "ß": "ss", "ẞ": "ss",
    "ı": "i", "İ": "i",
    "ş": "s", "Ş": "s",
    "ğ": "g", "Ğ": "g",
    "ç": "c", "Ç": "c",
    "ñ": "n", "Ñ": "n",
    "ð": "d", "Ð": "d",
    "þ": "th", "Þ": "th",
    "ě": "e", "Ě": "e",
    "š": "s", "Š": "s",
    "č": "c", "Č": "c",
    "ž": "z", "Ž": "z",
    "ř": "r", "Ř": "r",
    "ť": "t", "Ť": "t",
    "ď": "d", "Ď": "d",
    "ý": "y", "Ý": "y",
    "ą": "a", "Ą": "a",
    "ę": "e", "Ę": "e",
    "ć": "c", "Ć": "c",
    "ń": "n", "Ń": "n",
    "ś": "s", "Ś": "s",
    "ź": "z", "Ź": "z",
    "ż": "z", "Ż": "z",
    # German umlauts (also written as oe/ae/ue)
    "ä": "ae", "Ä": "ae",
    "ö": "oe", "Ö": "oe",
    "ü": "ue", "Ü": "ue",
    # Norwegian/Danish Å -- a-with-ring-above
    "å": "a", "Å": "a",
    # Croatian / Bosnian / Serbian
    "đ": "dj", "Đ": "dj",
}

def _ascii_translit(s: str) -> str:
    """Apply explicit-mapping transliteration first, then NFKD strip combining marks.
    Also normalises Unicode dash variants (-, ‐, ‑, ‒, –, —, ―) to a single
    ASCII hyphen and removes loose apostrophes that come from LaTeX accent
    macros (e.g. "Wo'zniak"). Lower-cases at the end."""
    if not s: return ""
    out = []
    for ch in s:
        out.append(TRANSLIT.get(ch, ch))
    norm = "".join(out)
    norm = unicodedata.normalize("NFKD", norm)
    norm = "".join(c for c in norm if not unicodedata.combining(c))
    norm = _HYPHEN_RE.sub("-", norm)
    return norm.lower()

# An additional normalization that collapses German-style double-vowel
# transliterations ("oe" -> "o", "ae" -> "a", "ue" -> "u", "ss" -> "s")
# back to their drop-the-diacritic form. This is used in the diacritic
# rule's fallback so that "Jörg" (-> "joerg" after TRANSLIT) and "Joerg"
# both reduce to the same string regardless of which transliteration
# convention S2 chose. Both sides are run through the same collapse, so
# false-positive risk on natural occurrences of "oe"/"ae"/"ue" is low
# (the natural sequences are equally affected on both sides).
_VOWEL_COLLAPSE = [
    (re.compile(r"oe"), "o"),
    (re.compile(r"ae"), "a"),
    (re.compile(r"ue"), "u"),
    (re.compile(r"ss"), "s"),
]
def _collapse_double_vowels(s: str) -> str:
    out = s
    for pat, repl in _VOWEL_COLLAPSE:
        out = pat.sub(repl, out)
    return out

def _has_non_ascii(s: str) -> bool:
    return any(ord(c) > 127 for c in (s or ""))

def _edit_distance(a: str, b: str) -> int:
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

UMLAUT_ESZETT = set("äöüÄÖÜßẞ")

def rule_diacritic(a: str, s: str) -> str | None:
    """If both names normalize to the same ASCII transliteration, same person.

    Direct TRANSLIT-equality is always allowed. The fallback "drop
    double-vowel" collapse (oe<->o, ae<->a, ue<->u, ss<->s) is only
    applied when at least one side has a German umlaut/eszett (ä, ö, ü,
    ß) — that is exactly the case where ö<->oe<->o substitution is
    expected. We do NOT apply the collapse when the only non-ASCII
    character is something else (e.g. Polish ł, Czech š), because in
    those cases the German double-vowel substitution is unmotivated and
    we would falsely merge distinct names ("Michał" / "Michael" —
    after Polish ł stripping that's "Michal" / "Michael", which is a
    Polish<->English name translation, not a diacritic variant)."""
    if not a or not s: return None
    a1, s1 = _ascii_translit(a), _ascii_translit(s)
    if a1 == s1:
        return "R2_diacritic"
    has_umlaut = any(c in UMLAUT_ESZETT for c in (a + s))
    if has_umlaut:
        if _collapse_double_vowels(a1) == _collapse_double_vowels(s1):
            return "R2_diacritic_collapse"
    return None

# ----------------------------------------------------------------------
# R3 — LaTeX-encoding residue
#
# Common artefacts: '\v{s}' renders as "vs" or "ˇs"; '\v{c}' as "vc";
# '\v{r}' as "vr"; '\v{t}' as "vt"; "\'s" as "'s"; "\'n" as "'n";
# "\'i" as "'i"; "\'a" as "'a"; "\"u" as "u" or "¨u"; "\AA" as "AA"; ...
LATEX_PATTERNS = [
    # caron (hacek): rendered as 'v'+letter; can occur mid-word
    # ("Frantivsek" for "František"), at word end ("Tomavs" for "Tomáš"),
    # or even before a consonant ("Elivska" for "Eliška" where 'š'
    # is followed by 'k'). To trigger only on the LaTeX artefact we
    # require the character BEFORE the 'v' to be a vowel — that is the
    # signature of an embedded \v{X} where X follows a vowel.
    (re.compile(r"(?<=[aeiouy])v([scrztd])"), r"\1"),
    # also allow 'v' at start of word followed by caron-able consonant
    # and then a vowel/word-end (catches less common patterns)
    (re.compile(r"\bv([scrztd])(?=[aeiouy]|$|\b)"), r"\1"),
    # acute / cedilla artefacts: 's, 'n, 'i, 'a, 'e, 'o, 'u, 'y, 'c, 'z
    (re.compile(r"'([snciaeoyzu])"), r"\1"),
    # alt acute: ´X also seen
    (re.compile(r"´([snciaeoyzu])"), r"\1"),
    (re.compile(r"`([aeiouy])"), r"\1"),
    # diaeresis: ¨ followed by vowel/letter
    (re.compile(r"¨([a-z])"), r"\1"),
    # cc -> c (French c-cedilla rendered as cc)
    (re.compile(r"cc"), r"c"),
    # German double letters from babel encoding of umlauts
    (re.compile(r"uu"), r"u"),
    # Doubled "aa" at start of a word -- typical of Norwegian Å rendered as
    # "AA" when ASCII-stripped. Example: "Åsmund" -> "AAsmund".
    (re.compile(r"\baa"), r"a"),
    # Hungarian double-acute (\H{o}) rendered as "Ho" or "Hö" — appears
    # ONLY mid-word ("GergHo" for "Gergő"). The lookbehind requirement
    # of a preceding letter is critical: without it the pattern would
    # collapse legitimate "Ho..." Asian given names like "Ho Kei",
    # "Hongrui", "Hong" etc. into "o..."/"ongrui"/"ong" and create
    # false-positive matches.
    (re.compile(r"(?<=[a-z])h([ouöü])(?=[a-z]|\s|$)"), r"\1"),
    # Czech/Slovak short-e with caron (\v{e}) rendered as "ve" mid-word
    # (rule_diacritic + LATEX caron rule already cover the simpler "ve+vowel" case;
    # this captures "ve+consonant" boundary).
    (re.compile(r"ve([a-z])"), r"e\1"),
    # Croatian/Bosnian Đ rendered as "DJ" (capitalized) or "dj"
    (re.compile(r"\bdj"), "d"),
    # Polish/Hungarian acute on consonant rendered as suffixed apostrophe
    # already handled by 'X above
]

def _strip_latex(s: str) -> str:
    if not s: return ""
    # Apply explicit unicode -> ASCII transliteration FIRST so that the
    # arXiv-side precomposed character (š) and the S2-side LaTeX residue
    # ("vs") both end up at the same surface form (s).
    out = "".join(TRANSLIT.get(c, c) for c in s)
    out = out.lower()
    for pat, repl in LATEX_PATTERNS:
        out = pat.sub(repl, out)
    out = unicodedata.normalize("NFKD", out)
    out = "".join(c for c in out if not unicodedata.combining(c))
    return out

def rule_latex_residue(a: str, s: str) -> str | None:
    if not a or not s: return None
    a1, s1 = _strip_latex(a), _strip_latex(s)
    if a1 == s1:
        return "R3_latex_residue"
    # Fallback: also collapse double-vowel transliterations, but only when
    # at least one side has a German umlaut/eszett (the only diacritics
    # whose transliterations can vary between dropping the diacritic and
    # the eszett-style "oe"/"ae"/"ue"/"ss" form). Without this guard the
    # collapse falsely merges Polish "Michał" with English "Michael"
    # (after ł stripping the post-collapse strings collide via "ae"->"a").
    if any(c in UMLAUT_ESZETT for c in (a + s)):
        if _collapse_double_vowels(a1) == _collapse_double_vowels(s1):
            return "R3_latex_residue_collapse"
    return None

# ----------------------------------------------------------------------
# R4 — CJK glyphs added as gloss
CJK_RE = re.compile(r"[぀-ヿ㐀-䶿一-鿿豈-﫿]")

def _strip_cjk(s: str) -> str:
    return CJK_RE.sub(" ", s or "")

def rule_cjk_gloss(a: str, s: str) -> str | None:
    """If S2 has CJK glyphs and stripping them gives a name compatible with
    arXiv (loose-equal or initialed), it's a CJK gloss annotation."""
    if not s: return None
    if not CJK_RE.search(s): return None
    s_no_cjk = _strip_cjk(s)
    if _ascii_translit(s_no_cjk).split() == _ascii_translit(a).split():
        return "R4_cjk_gloss"
    # also accept initialed match
    a_loose = _ascii_translit(a)
    s_loose = _ascii_translit(s_no_cjk)
    if a_loose == s_loose:
        return "R4_cjk_gloss"
    return None

# ----------------------------------------------------------------------
# R5 — compound-surname expansion
#
# arXiv: "Alberto Rodríguez";  S2: "Alberto Rodríguez González"  (Spanish two-surname)
# arXiv: "Keivan Alizadeh";    S2: "Keivan Alizadeh-Vahid"        (Iranian compound)
# arXiv: "Tajana Rosing";      S2: "Tajana Šimunić" (single-name overlap, harder)
#
# Rule fires when one side is a strict substring (token-level) of the other
# and both sides share at least the family's first token.
def _tokens(s: str) -> list[str]:
    """Tokenise a name on whitespace AND on any Unicode hyphen-ish dash so
    that "Liang En-Wei" yields ["liang", "en", "wei"] rather than
    ["liang", "en-wei"]. Also strips stray apostrophes inside tokens
    (LaTeX accent residue: "Wo'zniak" -> "wozniak")."""
    norm = _HYPHEN_RE.sub(" ", _ascii_translit(s))
    norm = norm.replace("'", "")
    return norm.split()

AFFILIATION_KEYWORDS = {
    "university","univ","institute","laboratory","lab","labs","department",
    "dept","school","center","centre","corporation","corp","company","inc",
    "ltd","llc","gmbh","sa","ag","kg","group","section","division",
    "engineering","sciences","science","technology","tech","national",
    "academy","faculty","college","centre","research","photonics",
    # honorific / membership tokens
    "ieee","acm","aps","aaai","aaas","frs","mae","fellow","member",
    "graduate","senior","associate","professor","prof","dr","mr","ms",
    # well-known company/lab names
    "meta","google","microsoft","apple","amazon","nvidia","openai","ibm",
    "tencent","alibaba","baidu","huawei","samsung","intel","oracle",
    "samsung","facebook","stanford","harvard","mit","princeton","yale",
    "cornell","columbia","caltech","oxford","cambridge","tsinghua",
    "peking","zhejiang","fudan","sjtu","sustech","ethz","eth","epfl","ucla",
    "syracuse","melbourne","barcelona","cambridge","ucla","ucsb","ucsd",
    "tu","kaist","kit","hkust","hku","cuhk",
    # affiliation-suffix words
    "usa","uk","china","japan","korea","india","france","germany",
    "italy","spain","brazil","russia","poland","czech","slovakia",
    "germany","switzerland","netherlands","sweden","norway","finland",
    "ireland","portugal","austria","belgium","greece","turkey",
    "zurich","beijing","shanghai","tokyo","seoul","sydney","london",
    "paris","berlin","rome","madrid","moscow","vienna","amsterdam",
    "hong","kong","singapore","taipei","busan","kyoto",
    # generic geo / suffix
    "city","state","country","of","at","in","the","and",
}

def _has_affiliation_token(tokens: list[str]) -> bool:
    """True if any token (or compound) looks like an institution/affiliation."""
    for t in tokens:
        if t in AFFILIATION_KEYWORDS:
            return True
        # detect long uppercase abbreviations like "INAFOsservatorio"
        if len(t) > 6 and any(t.startswith(k) for k in ["inaf","cnrs","cern","kek","desy"]):
            return True
    return False

def rule_compound_expansion(a: str, s: str) -> str | None:
    """One side's tokens are a strict subsequence of the other's, AND the
    longer side does not contain affiliation/institution tokens.

    To stay conservative we additionally require:
      - the shorter side has >= 2 substantive tokens (a true name, not a
        mononym), and
      - the longer side adds at most 2 extra tokens (so we don't accept
        long affiliation tails or whole new given-name syllables).
      - extra tokens are NOT pure additional given-name syllables when
        the family is the same and the given strings already differ in
        prefix length (catches "Yang Sun" <-> "Yang-yi Sun" — distinct
        pinyin, NOT a compound-surname expansion).
    """
    if not a or not s: return None
    ta, ts = _tokens(a), _tokens(s)
    if not ta or not ts: return None
    def is_subseq(short, long_):
        i = 0
        for tok in long_:
            if i < len(short) and tok == short[i]:
                i += 1
        return i == len(short)
    def check(short, long_, label):
        if not is_subseq(short, long_):
            return None
        # affiliation guard
        if _has_affiliation_token(long_):
            return None
        # require shorter side to be at least 2 substantive tokens
        sub = [t for t in short if len(t) > 1]
        if len(sub) < 2:
            return None
        n_extra = len(long_) - len(short)
        if n_extra > 2:
            return None
        # If the only difference is the longer side adds tokens INSIDE
        # the given-name region (i.e. between first and last token of
        # short), it's likely a different given name, not a surname
        # expansion -- reject.
        # Find the position of the long side's tokens that are NOT in
        # short.
        i = 0
        extras_positions = []
        for j, tok in enumerate(long_):
            if i < len(short) and tok == short[i]:
                i += 1
            else:
                extras_positions.append(j)
        # if any extra falls strictly between short's first and last
        # token (i.e. middle of the name), reject
        # Heuristic: extras at positions 0 (prefix) or len(long_)-1
        # (suffix) are surname-like; extras in the interior are
        # often new given-name syllables ("yi" inside "Yang yi Sun").
        if any(0 < p < len(long_) - 1 for p in extras_positions):
            # interior extras -> probably a different name, not an
            # additional surname token
            return None
        return label
    if len(ta) < len(ts):
        r = check(ta, ts, "R5_expansion(s_longer)")
        if r: return r
    if len(ts) < len(ta):
        r = check(ts, ta, "R5_expansion(a_longer)")
        if r: return r
    return None

# ----------------------------------------------------------------------
# R6 — family-given order swap
#
# arXiv: "Liang En-Wei";  S2: "Enwei Liang"  (Eastern family-first vs given-first).
#
# Rule fires when sorted token multisets are equal (already handled by
# alignment_swap upstream for exact tokens), OR when concatenation of all
# tokens edge-to-edge yields the same string on both sides — which catches
# the hyphen/space inconsistencies on top of order swap.
def rule_family_given_swap(a: str, s: str) -> str | None:
    if not a or not s: return None
    ta, ts = _tokens(a), _tokens(s)
    if not ta or not ts: return None
    if sorted(ta) == sorted(ts) and ta != ts:
        return "R6_token_reorder"
    a_concat = "".join(ta); s_concat = "".join(ts)
    if a_concat == s_concat and ta != ts:
        return "R6_concat_reorder"
    # also accept hyphen-merge variants: arXiv "Liang En-Wei" produces
    # tokens [liang, en, wei] but the same name written without the
    # hyphen in S2 would tokenise to [enwei, liang]. The character
    # multisets must match AND at least one of arxiv's multi-character
    # tokens must appear *intact* in s2's tokens (or vice versa) — this
    # blocks pure-anagram coincidences and literal typos like
    # "Ohtsuki"/"Ohtuski" where chars match but no whole token agrees.
    if sorted(a_concat) == sorted(s_concat) and a_concat != s_concat:
        ta_long = {t for t in ta if len(t) > 1}
        ts_long = {t for t in ts if len(t) > 1}
        # Tokens unique to each side (the "non-shared" tokens). For a
        # legitimate hyphen-merge case ([liang, en, wei] vs [enwei,
        # liang]) the non-shared parts on each side concatenate to the
        # same string ("enwei" == "enwei"). For a literal typo case
        # ([ohtsuki, tomoaki] vs [ohtuski, tomoaki]) the non-shared
        # tokens concatenate to "ohtsuki" vs "ohtuski" -- different.
        ta_only = sorted([t for t in ta if t not in ts_long])
        ts_only = sorted([t for t in ts if t not in ta_long])
        if "".join(ta_only) == "".join(ts_only) and (ta_long & ts_long):
            return "R6_hyphen_merge_reorder"
    # also handle the case where one side has an extra single-letter
    # token (a middle initial S2 added). After dropping single-letter
    # tokens from both sides, multisets should match.
    ta_no_init = [t for t in ta if len(t) > 1]
    ts_no_init = [t for t in ts if len(t) > 1]
    if (sorted(ta_no_init) == sorted(ts_no_init)
        and ta != ts and ta_no_init):
        return "R6_reorder_with_extra_initial"
    return None

# ----------------------------------------------------------------------
# R7 — Roman-numeral suffix re-position

ROMAN_SUFFIX_RE = re.compile(r"(?:^|\s)(ii|iii|iv|v|vi|vii|viii|ix|x|jr|sr)(?:\s|$)")

def _strip_roman(s: str) -> str:
    s = (s or "").lower()
    s = ROMAN_SUFFIX_RE.sub(" ", " " + s + " ")
    return " ".join(s.split())

def rule_roman_suffix(a: str, s: str) -> str | None:
    if not a or not s: return None
    has_roman_a = bool(ROMAN_SUFFIX_RE.search(" " + a.lower() + " "))
    has_roman_s = bool(ROMAN_SUFFIX_RE.search(" " + s.lower() + " "))
    if not (has_roman_a or has_roman_s): return None
    if _ascii_translit(_strip_roman(a)) == _ascii_translit(_strip_roman(s)):
        return "R7_roman_suffix"
    return None

# ----------------------------------------------------------------------
# R8 — initial-form match
#
# Family matches AND one side's first given token is a single letter that
# matches the first letter of the other side's first given token.
# Example: "Christian Jooß" <-> "C. Jooss" — after diacritic translit
# both surnames are "jooss"; given is "christian" vs "c", which is the
# initial of "christian". Same person.
def rule_initial_form(a: str, s: str) -> str | None:
    a_clean = _strip_latex(a); s_clean = _strip_latex(s)
    ta = a_clean.split(); ts = s_clean.split()
    if len(ta) < 2 or len(ts) < 2: return None
    if ta[-1] != ts[-1]: return None  # families must match
    a_first = ta[0]; s_first = ts[0]
    if a_first == s_first: return None  # not interesting; equal givens caught elsewhere
    a_init = a_first.replace(".", "")
    s_init = s_first.replace(".", "")
    # one is a single-char initial of the other
    if len(s_init) == 1 and a_init.startswith(s_init):
        return "R8_initial_form(s)"
    if len(a_init) == 1 and s_init.startswith(a_init):
        return "R8_initial_form(a)"
    return None

# ----------------------------------------------------------------------
# R9 — Roman-numeral suffix re-position with concatenation tolerance
#
# arXiv "David H. Smith IV" vs S2 "IV DavidH.Smith" — S2 dropped
# whitespace between tokens AND moved roman numeral to the front.
def rule_roman_concat(a: str, s: str) -> str | None:
    a_low = a.lower(); s_low = s.lower()
    has_a = bool(ROMAN_SUFFIX_RE.search(" " + a_low + " "))
    has_s = bool(ROMAN_SUFFIX_RE.search(" " + s_low + " "))
    if not (has_a or has_s): return None
    a_strip = _strip_roman(a); s_strip = _strip_roman(s)
    a_chars = "".join(_ascii_translit(a_strip).split())
    s_chars = "".join(_ascii_translit(s_strip).split())
    # also strip any non-alpha
    a_chars = re.sub(r"[^a-z]", "", a_chars)
    s_chars = re.sub(r"[^a-z]", "", s_chars)
    if a_chars and a_chars == s_chars:
        return "R9_roman_concat"
    return None

# ----------------------------------------------------------------------
# R10 — CJK gloss + initial-form
#
# arXiv "Jiadong Li" vs S2 "J. Li 李" — S2 collapsed the given to an
# initial AND added a CJK gloss for the surname. R4 only checked exact
# loose-equality; this catches the initial-form variant.
def rule_cjk_initial(a: str, s: str) -> str | None:
    if not s or not CJK_RE.search(s): return None
    s_no_cjk = _strip_cjk(s)
    if rule_initial_form(a, s_no_cjk):
        return "R10_cjk_initial"
    return None

# ----------------------------------------------------------------------
# R11 — affiliation-as-author
#
# Many S2 records concatenate the affiliation onto the author's name,
# producing strings like:
#   "Tomasz Wo'zniak Guangdong University of Foreign Studies"
#   "Andrew H. Proppe National Research Council Canada"
#   "Charles H. Ahn Department of Applied Physics"
# When you cite the author, you'd cite just the prefix that matches the
# arXiv name. The trailing tokens are non-author affiliation tokens.
# We treat these as spurious because the displayed name contains the
# correct author followed by an institution, not a fabricated person.
#
# Rule fires when one side's tokens are a strict prefix of the other,
# AND the trailing extra tokens look like institution words. Distinct
# from R5 (compound-surname expansion), which we limit to *non*-affiliation
# extras.
def rule_affiliation_glued(a: str, s: str) -> str | None:
    if not a or not s: return None
    ta, ts = _tokens(a), _tokens(s)
    if not ta or not ts: return None

    def is_prefix_with_affiliation_tail(short, long_):
        if len(short) >= len(long_): return False
        if long_[:len(short)] != short: return False
        tail = long_[len(short):]
        if not tail: return False
        # Tail must contain at least one institution keyword OR be all
        # uppercase-like tokens that don't look like name tokens
        if _has_affiliation_token(tail):
            return True
        return False

    if is_prefix_with_affiliation_tail(ta, ts):
        return "R11_affiliation_glued(s)"
    if is_prefix_with_affiliation_tail(ts, ta):
        return "R11_affiliation_glued(a)"
    return None

# ----------------------------------------------------------------------
# R12 — full-author-list awareness
#
# When the surviving (arxiv_name, s2_name) disagreement is itself just
# the by-product of S2 inflating its author list with affiliation /
# institution / country strings, the *actual* arXiv author often appears
# verbatim — or as an affiliation-glued / initial-form variant — at some
# other position in S2's full author list. Hungarian alignment then
# produces a misleading wrong_name pair against an unrelated S2 entry.
#
# Example (row 58 of the FN audit):
#     arXiv:  Marie Schölch | Óscar Jiménez-Arranz | Mercè Romero-Gómez | Xavier Luri
#     S2:     M. Scholch | 'O. Jim'enez-Arranz | M. Romero-G'omez |
#             Xavier Luri Departament de Fisica Quantica ... |
#             U. Barcelona | Institut de Ciencies del Cosmos | ...
# The real author is at S2 position 3 (affiliation glued), but the aligner
# pairs arXiv pos 3 with S2 pos 6 ("Institut de Ciencies del Cosmos").
# R12 detects this by scanning S2's full list for any entry that matches
# the arXiv name under one of our existing same-person rules (loose-equal,
# affiliation-glued, or initial-form). The same scan is run in reverse
# (s2_name versus arXiv full list).
#
# Precision guards:
#   - require both sides of the candidate match to have >= 2 substantive
#     tokens (avoid catching mononyms / initials that match by accident);
#   - reuse the existing high-precision sub-rules — we don't introduce a
#     new permissive matcher;
#   - skip the entry that IS s2_name / arxiv_name itself.
_R12_HONORIFICS = {
    "md","mr","mrs","ms","dr","prof","sri","smt","shri","hon","saint","st",
    "ieee","acm","fellow","member","graduate","senior","associate",
}
_R12_PARTICLES = {
    "de","del","della","di","da","do","dos","das","von","van","der","den",
    "le","la","el","al","bin","ibn","ben","abu","abdul",
}
def _is_substantive_token_v2(tok: str) -> bool:
    """Used by R12 only — a token must be 2+ chars and not an honorific or particle."""
    if not tok or len(tok) < 2: return False
    if tok in _R12_HONORIFICS: return False
    if tok in _R12_PARTICLES: return False
    return True

def _has_min_substantive_tokens(name: str, n: int = 2) -> bool:
    return sum(1 for t in _tokens(name) if _is_substantive_token_v2(t)) >= n

def _looks_like_non_name(s: str) -> bool:
    """Heuristic: the displayed string looks like an affiliation / institution
    / country fragment rather than a person's name. Covers cases such as
    "New Haven", "Bar-Ilan University", "of Cse", "Institut de Ciencies del
    Cosmos". When the FLAGGED s2 entry is itself a non-name, the citation
    using that entry is desk-reject-worthy regardless of whether the real
    author appears elsewhere in the list -- so we hold off on firing R12."""
    if not s: return True
    toks = _tokens(s)
    if not toks: return True
    # majority of tokens look affiliation-y -> not a name
    affil = sum(1 for t in toks if t in AFFILIATION_KEYWORDS)
    if affil >= max(1, len(toks) // 2):
        return True
    # token of length >= 6 that is itself an affiliation keyword (e.g. "haven")
    # -> looks like a place name (e.g. "New Haven") even if minority share
    if any(t in AFFILIATION_KEYWORDS and len(t) >= 4 for t in toks):
        # extra check: if the first token also looks affiliation-y or is a
        # particle/honorific, lean non-name
        if toks[0] in AFFILIATION_KEYWORDS or toks[0] in _R12_PARTICLES or toks[0] in _R12_HONORIFICS:
            return True
    return False

def rule_full_list(arxiv_name: str, s2_name: str,
                   arxiv_full: list[str] | None,
                   s2_full: list[str] | None) -> str | None:
    """Catch alignment artefacts where the flagged S2 entry looks like a
    plausible person but the *actual* arXiv author appears elsewhere in
    S2's full list under one of our high-precision same-person rules.

    We deliberately do NOT fire when the flagged S2 entry itself looks
    like a non-name (e.g. "New Haven", "Bar-Ilan University") because in
    that case the citation built from S2's data would be desk-reject
    worthy regardless of what else lives in the list — we should keep
    the pair flagged as real."""
    if not arxiv_full and not s2_full: return None
    if not _has_min_substantive_tokens(arxiv_name, 2) and not _has_min_substantive_tokens(s2_name, 2):
        return None

    def matches_same_person(a: str, b: str) -> bool:
        if not a or not b: return False
        # exact loose equality
        if _ascii_translit(a) == _ascii_translit(b):
            return True
        # affiliation-glued
        if rule_affiliation_glued(a, b):
            return True
        # CJK gloss
        if rule_cjk_gloss(a, b):
            return True
        # initial form when family matches
        if rule_initial_form(a, b):
            return True
        return False

    def _count_loose(name: str, lst: list[str]) -> int:
        n = _ascii_translit(name)
        return sum(1 for x in lst if _ascii_translit(x) == n)

    # When the FLAGGED s2_name (the "wrong" string in the pair) appears
    # MORE TIMES in s2_full than that same string appears in arxiv_full,
    # the disagreement is an S2-side duplication, not a Hungarian alignment
    # artefact. Example: arxiv has [Zhaoyang, Zhoumianze] but S2 stored
    # [Zhaoyang, Zhaoyang] -- s2_full has "Zhaoyang" twice, arxiv only
    # once. The pair "Zhoumianze -> Zhaoyang" should remain real.
    if s2_full and arxiv_full:
        if _count_loose(s2_name, s2_full) > _count_loose(s2_name, arxiv_full):
            return None
        if _count_loose(arxiv_name, arxiv_full) > _count_loose(arxiv_name, s2_full):
            return None

    if s2_full and _has_min_substantive_tokens(arxiv_name, 2):
        # only fire if the FLAGGED S2 entry is itself a normal-looking name
        if not _looks_like_non_name(s2_name):
            for other in s2_full:
                if not other or other == s2_name: continue
                if matches_same_person(arxiv_name, other):
                    return "R12_arxiv_present_in_s2_list"
    if arxiv_full and _has_min_substantive_tokens(s2_name, 2):
        if not _looks_like_non_name(arxiv_name):
            for other in arxiv_full:
                if not other or other == arxiv_name: continue
                if matches_same_person(s2_name, other):
                    return "R12_s2_present_in_arxiv_list"
    return None

# ----------------------------------------------------------------------
# combined entry point
ALL_RULES = [
    rule_diacritic,
    rule_latex_residue,
    rule_cjk_gloss,
    rule_cjk_initial,
    rule_affiliation_glued,
    rule_compound_expansion,
    rule_roman_suffix,
    rule_roman_concat,
    rule_family_given_swap,
    rule_initial_form,
]

def is_spurious(arxiv_name: str, s2_name: str,
                arxiv_full: list[str] | None = None,
                s2_full: list[str] | None = None) -> str | None:
    """Return a label for the matching rule, or None if no rule fires.

    `arxiv_full` and `s2_full` are optional: when supplied, the
    full-author-list rule R12 also runs and can catch alignment artefacts
    where the disagreement is only with an inflated affiliation entry,
    while the real arXiv author is present elsewhere in S2's list."""
    # Nickname rule looks at the first given token (after dropping family).
    a_tokens = _tokens(arxiv_name)
    s_tokens = _tokens(s2_name)
    if a_tokens and s_tokens:
        # heuristic: assume last token is family; rule_nickname compares first givens
        a_first = a_tokens[0] if len(a_tokens) >= 2 else ""
        s_first = s_tokens[0] if len(s_tokens) >= 2 else ""
        # also require family to match (loose) so we don't conflate Mike X with Michael Y
        a_family = a_tokens[-1] if a_tokens else ""
        s_family = s_tokens[-1] if s_tokens else ""
        if a_family == s_family:
            r = rule_nickname(a_first, s_first)
            if r: return r
    for rule in ALL_RULES:
        r = rule(arxiv_name, s2_name)
        if r: return r
    if arxiv_full or s2_full:
        r = rule_full_list(arxiv_name, s2_name, arxiv_full, s2_full)
        if r: return r
    return None
