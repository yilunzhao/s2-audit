"""
Fetch per-version author lists from arXiv for every paper currently flagged
as a discrepancy (wrong_name OR count_mismatch). The arXiv Atom API is
version-aware when the id_list value carries a version suffix:

    id_list=2601.21767       -> entry for the latest version
    id_list=2601.21767v1     -> entry as it stood at v1
    id_list=2601.21767v2     -> entry as it stood at v2
    ...

Pipeline (resumable):

  Phase 1 — discover version counts
    For each flagged arxiv_id, query the API without a version suffix and
    parse the returned entry's <id> URL, which always ends in v<MAX>.
    Output: data/arxiv_version_counts.jsonl (one JSON per arxiv_id).

  Phase 2 — fetch every per-version author list
    For each paper with MAX >= 2, query <base>v1, <base>v2, ..., <base>v<MAX>.
    Each per-version query returns authors as recorded at that version.
    Output: data/arxiv_per_version_authors.jsonl
            (one JSON per (arxiv_id, version) pair).

We deliberately do NOT assume any fixed version count: every paper is
queried for every one of its actual versions, derived from MAX.

Run:
    python -m src.fetch.arxiv_versions phase1
    python -m src.fetch.arxiv_versions phase2
"""
from __future__ import annotations
import json, sys, time, re
from pathlib import Path
from xml.etree import ElementTree as ET
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import DATA_RAW, RESULTS_T1, ARXIV_VERSION_COUNTS, ARXIV_PER_VERSION_AUTHORS

API = "http://export.arxiv.org/api/query"
NS = {"a": "http://www.w3.org/2005/Atom"}
HEADERS = {"User-Agent": "S2-author-audit/1.0 (yilun.zhao@yale.edu)"}
RATE_SLEEP = 3.5  # arXiv asks for >=3s between API requests
BATCH = 100       # max id_list size

OUT_VC = ARXIV_VERSION_COUNTS
SEEN_VC = DATA_RAW / "arxiv_version_counts.seen.txt"
OUT_PV = ARXIV_PER_VERSION_AUTHORS
SEEN_PV = DATA_RAW / "arxiv_per_version_authors.seen.txt"

VERSION_SUFFIX_RE = re.compile(r"v(\d+)$")

def collect_flagged_ids() -> list[str]:
    ids = set()
    with RESULTS_T1.open() as f:
        for ln in f:
            r = json.loads(ln)
            flags = r.get("flags") or []
            if any(fl in {"wrong_name", "count_mismatch", "s2_missing_authors"} for fl in flags):
                ids.add(r["arxiv_id"])
    return sorted(ids)

def load_seen(p: Path) -> set[str]:
    if not p.exists(): return set()
    return {ln.strip() for ln in p.read_text().splitlines() if ln.strip()}

def request(params: dict, attempt: int = 0) -> ET.Element:
    try:
        r = requests.get(API, params=params, headers=HEADERS, timeout=120)
        if r.status_code in (429, 503):
            wait = int(r.headers.get("Retry-After", "30"))
            print(f"  [api] {r.status_code}, sleeping {wait}s")
            time.sleep(max(wait, 5))
            return request(params, attempt + 1)
        r.raise_for_status()
        return ET.fromstring(r.content)
    except (requests.RequestException, ET.ParseError) as e:
        if attempt >= 5: raise
        wait = min(60, 5 * (2 ** attempt))
        print(f"  [api] error {e!r}, retry in {wait}s")
        time.sleep(wait)
        return request(params, attempt + 1)

def parse_entries(root: ET.Element) -> list[dict]:
    out = []
    for entry in root.findall("a:entry", NS):
        eid = entry.findtext("a:id", default="", namespaces=NS).strip()
        # Some "no entry" responses are signalled by id=http://arxiv.org/api/errors
        if "/api/errors" in eid: continue
        title = (entry.findtext("a:title", default="", namespaces=NS) or "").strip()
        published = entry.findtext("a:published", default="", namespaces=NS) or ""
        updated = entry.findtext("a:updated", default="", namespaces=NS) or ""
        authors = [a.findtext("a:name", default="", namespaces=NS).strip()
                    for a in entry.findall("a:author", NS)]
        out.append({"id": eid, "title": title, "published": published,
                     "updated": updated, "authors": authors})
    return out

