"""
Build a single-file HTML page that browses every rule-detected mis-cite
in the audit (post-version-reconciliation, post-spurious-rule-filter).

For each pair we render:
  - the disagreement (arxiv_name vs s2_name) front-and-centre,
  - both full author lists for context, with the focused name in red and
    any alignment-leak appearance of the other side's name in yellow,
  - direct links to the arXiv abs page and the S2 paper page.

This is a read-only browse view. There are no human-verdict buttons —
those live on `lb_review.html` for the 1000-pair LB sample. Use the
filter and search controls at the top to scope the view.

Output: examples/all_mis_cites.html
"""
from __future__ import annotations
import csv, html, json, sys
from pathlib import Path
from collections import Counter, defaultdict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import (RESULTS_T1_VERSIONED, SUBCLASSED, ARXIV, S2_T1, EXAMPLES)
from analyze import different_person as dp
from classify.spurious_rules import is_spurious

DESK_REJECT_SUBCLASSES = {
    "family_disagree", "given_substitution",
    "given_truncated", "given_extended", "given_typo",
    "family_compound_split",
}
dp.INCLUDED = DESK_REJECT_SUBCLASSES; dp.TIER = 2

OUT = EXAMPLES / "all_mis_cites.html"

PAGE_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>S2 audit — all detected mis-cites (__N__ pairs)</title>
<style>
  :root {
    color-scheme: light dark;
    --bg: #fafafa; --fg: #111; --muted: #666; --card: #fff;
    --border: #e0e0e0; --accent: #0a66c2; --self: #c00; --self-bg: rgba(220,50,50,0.18);
    --hit: rgba(255, 230, 0, 0.4);
  }
  @media (prefers-color-scheme: dark) {
    :root { --bg: #181818; --fg: #eee; --muted: #999; --card: #222;
            --border: #333; --accent: #6aa6e3; --self: #ff7e7e; --self-bg: rgba(220,50,50,0.25); }
  }
  * { box-sizing: border-box; }
  body { font: 14px/1.45 -apple-system, "Helvetica Neue", Arial, sans-serif;
         margin: 0; padding: 0; background: var(--bg); color: var(--fg); }
  header { position: sticky; top: 0; z-index: 5; padding: 12px 18px;
           background: var(--card); border-bottom: 1px solid var(--border);
           display: flex; gap: 14px; flex-wrap: wrap; align-items: center; }
  header h1 { font-size: 16px; margin: 0; }
  header .stats { font-size: 12px; color: var(--muted); }
  header .controls { margin-left: auto; display: flex; gap: 8px; flex-wrap: wrap; }
  header select, header input, header button {
    font: inherit; padding: 4px 10px; border: 1px solid var(--border);
    border-radius: 6px; background: var(--bg); color: var(--fg); cursor: pointer; }
  main { padding: 14px 18px 80px; max-width: 1100px; margin: 0 auto; }
  .card { background: var(--card); border: 1px solid var(--border);
          border-radius: 8px; padding: 12px 14px; margin-bottom: 12px; }
  .row-head { display: flex; gap: 10px; align-items: baseline; flex-wrap: wrap; }
  .row-head .num { color: var(--muted); font-variant-numeric: tabular-nums; min-width: 5ch; }
  .row-head .aid { font-family: ui-monospace, Menlo, monospace; }
  .row-head .sub { font-size: 12px; color: var(--muted); padding: 1px 6px;
                   border: 1px solid var(--border); border-radius: 4px; }
  .pair { margin: 6px 0; font-size: 14.5px; padding: 6px 10px;
          background: var(--bg); border: 1px solid var(--border);
          border-radius: 4px; }
  .pair .a { font-weight: 600; }
  .pair .arrow { color: var(--muted); margin: 0 6px; }
  .pair .s { font-weight: 600; }
  .pair .sub-tag { font-size: 11px; color: var(--muted);
                   border: 1px solid var(--border); border-radius: 3px;
                   padding: 0 5px; margin-left: 8px; }
  .n-pairs { font-size: 12px; color: var(--muted); padding: 1px 6px;
             border: 1px solid var(--border); border-radius: 4px;
             background: var(--bg); }
  .lists { display: grid; grid-template-columns: 1fr 1fr; gap: 12px;
           margin: 8px 0; font-size: 12.5px; color: var(--muted); }
  .lists .label { font-weight: 600; color: var(--fg); }
  .lists .list-content { white-space: pre-wrap; word-break: break-word;
                         max-height: 6em; overflow-y: auto;
                         padding: 6px 8px; background: var(--bg);
                         border: 1px solid var(--border); border-radius: 4px; }
  .lists .author-self { background: var(--self-bg); color: var(--self);
                        font-weight: 700; padding: 0 1px; border-radius: 2px; }
  .lists .author-hit  { background: var(--hit); padding: 0 1px; border-radius: 2px; }
  .links { font-size: 12px; }
  .links a { color: var(--accent); margin-right: 14px; text-decoration: none; }
  .links a:hover { text-decoration: underline; }
  .pager { text-align: center; padding: 14px; color: var(--muted); }
  .pager button { font: inherit; padding: 6px 14px; margin: 0 4px;
                  border: 1px solid var(--border); border-radius: 6px;
                  background: var(--card); color: var(--fg); cursor: pointer; }
  .pager button[disabled] { opacity: 0.4; cursor: default; }
</style>
</head>
<body>
<header>
  <h1>S2 audit — detected mis-cites</h1>
  <div class="stats">
    showing <strong id="ct-shown">0</strong> /
    <strong id="ct-papers">0</strong> papers
    (<strong id="ct-pct">0%</strong> of __TOTAL_PAPERS__ audited papers,
    <strong id="ct-pairs">0</strong> mismatched author pairs)
  </div>
  <div class="controls">
    <select id="subclass">
      <option value="all">all subclasses</option>
    </select>
    <input id="search" placeholder="search names…" size="22">
    <select id="pagesize">
      <option value="100">100/page</option>
      <option value="200" selected>200/page</option>
      <option value="500">500/page</option>
      <option value="9999">all (slow)</option>
    </select>
  </div>
</header>
<main>
  <div id="rows"></div>
  <div class="pager" id="pager"></div>
</main>
<script>
// Papers, each with its array of mismatch pairs.
const PAPERS = __DATA__;
const SUBCLASSES = [...new Set(PAPERS.flatMap(p => p.pairs.map(x => x.subclass)))].sort();
let page = 0;

function escapeHtml(s) {
  return (s || "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"})[c]);
}
function reEscape(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }
function highlightAuthors(text, selfName, otherName) {
  return highlightMany(text, [selfName], [otherName]);
}

