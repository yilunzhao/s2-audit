"""
Pull a Semantic Scholar Datasets weekly papers diff and stream-filter to
2026 arXiv papers. Each retained record carries the END-state authors as of
the to_release date — that becomes our "W0" reference snapshot for line (b)
of the analysis (silent edit rate over ~3 months).

Usage:
    python -m src.fetch.s2_datasets 2026-02-03 2026-02-10           # default tag W0
    python -m src.fetch.s2_datasets 2026-03-10 2026-03-17 W_mid     # custom tag
"""
from __future__ import annotations
import os, sys, json, gzip, io, re, time
from datetime import datetime, timezone
from pathlib import Path
import requests
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import DATA_RAW, DOTENV

load_dotenv(DOTENV)
KEY = os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "").strip()
if not KEY:
    print("ERROR: SEMANTIC_SCHOLAR_API_KEY not set", file=sys.stderr); sys.exit(1)

ARXIV_ID_RE = re.compile(r"^(2[6-9]|[3-9]\d)\d{2}\.\d{4,5}(v\d+)?$")  # 2026+ arXiv ids

def main():
    if len(sys.argv) < 3:
        print(__doc__); sys.exit(2)
    start = sys.argv[1]
    end = sys.argv[2]
    tag = sys.argv[3] if len(sys.argv) > 3 else "W0"
    out_path = DATA_RAW / f"s2_{tag}.jsonl"
    state_path = DATA_RAW / f"s2_{tag}.state.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {"completed_files": [], "to_release": end}

    print(f"[diff] requesting diff index {start} -> {end} ...")
    r = requests.get(
        f"https://api.semanticscholar.org/datasets/v1/diffs/{start}/to/{end}/papers",
        headers={"x-api-key": KEY}, timeout=120)
    r.raise_for_status()
    diffs = r.json().get("diffs", [])
    if not diffs:
        print("[diff] empty diff list, nothing to do"); sys.exit(0)

    # Flatten all update_files across each weekly diff entry
    all_updates = []
    for d in diffs:
        all_updates.extend((d["from_release"], d["to_release"], u) for u in d.get("update_files", []))
    print(f"[diff] {len(all_updates)} update files across {len(diffs)} weekly diffs")

    out_f = out_path.open("a", encoding="utf-8")
    n_total = 0
    n_arxiv = 0
    n_kept = 0
    for idx, (fr, to, url) in enumerate(all_updates):
        # We can't use URL as a stable key (presigned), use index+to as key
        key = f"{to}::{idx}"
        if key in state["completed_files"]:
            continue
        print(f"[diff] [{idx+1}/{len(all_updates)}] {to} streaming ...", flush=True)
        for attempt in range(4):
            try:
                resp = requests.get(url, stream=True, timeout=300)
                resp.raise_for_status()
                gf = gzip.GzipFile(fileobj=resp.raw)
                buf = io.BufferedReader(gf, buffer_size=1024*1024)
                fetched_at = datetime.now(timezone.utc).isoformat()
                for raw in buf:
                    n_total += 1
                    try:
                        rec = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    eids = rec.get("externalids") or {}
                    aid = eids.get("ArXiv") or eids.get("arxiv") or eids.get("ARXIV")
                    if not aid:
                        continue
                    n_arxiv += 1
                    if not ARXIV_ID_RE.match(aid):
                        continue
                    authors = rec.get("authors") or []
                    out_f.write(json.dumps({
                        "arxiv_id": aid.split("v")[0],
                        "corpusid": rec.get("corpusid"),
                        "release": to,
                        "fetched_at": fetched_at,
                        "title": rec.get("title"),
                        "authors": [{"name": a.get("name"), "authorId": a.get("authorId")} for a in authors],
                    }, ensure_ascii=False) + "\n")
                    n_kept += 1
                resp.close()
                break
            except (requests.RequestException, EOFError) as e:
                wait = min(60, 5 * (2 ** attempt))
                print(f"[diff]   error {e!r}, retry in {wait}s", flush=True)
                time.sleep(wait)
        else:
            print(f"[diff]   gave up on {url[:80]}...", flush=True)
            continue
        out_f.flush()
        state["completed_files"].append(key)
        state_path.write_text(json.dumps(state))
        print(f"[diff]   so far: total_rows={n_total} arxiv_rows={n_arxiv} kept={n_kept}", flush=True)

    out_f.close()
    print(f"[diff] DONE tag={tag}  total={n_total} arxiv={n_arxiv} kept={n_kept}")

if __name__ == "__main__":
    main()