def phase1():
    """Discover the latest version number per flagged paper."""
    ids = collect_flagged_ids()
    print(f"[phase1] flagged papers to inspect: {len(ids)}")
    seen = load_seen(SEEN_VC)
    pending = [a for a in ids if a not in seen]
    print(f"[phase1] resuming with {len(pending)} pending")
    out_f = OUT_VC.open("a", encoding="utf-8")
    seen_f = SEEN_VC.open("a", encoding="utf-8")
    for i in range(0, len(pending), BATCH):
        batch = pending[i:i+BATCH]
        root = request({"id_list": ",".join(batch), "max_results": BATCH})
        entries = parse_entries(root)
        # arXiv may return entries in arbitrary order; index by base id
        idx = {}
        for e in entries:
            tail = e["id"].rsplit("/", 1)[-1]
            m = VERSION_SUFFIX_RE.search(tail)
            if not m: continue
            base = tail[:m.start()]
            idx[base] = (int(m.group(1)), e)
        for base in batch:
            if base in idx:
                v, e = idx[base]
                out_f.write(json.dumps({
                    "arxiv_id": base,
                    "max_version": v,
                    "title": e["title"],
                    "published": e["published"],
                    "updated_latest": e["updated"],
                    "n_authors_latest": len(e["authors"]),
                }) + "\n")
            else:
                out_f.write(json.dumps({
                    "arxiv_id": base,
                    "max_version": None,
                    "error": "not in API response",
                }) + "\n")
            seen_f.write(base + "\n")
        out_f.flush(); seen_f.flush()
        n_done = len(seen) + i + len(batch)
        print(f"[phase1] batch {i//BATCH+1}/{(len(pending)+BATCH-1)//BATCH}  done={n_done}/{len(ids)}")
        time.sleep(RATE_SLEEP)
    out_f.close(); seen_f.close()
    print("[phase1] DONE")

def phase2():
    """Fetch every per-version author list for multi-version papers."""
    if not OUT_VC.exists():
        print("ERROR: run phase1 first", file=sys.stderr); sys.exit(1)
    # Build version-id list per paper
    targets: list[str] = []  # entries like '2601.21767v1'
    multi_papers = 0
    with OUT_VC.open() as f:
        for ln in f:
            r = json.loads(ln)
            v = r.get("max_version")
            if v is None or v < 2: continue
            multi_papers += 1
            for k in range(1, v + 1):
                targets.append(f"{r['arxiv_id']}v{k}")
    print(f"[phase2] multi-version papers: {multi_papers}")
    print(f"[phase2] total per-version queries: {len(targets)}")

    seen = load_seen(SEEN_PV)
    pending = [t for t in targets if t not in seen]
    print(f"[phase2] resuming with {len(pending)} pending")
    out_f = OUT_PV.open("a", encoding="utf-8")
    seen_f = SEEN_PV.open("a", encoding="utf-8")
    for i in range(0, len(pending), BATCH):
        batch = pending[i:i+BATCH]
        root = request({"id_list": ",".join(batch), "max_results": BATCH})
        entries = parse_entries(root)
        idx = {}  # versioned_id -> entry
        for e in entries:
            tail = e["id"].rsplit("/", 1)[-1]
            idx[tail] = e
        for vid in batch:
            e = idx.get(vid)
            if e is None:
                out_f.write(json.dumps({"versioned_id": vid, "found": False}) + "\n")
            else:
                m = VERSION_SUFFIX_RE.search(vid)
                base = vid[:m.start()] if m else vid
                ver = int(m.group(1)) if m else None
                out_f.write(json.dumps({
                    "versioned_id": vid,
                    "arxiv_id": base,
                    "version": ver,
                    "found": True,
                    "updated": e["updated"],
                    "authors": e["authors"],
                }, ensure_ascii=False) + "\n")
            seen_f.write(vid + "\n")
        out_f.flush(); seen_f.flush()
        n_done = len(seen) + i + len(batch)
        print(f"[phase2] batch {i//BATCH+1}/{(len(pending)+BATCH-1)//BATCH}  done={n_done}/{len(targets)}")
        time.sleep(RATE_SLEEP)
    out_f.close(); seen_f.close()
    print("[phase2] DONE")

def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("phase1", "phase2"):
        print(__doc__); sys.exit(2)
    if sys.argv[1] == "phase1": phase1()
    else: phase2()

if __name__ == "__main__":
    main()