// Highlight every name in `selfNames` red, then every name in `otherNames`
// yellow (skipping spans that already have a class to avoid double-wrap).
// Names are sorted by length descending so longer matches are tried first.
function highlightMany(text, selfNames, otherNames) {
  let out = escapeHtml(text);
  const dedupSorted = arr => [...new Set(arr.filter(Boolean))]
                              .sort((a, b) => b.length - a.length);
  for (const name of dedupSorted(selfNames)) {
    const re = new RegExp("(" + reEscape(escapeHtml(name)) + ")(?![^<]*</span>)", "gi");
    out = out.replace(re, '<span class="author-self">$1</span>');
  }
  for (const name of dedupSorted(otherNames)) {
    const re = new RegExp("(" + reEscape(escapeHtml(name)) + ")(?![^<]*</span>)", "gi");
    out = out.replace(re, '<span class="author-hit">$1</span>');
  }
  return out;
}

function applyFilters() {
  const sc = document.getElementById("subclass").value;
  const q = document.getElementById("search").value.trim().toLowerCase();
  return PAPERS.filter(p => {
    // a paper is kept if at least one of its mismatch pairs matches the
    // current subclass filter and the search query
    const pairs = p.pairs.filter(x =>
        (sc === "all" || x.subclass === sc) &&
        (!q || (x.arxiv_name + " " + x.s2_name + " " + p.title).toLowerCase().includes(q))
    );
    if (pairs.length === 0) return false;
    p._pairs_filtered = pairs;
    return true;
  });
}

