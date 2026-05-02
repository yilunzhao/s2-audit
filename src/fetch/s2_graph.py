"""
Look up each arXiv paper on Semantic Scholar via the batch endpoint.

Input:  data/raw/arxiv.jsonl
Output: data/raw/s2_<TAG>.jsonl   (TAG defaults to T1; use T2 for the 2-week re-scan)
        Each line: {"arxiv_id", "fetched_at", "found", "s2_paper_id",
                    "title", "authors":[{"name","authorId"}, ...] or null}
        We always stamp fetched_at so the T1/T2 diff is unambiguous.

Failure mode warning: if a 500-id batch repeatedly returns HTTP 400 because
of a single malformed id poisoning the batch, the script gives up on that
batch and does NOT write found:false records for the affected ids — they
will simply be missing from the output file. ~241 / 105k ids were lost
this way in the published audit run.

Run:    python -m src.fetch.s2_graph T1    # writes data/raw/s2_T1.jsonl
        python -m src.fetch.s2_graph T2    # writes data/raw/s2_T2.jsonl
"""
from __future__ import annotations
import json, os, sys, time
from datetime import datetime, timezone
from pathlib import Path
import requests
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import ARXIV, DATA_RAW, DOTENV

TAG = sys.argv[1] if len(sys.argv) > 1 else "T1"
OUT = DATA_RAW / f"s2_{TAG}.jsonl"
SEEN = DATA_RAW / f"s2_{TAG}.seen.txt"

load_dotenv(DOTENV)
API_KEY = os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "").strip()
if not API_KEY:
    print("ERROR: SEMANTIC_SCHOLAR_API_KEY not set", file=sys.stderr)
    sys.exit(1)

URL = "https://api.semanticscholar.org/graph/v1/paper/batch"
FIELDS = "externalIds,title,authors.name,authors.authorId"
BATCH = 500
HEADERS = {"x-api-key": API_KEY, "Content-Type": "application/json"}

def load_seen() -> set[str]:
    if not SEEN.exists():
        return set()
    return {ln.strip() for ln in SEEN.read_text().splitlines() if ln.strip()}

def iter_arxiv_ids():
    if not ARXIV.exists():
        print(f"ERROR: {ARXIV} not found; run fetch_arxiv.py first", file=sys.stderr)
        sys.exit(1)
    with ARXIV.open() as f:
        for ln in f:
            try:
                rec = json.loads(ln)
            except json.JSONDecodeError:
                continue
            yield rec["arxiv_id"]

def post_batch(ids: list[str], attempt: int = 0):
    payload = {"ids": [f"ARXIV:{i}" for i in ids]}
    try:
        r = requests.post(URL, params={"fields": FIELDS}, headers=HEADERS,
                          json=payload, timeout=120)
        if r.status_code == 429:
            wait = int(r.headers.get("Retry-After", "5"))
            time.sleep(max(wait, 2))
            return post_batch(ids, attempt + 1)
        if r.status_code >= 500:
            if attempt >= 6: r.raise_for_status()
            time.sleep(min(60, 2 ** attempt * 3))
            return post_batch(ids, attempt + 1)
        r.raise_for_status()
        return r.json()
    except requests.RequestException as e:
        if attempt >= 6: raise
        wait = min(60, 2 ** attempt * 3)
        print(f"[s2] error {e!r}, retry in {wait}s", flush=True)
        time.sleep(wait)
        return post_batch(ids, attempt + 1)

def main():
    seen = load_seen()
    out_f = OUT.open("a", encoding="utf-8")
    seen_f = SEEN.open("a", encoding="utf-8")

    pending: list[str] = []
    total = 0
    found = 0
    for aid in iter_arxiv_ids():
        if aid in seen:
            continue
        pending.append(aid)
        if len(pending) < BATCH:
            continue
        total += len(pending)
        ts = datetime.now(timezone.utc).isoformat()
        try:
            resp = post_batch(pending)
        except Exception as e:
            print(f"[s2] giving up on this batch: {e}", flush=True)
            pending = []
            continue
        # Response is a list aligned with input; missing => null
        for aid_in, item in zip(pending, resp):
            if item is None:
                rec = {"arxiv_id": aid_in, "fetched_at": ts, "found": False}
            else:
                authors = item.get("authors") or []
                rec = {
                    "arxiv_id": aid_in,
                    "fetched_at": ts,
                    "found": True,
                    "s2_paper_id": item.get("paperId"),
                    "title": item.get("title"),
                    "authors": [
                        {"name": a.get("name"), "authorId": a.get("authorId")}
                        for a in authors
                    ],
                }
                found += 1
            out_f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            seen_f.write(aid_in + "\n")
            seen.add(aid_in)
        out_f.flush()
        seen_f.flush()
        print(f"[s2] sent={total} found={found}", flush=True)
        pending = []
        time.sleep(1.0)  # 1 RPS to stay safely inside the API key's quota

    # Tail batch
    if pending:
        total += len(pending)
        ts = datetime.now(timezone.utc).isoformat()
        try:
            resp = post_batch(pending)
        except Exception as e:
            print(f"[s2] giving up on tail batch: {e}", flush=True)
            resp = [None] * len(pending)
        for aid_in, item in zip(pending, resp):
            if item is None:
                rec = {"arxiv_id": aid_in, "fetched_at": ts, "found": False}
            else:
                authors = item.get("authors") or []
                rec = {
                    "arxiv_id": aid_in,
                    "fetched_at": ts,
                    "found": True,
                    "s2_paper_id": item.get("paperId"),
                    "title": item.get("title"),
                    "authors": [
                        {"name": a.get("name"), "authorId": a.get("authorId")}
                        for a in authors
                    ],
                }
                found += 1
            out_f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            seen_f.write(aid_in + "\n")
        out_f.flush(); seen_f.flush()

    out_f.close(); seen_f.close()
    print(f"[s2] DONE tag={TAG} total={total} found={found}")

if __name__ == "__main__":
    main()
