"""
Helper for batch-reviewing examples/desk_reject_sample.csv. Reads a
specified row range and prints each row in human-readable form (focusing
on the disagreeing pair plus the full author lists from both sides), so a
reviewer can render judgement quickly without leaving the terminal.

To write a verdict back, supply --apply with a JSON object like:
    {"3": "real", "4": "spurious", "5": "real|note text"}

Verdicts may be: real | spurious | unsure (optionally followed by
"|<note>").

Usage:
    python -m src.analyze.review_apply --range 1-10
    python -m src.analyze.review_apply --apply '{"1":"real","2":"spurious|same person"}'
"""
from __future__ import annotations
import argparse, csv, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import EXAMPLES

CSV_PATH = EXAMPLES / "desk_reject_sample.csv"

def load_rows():
    rows = []
    with CSV_PATH.open() as f:
        reader = csv.DictReader(f)
        fields = reader.fieldnames
        for r in reader:
            rows.append(r)
    return rows, fields

def save_rows(rows, fields):
    with CSV_PATH.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow(r)

def render(row):
    print(f"row {row['row']}  [{row['subclass']}]  arxiv:{row['arxiv_id']}")
    print(f"  arXiv pos {row['arxiv_position']}: `{row['arxiv_name']}`")
    print(f"  S2    pos {row['s2_position']}: `{row['s2_name']}`")
    arx = (row.get("arxiv_full_authors") or "").split(" | ")
    s2 = (row.get("s2_full_authors") or "").split(" | ")
    print(f"  arXiv full ({len(arx)}): {' | '.join(arx)}")
    print(f"  S2    full ({len(s2)}): {' | '.join(s2)}")
    if row.get("verdict"):
        print(f"  CURRENT verdict: {row['verdict']!r}  note: {row.get('reviewer_note','')!r}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--range", help="row range like 1-10")
    ap.add_argument("--apply", help='JSON dict {row: "real|note"}')
    ap.add_argument("--show-pending", action="store_true", help="show progress")
    args = ap.parse_args()

    rows, fields = load_rows()
    by_id = {int(r["row"]): r for r in rows}

    if args.show_pending:
        n_done = sum(1 for r in rows if r.get("verdict","").strip())
        print(f"reviewed: {n_done}/{len(rows)}")
        return

    if args.apply:
        verdicts = json.loads(args.apply)
        for k, v in verdicts.items():
            i = int(k)
            if i not in by_id:
                print(f"  WARN: row {i} not in CSV"); continue
            verdict, _, note = v.partition("|")
            verdict = verdict.strip().lower()
            if verdict not in {"real", "spurious", "unsure"}:
                print(f"  WARN: row {i} bad verdict {verdict!r}"); continue
            by_id[i]["verdict"] = verdict
            if note: by_id[i]["reviewer_note"] = note.strip()
        save_rows(rows, fields)
        print(f"applied {len(verdicts)} verdicts")
        n_done = sum(1 for r in rows if r.get("verdict","").strip())
        print(f"progress: {n_done}/{len(rows)}")
        return

    if args.range:
        lo, hi = (int(x) for x in args.range.split("-"))
        for r in rows:
            i = int(r["row"])
            if lo <= i <= hi:
                render(r); print()

if __name__ == "__main__":
    main()