const TOTAL_PAPERS = __TOTAL_PAPERS_JS__;
function render() {
  const filtered = applyFilters();
  const pageSize = parseInt(document.getElementById("pagesize").value);
  const start = page * pageSize;
  const slice = filtered.slice(start, start + pageSize);
  const totalPairs = filtered.reduce((acc, p) => acc + p._pairs_filtered.length, 0);
  const pct = (filtered.length / TOTAL_PAPERS) * 100;
  document.getElementById("ct-papers").textContent = filtered.length.toLocaleString();
  document.getElementById("ct-pairs").textContent = totalPairs.toLocaleString();
  document.getElementById("ct-pct").textContent = pct.toFixed(2) + "%";
  document.getElementById("ct-shown").textContent =
    filtered.length === 0 ? "0" : `${start + 1}–${Math.min(start + pageSize, filtered.length)}`;

  const rowsEl = document.getElementById("rows");
  rowsEl.innerHTML = "";
  for (const p of slice) {
    const card = document.createElement("div");
    card.className = "card";

    // Combine all "self" names (arxiv_name and s2_name from each pair)
    // so the highlighter colours every mismatched author across the
    // full lists, not just one pair.
    const selfArxivNames = p._pairs_filtered.map(x => x.arxiv_name);
    const selfS2Names    = p._pairs_filtered.map(x => x.s2_name);

    const head = document.createElement("div");
    head.className = "row-head";
    const subSet = [...new Set(p._pairs_filtered.map(x => x.subclass))];
    head.innerHTML = `<span class="num">#${p.idx}</span>
      <span class="aid">${p.arxiv_id}</span>
      <span class="n-pairs">${p._pairs_filtered.length} mismatch${p._pairs_filtered.length>1?"es":""}</span>
      ${subSet.map(s => `<span class="sub">${s}</span>`).join(" ")}
      <span style="color:var(--muted);font-size:12px">${escapeHtml(p.title)}</span>`;
    card.appendChild(head);

    for (const x of p._pairs_filtered) {
      const pair = document.createElement("div");
      pair.className = "pair";
      pair.innerHTML = `<span class="a">arXiv:</span> <code>${escapeHtml(x.arxiv_name)}</code>
        <span class="arrow">→</span>
        <span class="s">S2:</span> <code>${escapeHtml(x.s2_name)}</code>
        <span class="sub-tag">${x.subclass}</span>`;
      card.appendChild(pair);
    }

    const lists = document.createElement("div");
    lists.className = "lists";
    lists.innerHTML = `
      <div><span class="label">arXiv full authors (${p.arxiv_full.length}):</span>
        <div class="list-content">${highlightMany(p.arxiv_full.join(" | "), selfArxivNames, selfS2Names)}</div></div>
      <div><span class="label">S2 full authors (${p.s2_full.length}):</span>
        <div class="list-content">${highlightMany(p.s2_full.join(" | "), selfS2Names, selfArxivNames)}</div></div>`;
    card.appendChild(lists);

    const links = document.createElement("div");
    links.className = "links";
    const s2href = p.s2_paper_id
        ? `https://www.semanticscholar.org/paper/${p.s2_paper_id}`
        : `https://api.semanticscholar.org/graph/v1/paper/ARXIV:${p.arxiv_id}`;
    links.innerHTML = `
      <a href="https://arxiv.org/abs/${p.arxiv_id}" target="_blank">arXiv abs ↗</a>
      <a href="${s2href}" target="_blank">S2 paper ↗</a>`;
    card.appendChild(links);
    rowsEl.appendChild(card);
  }
  renderPager(filtered.length, pageSize);
  window.scrollTo({top: 0, behavior: "instant"});
}

function renderPager(total, pageSize) {
  const numPages = Math.max(1, Math.ceil(total / pageSize));
  const pager = document.getElementById("pager");
  pager.innerHTML = "";
  const mk = (label, target, dis) => {
    const b = document.createElement("button");
    b.textContent = label;
    if (dis) b.disabled = true;
    b.onclick = () => { page = target; render(); };
    return b;
  };
  pager.appendChild(mk("« first", 0, page === 0));
  pager.appendChild(mk("‹ prev", Math.max(0, page - 1), page === 0));
  const span = document.createElement("span");
  span.textContent = ` page ${page + 1} / ${numPages} `;
  span.style.padding = "0 10px";
  pager.appendChild(span);
  pager.appendChild(mk("next ›", Math.min(numPages - 1, page + 1), page >= numPages - 1));
  pager.appendChild(mk("last »", numPages - 1, page >= numPages - 1));
}

