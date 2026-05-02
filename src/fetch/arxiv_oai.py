"""
Harvest arXiv metadata via OAI-PMH for papers first submitted in 2026.

OAI datestamp = last-modified, not first-submitted. We harvest from
FROM_DATE onwards, then filter records whose <id> starts with '26' (i.e.
first submitted 2026-01 or later) and whose <created> >= FROM_DATE.

Output: data/raw/arxiv.jsonl     (one JSON per record, append-only, resumable)
State:  data/raw/arxiv.state.json (last resumptionToken or 'done')
"""
from __future__ import annotations
import json, os, sys, time, re
from pathlib import Path
from xml.etree import ElementTree as ET
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import ARXIV, DATA_RAW

OAI = "https://oaipmh.arxiv.org/oai"
FROM_DATE = "2026-01-01"
UNTIL_DATE = "2026-05-01"   # inclusive end of window (today)
ID_PREFIX_RE = re.compile(r"^(2[6-9]|[3-9]\d)\d{2}\.")  # 2026+ first-submission

OUT = ARXIV
SEEN = DATA_RAW / "arxiv.seen.txt"     # arxiv_ids already written
STATE = DATA_RAW / "arxiv.state.json"

NS = {
    "oai": "http://www.openarchives.org/OAI/2.0/",
    "arx": "http://arxiv.org/OAI/arXiv/",
}

def load_seen() -> set[str]:
    if not SEEN.exists():
        return set()
    return {ln.strip() for ln in SEEN.read_text().splitlines() if ln.strip()}

def save_state(token: str | None, done: bool = False):
    STATE.write_text(json.dumps({"token": token, "done": done}))

def load_state() -> dict:
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"token": None, "done": False}

def parse_record(rec: ET.Element) -> dict | None:
    md = rec.find("oai:metadata/arx:arXiv", NS)
    if md is None:
        return None
    aid = md.findtext("arx:id", default="", namespaces=NS).strip()
    if not aid:
        return None
    title = (md.findtext("arx:title", default="", namespaces=NS) or "").strip()
    created = md.findtext("arx:created", default="", namespaces=NS).strip()
    cats = (md.findtext("arx:categories", default="", namespaces=NS) or "").strip()
    authors = []
    for a in md.findall("arx:authors/arx:author", NS):
        keyname = (a.findtext("arx:keyname", default="", namespaces=NS) or "").strip()
        fore = (a.findtext("arx:forenames", default="", namespaces=NS) or "").strip()
        suffix = (a.findtext("arx:suffix", default="", namespaces=NS) or "").strip()
        full = " ".join(p for p in [fore, keyname, suffix] if p)
        authors.append({"forenames": fore, "keyname": keyname, "suffix": suffix, "full": full})
    return {
        "arxiv_id": aid,
        "title": title,
        "created": created,
        "categories": cats.split() if cats else [],
        "authors": authors,
    }

def request_oai(params: dict, attempt: int = 0) -> bytes:
    try:
        r = requests.get(OAI, params=params, timeout=120)
        if r.status_code == 503:
            wait = int(r.headers.get("Retry-After", "30"))
            print(f"[oai] 503, sleeping {wait}s", flush=True)
            time.sleep(wait)
            return request_oai(params, attempt + 1)
        r.raise_for_status()
        return r.content
    except requests.RequestException as e:
        if attempt >= 5:
            raise
        wait = min(60, 2 ** attempt * 5)
        print(f"[oai] error {e!r}, retry in {wait}s", flush=True)
        time.sleep(wait)
        return request_oai(params, attempt + 1)

def main():
    seen = load_seen()
    state = load_state()
    if state.get("done"):
        print(f"[oai] already done, {len(seen)} ids in seen")
        return
    token = state.get("token")
    out_f = OUT.open("a", encoding="utf-8")
    seen_f = SEEN.open("a", encoding="utf-8")

    total_records = 0
    kept = 0
    while True:
        if token:
            params = {"verb": "ListRecords", "resumptionToken": token}
        else:
            params = {
                "verb": "ListRecords",
                "metadataPrefix": "arXiv",
                "from": FROM_DATE,
                "until": UNTIL_DATE,
            }
        body = request_oai(params)
        try:
            root = ET.fromstring(body)
        except ET.ParseError as e:
            print(f"[oai] parse error: {e}; first 500 bytes: {body[:500]!r}")
            time.sleep(30)
            continue

        # Check OAI error
        err = root.find("oai:error", NS)
        if err is not None:
            print(f"[oai] OAI error: code={err.get('code')} text={err.text}")
            if err.get("code") in ("badResumptionToken",):
                # token expired; restart from saved checkpoint won't work,
                # so wipe token and start over
                save_state(None)
                token = None
                continue
            break

        lr = root.find("oai:ListRecords", NS)
        if lr is None:
            print("[oai] no ListRecords in response, stopping")
            break
        for rec in lr.findall("oai:record", NS):
            total_records += 1
            parsed = parse_record(rec)
            if parsed is None:
                continue
            aid = parsed["arxiv_id"]
            if aid in seen:
                continue
            # Filter to 2026+ first-submission ids
            if not ID_PREFIX_RE.match(aid):
                continue
            # And require <created> >= FROM_DATE just to be safe
            if parsed["created"] and parsed["created"] < FROM_DATE:
                continue
            out_f.write(json.dumps(parsed, ensure_ascii=False) + "\n")
            seen_f.write(aid + "\n")
            seen.add(aid)
            kept += 1

        out_f.flush()
        seen_f.flush()

        rt = lr.find("oai:resumptionToken", NS)
        token = rt.text.strip() if (rt is not None and rt.text) else None
        save_state(token, done=(token is None))
        cursor = rt.get("cursor") if rt is not None else None
        complete = rt.get("completeListSize") if rt is not None else None
        print(f"[oai] cursor={cursor}/{complete}  seen={total_records} kept={kept}", flush=True)
        if token is None:
            break
        # arXiv OAI asks for ~3s between requests
        time.sleep(3)

    out_f.close()
    seen_f.close()
    print(f"[oai] DONE. total_records={total_records} kept={kept}")

if __name__ == "__main__":
    main()
