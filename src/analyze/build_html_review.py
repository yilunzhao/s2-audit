"""
Build a single-file HTML page for human review of the 1000-row LB
validation sample (`examples/rule_lb_validation.csv`).

Each row is rendered with:
  - the disagreement pair (arxiv_name vs s2_name) front-and-centre,
  - both full author lists for context,
  - direct links to the arXiv abs page and the S2 paper page,
  - the subagent's verdict (real = mis-cite-worthy / spurious = same
    person) plus the reviewer note,
  - a side-by-side "agree / disagree" toggle so the human reviewer can
    confirm or override each call.

The page persists the human reviewer's overrides into the browser's
localStorage so the user can close the tab and resume later, and it
exposes a "download my overrides as JSON" button so the user can hand
their corrections back for re-aggregation.

Output: examples/lb_review.html  (open in a browser)
"""
from __future__ import annotations
import csv, html, json, sys
from pathlib import Path
from collections import Counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from paths import EXAMPLES, S2_T1

CSV = EXAMPLES / "rule_lb_validation.csv"
OUT = EXAMPLES / "lb_review.html"

PAGE_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>S2 audit — desk-reject LB review (1000 pairs)</title>
<style>
  :root {
    color-scheme: light dark;
    --bg: #fafafa; --fg: #111; --muted: #666; --card: #fff;
    --border: #e0e0e0; --accent: #0a66c2;
    --real: #2c7a3e; --spurious: #b03030; --unsure: #b07a00;
    --real-bg: #eaf6ed; --spurious-bg: #fbe9e9; --unsure-bg: #fdf3d9;
  }
  @media (prefers-color-scheme: dark) {
    :root { --bg: #181818; --fg: #eee; --muted: #999; --card: #222;
            --border: #333; --accent: #6aa6e3;
            --real: #7fc18a; --spurious: #e08585; --unsure: #e6c46a;
            --real-bg: #19341f; --spurious-bg: #3a1717; --unsure-bg: #3a3014; }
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
  header button, header select, header input {
    font: inherit; padding: 4px 10px; border: 1px solid var(--border);
    border-radius: 6px; background: var(--bg); color: var(--fg); cursor: pointer; }
  main { padding: 14px 18px 80px; max-width: 1100px; margin: 0 auto; }
  .card { background: var(--card); border: 1px solid var(--border);
          border-radius: 8px; padding: 12px 14px; margin-bottom: 12px; }
  .card.agent-real    { border-left: 4px solid var(--real); }
  .card.agent-spurious{ border-left: 4px solid var(--spurious); }
  .row-head { display: flex; gap: 10px; align-items: baseline; flex-wrap: wrap; }
  .row-head .num { color: var(--muted); font-variant-numeric: tabular-nums; min-width: 3ch; }
  .row-head .aid { font-family: ui-monospace, Menlo, monospace; }
  .row-head .sub { font-size: 12px; color: var(--muted); padding: 1px 6px;
                   border: 1px solid var(--border); border-radius: 4px; }
  .pair { margin: 10px 0; font-size: 15px; }
  .pair .a { font-weight: 600; }
  .pair .arrow { color: var(--muted); margin: 0 6px; }
  .pair .s { font-weight: 600; }
  .agent-verdict { margin: 6px 0; font-size: 13px; }
  .agent-verdict .tag.real     { color: var(--real); }
  .agent-verdict .tag.spurious { color: var(--spurious); }
  .lists { display: grid; grid-template-columns: 1fr 1fr; gap: 12px;
           margin: 8px 0; font-size: 12.5px; color: var(--muted); }
  .lists .label { font-weight: 600; color: var(--fg); }
  .lists .list-content { white-space: pre-wrap; word-break: break-word;
                         max-height: 6em; overflow-y: auto;
                         padding: 6px 8px; background: var(--bg);
                         border: 1px solid var(--border); border-radius: 4px; }
  .lists .author-hit { background: rgba(255, 230, 0, 0.4); padding: 0 1px;
                       border-radius: 2px; }
  .lists .author-self { background: rgba(220, 50, 50, 0.25); color: #c00;
                        font-weight: 700; padding: 0 1px; border-radius: 2px; }
  @media (prefers-color-scheme: dark) {
    .lists .author-self { color: #ff7e7e; }
  }
  .links { font-size: 12px; }
  .links a { color: var(--accent); margin-right: 14px; text-decoration: none; }
  .links a:hover { text-decoration: underline; }
  .actions { display: flex; gap: 6px; margin-top: 8px; }
  .actions button { font: inherit; padding: 5px 12px; border: 1px solid var(--border);
                    border-radius: 6px; background: var(--bg); color: var(--fg);
                    cursor: pointer; }
  .actions button.is-real     { border-color: var(--real);     }
  .actions button.is-spurious { border-color: var(--spurious); }
  .actions button.is-unsure   { border-color: var(--unsure);   }
  .actions button.active.is-real     { background: var(--real-bg);     }
  .actions button.active.is-spurious { background: var(--spurious-bg); }
  .actions button.active.is-unsure   { background: var(--unsure-bg);   }
  .actions .agent-original { color: var(--muted); font-size: 12px;
                             margin-left: auto; align-self: center; }
  .agreed { opacity: 0.55; }
  .agreed .pair { font-style: italic; }
</style>
</head>
<body>
<header>
  <h1>S2 audit — desk-reject LB review (1000 pairs)</h1>
  <div class="stats">
    Agent flagged <strong>__N_FN__</strong> / 1000 as spurious (FN ≈ 14.4 %).
    Your overrides — agree: <span id="ct-agree">0</span>,
    disagree: <span id="ct-disagree">0</span>,
    unsure: <span id="ct-unsure">0</span>.
  </div>
  <div class="controls">
    <select id="filter">
      <option value="all">show all</option>
      <option value="real">show agent-real only</option>
      <option value="spurious">show agent-spurious only</option>
      <option value="unreviewed">show un-overridden</option>
      <option value="overridden">show only overrides</option>
    </select>
    <select id="subclass">
      <option value="all">all subclasses</option>
    </select>
    <input id="search" placeholder="search names…" size="20">
    <button id="export">download overrides JSON</button>
    <button id="reset">reset overrides</button>
  </div>
</header>
<main id="rows"></main>
<script>
const DATA = __DATA__;
const SUBCLASSES = [...new Set(DATA.map(r => r.subclass))].sort();
const STORAGE_KEY = "s2_lb_review_overrides_v1";

function loadOverrides() {
  try { return JSON.parse(localStorage.getItem(STORAGE_KEY)) || {}; }
  catch { return {}; }
}
function saveOverrides(o) { localStorage.setItem(STORAGE_KEY, JSON.stringify(o)); }
let overrides = loadOverrides();

function render() {
  const main = document.getElementById("rows");
  main.innerHTML = "";
  const filt = document.getElementById("filter").value;
  const sc = document.getElementById("subclass").value;
  const q = document.getElementById("search").value.trim().toLowerCase();
  let nAgree = 0, nDisagree = 0, nUnsure = 0;
  for (const r of DATA) {
    const ov = overrides[r.row];
    if (ov === "real")     nAgree++;
    else if (ov === "spurious") nDisagree++;
    else if (ov === "unsure")   nUnsure++;
  }
  document.getElementById("ct-agree").textContent = nAgree;
  document.getElementById("ct-disagree").textContent = nDisagree;
  document.getElementById("ct-unsure").textContent = nUnsure;

  for (const r of DATA) {
    const agentSpurious = (r.agent_verdict === "spurious");
    if (filt === "real" && agentSpurious) continue;
    if (filt === "spurious" && !agentSpurious) continue;
    if (filt === "unreviewed" && overrides[r.row]) continue;
    if (filt === "overridden" && !overrides[r.row]) continue;
    if (sc !== "all" && r.subclass !== sc) continue;
    if (q && !(r.arxiv_name + " " + r.s2_name + " " + r.title).toLowerCase().includes(q)) continue;

    const ov = overrides[r.row];
    const agreed = (ov === "real" && !agentSpurious) || (ov === "spurious" && agentSpurious);

    const card = document.createElement("div");
    card.className = "card agent-" + (agentSpurious ? "spurious" : "real")
                     + (agreed ? " agreed" : "");

    const head = document.createElement("div");
    head.className = "row-head";
    head.innerHTML = `<span class="num">#${r.row}</span>
      <span class="aid">${r.arxiv_id}</span>
      <span class="sub">${r.subclass}</span>
      <span style="color:var(--muted);font-size:12px">${escapeHtml(r.title)}</span>`;
    card.appendChild(head);

    const pair = document.createElement("div");
    pair.className = "pair";
    pair.innerHTML = `<span class="a">arXiv:</span> <code>${escapeHtml(r.arxiv_name)}</code>
      <span class="arrow">→</span>
      <span class="s">S2:</span> <code>${escapeHtml(r.s2_name)}</code>`;
    card.appendChild(pair);

    if (r.agent_verdict) {
      const av = document.createElement("div");
      av.className = "agent-verdict";
      av.innerHTML = `agent says: <span class="tag ${r.agent_verdict}">${r.agent_verdict.toUpperCase()}</span>`
        + (r.agent_note ? ` <span style="color:var(--muted)">— ${escapeHtml(r.agent_note)}</span>` : "");
      card.appendChild(av);
    }

    const lists = document.createElement("div");
    lists.className = "lists";
    lists.innerHTML = `
      <div><span class="label">arXiv full authors (${r.arxiv_full.length}):</span>
        <div class="list-content">${highlightAuthors(r.arxiv_full.join(" | "), r.arxiv_name, r.s2_name)}</div></div>
      <div><span class="label">S2 full authors (${r.s2_full.length}):</span>
        <div class="list-content">${highlightAuthors(r.s2_full.join(" | "), r.s2_name, r.arxiv_name)}</div></div>
    `;
    card.appendChild(lists);

    const links = document.createElement("div");
    links.className = "links";
    const s2href = r.s2_paper_id
        ? `https://www.semanticscholar.org/paper/${r.s2_paper_id}`
        : `https://api.semanticscholar.org/graph/v1/paper/ARXIV:${r.arxiv_id}`;
    links.innerHTML = `
      <a href="https://arxiv.org/abs/${r.arxiv_id}" target="_blank">arXiv abs ↗</a>
      <a href="${s2href}" target="_blank">S2 paper ↗</a>`;
    card.appendChild(links);

    const actions = document.createElement("div");
    actions.className = "actions";
    const make = (label, cls, val) => {
      const b = document.createElement("button");
      b.textContent = label;
      b.className = cls + (overrides[r.row] === val ? " active" : "");
      b.onclick = () => {
        if (overrides[r.row] === val) delete overrides[r.row];
        else overrides[r.row] = val;
        saveOverrides(overrides);
        render();
      };
      return b;
    };
    actions.appendChild(make("✓ real (mis-cite)", "is-real", "real"));
    actions.appendChild(make("× spurious (same person)", "is-spurious", "spurious"));
    actions.appendChild(make("? unsure", "is-unsure", "unsure"));

    const ag = document.createElement("span");
    ag.className = "agent-original";
    ag.textContent = "agent: " + (r.agent_verdict || "real");
    actions.appendChild(ag);

    card.appendChild(actions);
    main.appendChild(card);
  }
}

function escapeHtml(s) {
  return (s || "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"})[c]);
}
function reEscape(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }

// Highlight two names inside an author list:
//   - selfName  (the focused pair's name on THIS side) -> red, bold
//   - otherName (the focused pair's name on the other side) -> yellow
//     (so the reviewer can quickly tell whether the "other" name is in
//      this list at all, which is the signature of an alignment artefact)
function highlightAuthors(text, selfName, otherName) {
  let out = escapeHtml(text);
  if (selfName) {
    const re = new RegExp("(" + reEscape(escapeHtml(selfName)) + ")", "gi");
    out = out.replace(re, '<span class="author-self">$1</span>');
  }
  if (otherName && otherName !== selfName) {
    // avoid breaking the already-inserted <span> tags: match outside tags
    const re = new RegExp("(" + reEscape(escapeHtml(otherName)) + ")(?![^<]*</span>)", "gi");
    out = out.replace(re, '<span class="author-hit">$1</span>');
  }
  return out;
}

document.getElementById("export").onclick = () => {
  const blob = new Blob([JSON.stringify(overrides, null, 2)],
                       { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "lb_review_overrides.json";
  a.click();
};
document.getElementById("reset").onclick = () => {
  if (!confirm("Clear all your overrides?")) return;
  overrides = {}; saveOverrides(overrides); render();
};
document.getElementById("filter").onchange = render;
document.getElementById("subclass").onchange = render;
document.getElementById("search").oninput = render;

const subSel = document.getElementById("subclass");
for (const sc of SUBCLASSES) {
  const o = document.createElement("option");
  o.value = o.textContent = sc;
  subSel.appendChild(o);
}
render();
</script>
</body>
</html>
"""

def main():
    # arxiv_id -> s2 paperId (for proper /paper/<paperId> URLs)
    s2_paper_id: dict[str, str] = {}
    with S2_T1.open() as f:
        for ln in f:
            r = json.loads(ln)
            if r.get("found") and r.get("s2_paper_id"):
                s2_paper_id[r["arxiv_id"]] = r["s2_paper_id"]

    rows = list(csv.DictReader(CSV.open()))
    data = []
    for r in rows:
        v = (r.get("verdict") or "").strip().lower()
        agent_verdict = "spurious" if v == "spurious" else ("unsure" if v == "unsure" else "real")
        data.append({
            "row": int(r["row"]),
            "arxiv_id": r["arxiv_id"],
            "s2_paper_id": s2_paper_id.get(r["arxiv_id"], ""),
            "subclass": r["subclass"],
            "arxiv_name": r["arxiv_name"],
            "s2_name": r["s2_name"],
            "arxiv_full": (r["arxiv_full_authors"] or "").split(" | "),
            "s2_full": (r["s2_full_authors"] or "").split(" | "),
            "title": r["title"],
            "agent_verdict": agent_verdict,
            "agent_note": r["reviewer_note"],
        })
    data.sort(key=lambda x: x["row"])
    n_fn = sum(1 for d in data if d["agent_verdict"] == "spurious")

    page = (PAGE_TEMPLATE
            .replace("__N_FN__", str(n_fn))
            .replace("__DATA__", json.dumps(data, ensure_ascii=False)))
    OUT.write_text(page, encoding="utf-8")
    print(f"wrote {OUT}  ({len(data)} rows, {n_fn} agent-flagged spurious)")
    print(f"open in browser:  open {OUT}")

if __name__ == "__main__":
    main()