// init subclass dropdown with counts (papers having >=1 pair in that subclass)
const subSel = document.getElementById("subclass");
const subCounts = {};
for (const p of PAPERS) {
  const ss = new Set(p.pairs.map(x => x.subclass));
  for (const s of ss) subCounts[s] = (subCounts[s] || 0) + 1;
}
for (const sc of SUBCLASSES) {
  const o = document.createElement("option");
  o.value = sc;
  o.textContent = `${sc} (${(subCounts[sc] || 0).toLocaleString()} papers)`;
  subSel.appendChild(o);
}
document.getElementById("subclass").onchange = () => { page = 0; render(); };
document.getElementById("pagesize").onchange = () => { page = 0; render(); };
document.getElementById("search").oninput = () => { page = 0; render(); };
render();
</script>
</body>
</html>
"""

def main():
    arxiv_authors: dict[str, list[str]] = {}
    arxiv_titles: dict[str, str] = {}
    with ARXIV.open() as f:
        for ln in f:
            r = json.loads(ln)
            arxiv_authors[r["arxiv_id"]] = [a.get("full") or "" for a in r.get("authors", [])]
            arxiv_titles[r["arxiv_id"]] = r.get("title", "")
    s2_authors: dict[str, list[str]] = {}
    s2_paper_id: dict[str, str] = {}
    with S2_T1.open() as f:
        for ln in f:
            r = json.loads(ln)
            if r.get("found"):
                s2_authors[r["arxiv_id"]] = [a.get("name") or "" for a in (r.get("authors") or [])]
                if r.get("s2_paper_id"):
                    s2_paper_id[r["arxiv_id"]] = r["s2_paper_id"]

    sub = {}
    with SUBCLASSED.open() as f:
        for ln in f:
            r = json.loads(ln)
            sub[(r["arxiv_id"], r["arxiv_name"], r["s2_name"])] = r["subclass"]

    # Group mismatch pairs by paper
    papers_dict: dict[str, dict] = {}
    n_pairs = 0
    with RESULTS_T1_VERSIONED.open() as f:
        for ln in f:
            r = json.loads(ln)
            paper_pairs = []
            for p in r.get("pairs", []):
                if p.get("label") != "wrong_name": continue
                if p.get("version_drift"): continue
                sc = sub.get((r["arxiv_id"], p["arxiv"], p["s2"]))
                if sc not in DESK_REJECT_SUBCLASSES: continue
                if not dp.is_different_person(p["arxiv"], p["s2"], sc): continue
                if is_spurious(p["arxiv"], p["s2"],
                               arxiv_full=arxiv_authors.get(r["arxiv_id"]),
                               s2_full=s2_authors.get(r["arxiv_id"])):
                    continue
                paper_pairs.append({
                    "subclass": sc,
                    "arxiv_name": p["arxiv"],
                    "s2_name": p["s2"],
                })
            if not paper_pairs: continue
            n_pairs += len(paper_pairs)
            papers_dict[r["arxiv_id"]] = {
                "arxiv_id": r["arxiv_id"],
                "s2_paper_id": s2_paper_id.get(r["arxiv_id"], ""),
                "title": (r.get("title_arxiv") or "")[:160],
                "arxiv_full": arxiv_authors.get(r["arxiv_id"], []),
                "s2_full":    s2_authors.get(r["arxiv_id"], []),
                "pairs": paper_pairs,
            }

    papers_list = sorted(papers_dict.values(), key=lambda p: p["arxiv_id"])
    for i, p in enumerate(papers_list, 1):
        p["idx"] = i

    n_total_papers = sum(1 for _ in ARXIV.open())
    page = (PAGE_TEMPLATE
            .replace("__N__", f"{n_pairs:,}")
            .replace("__TOTAL_PAPERS__", f"{n_total_papers:,}")
            .replace("__TOTAL_PAPERS_JS__", str(n_total_papers)))
    page = page.replace("__DATA__", json.dumps(papers_list, ensure_ascii=False))
    OUT.write_text(page, encoding="utf-8")
    print(f"wrote {OUT}  ({n_pairs:,} pairs across {len(papers_list):,} papers, "
          f"{len(papers_list)/n_total_papers:.4%} of {n_total_papers:,} audited)")

if __name__ == "__main__":
    main()
