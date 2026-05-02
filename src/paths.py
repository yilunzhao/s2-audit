"""Project-wide path constants. Every script imports from here so that
data locations are defined exactly once.

PROJECT_ROOT: .../s2_audit
DATA_RAW:     fetched, immutable inputs
DATA_INTER:   derived per-paper / per-pair classifications
DATA_FINAL:   downstream "answer" tables cited in REPORT
"""
from __future__ import annotations
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

DATA = PROJECT_ROOT / "data"
DATA_RAW = DATA / "raw"
DATA_INTER = DATA / "intermediate"
DATA_FINAL = DATA / "final"
EXAMPLES = PROJECT_ROOT / "examples"
FIGS = PROJECT_ROOT / "figs"
LOGS = PROJECT_ROOT / "logs"

DOTENV = PROJECT_ROOT.parent / ".env"  # /Users/yilunzhao/github/paper_writeup/.env

# raw inputs
ARXIV = DATA_RAW / "arxiv.jsonl"
S2_T1 = DATA_RAW / "s2_T1.jsonl"
S2_T2 = DATA_RAW / "s2_T2.jsonl"
S2_W0 = DATA_RAW / "s2_W0.jsonl"
ARXIV_VERSION_COUNTS = DATA_RAW / "arxiv_version_counts.jsonl"
ARXIV_PER_VERSION_AUTHORS = DATA_RAW / "arxiv_per_version_authors.jsonl"

# intermediate
RESULTS_T1 = DATA_INTER / "results_T1.jsonl"
RESULTS_T1_VERSIONED = DATA_INTER / "results_T1_versioned.jsonl"
SUBCLASSED = DATA_INTER / "subclassed_pairs.jsonl"
VERSION_DRIFT = DATA_INTER / "version_drift_pairs.jsonl"
SILENT_EDITS_W0_T1 = DATA_INTER / "silent_edits_W0_T1.jsonl"

# final
DESK_REJECT_PAPERS = DATA_FINAL / "desk_reject_papers.jsonl"
DESK_REJECT_PAIRS = DATA_FINAL / "desk_reject_pairs.jsonl"
DIFFERENT_PERSON_PAPERS_TIER1 = DATA_FINAL / "different_person_papers_tier1.jsonl"
DIFFERENT_PERSON_PAPERS_TIER2 = DATA_FINAL / "different_person_papers_tier2.jsonl"
PROPAGATION_TABLE_CSV = DATA_FINAL / "propagation_table.csv"

for d in (DATA_RAW, DATA_INTER, DATA_FINAL, EXAMPLES, FIGS, LOGS):
    d.mkdir(parents=True, exist_ok=True)
