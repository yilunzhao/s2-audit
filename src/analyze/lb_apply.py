"""Apply verdict JSON to examples/rule_lb_validation.csv (LB-specific helper)."""
from __future__ import annotations
import argparse, csv, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import EXAMPLES
CSV = EXAMPLES / "rule_lb_validation.csv"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", help="JSON dict {row: verdict|note}")
    args = ap.parse_args()
    if not args.apply:
        n_done = sum(1 for r in csv.DictReader(open(CSV)) if r["verdict"].strip())
        print(f"{n_done}/{sum(1 for _ in open(CSV))-1} reviewed"); return
    rows = list(csv.DictReader(open(CSV))); fields = list(rows[0].keys()) if rows else []
    by = {r["row"]: r for r in rows}
    v = json.loads(args.apply)
    for k, val in v.items():
        if k not in by: continue
        verdict, _, note = val.partition("|")
        verdict = verdict.strip().lower()
        if verdict not in ("real","spurious","unsure"): continue
        by[k]["verdict"] = verdict; by[k]["reviewer_note"] = note.strip() if note else ""
    with CSV.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader()
        for r in rows: w.writerow(r)
    print(f"applied {len(v)}; total reviewed: {sum(1 for r in rows if r['verdict'].strip())}/{len(rows)}")

if __name__ == "__main__": main()
