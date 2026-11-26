"""tapestry: renders loom's derived state as an offline HTML dashboard.

Two files, both derived and gitignored: `dashboard.html`, a fixed shell, and `state.js`, the data,
which loom rewrites on every change. The open page re-loads state.js through a <script> tag
(browsers block fetch() on file:// pages but allow same-folder scripts), then shows a banner
instead of reloading. No server, no network, no dependencies. Never a source of truth.
"""
from __future__ import annotations

import hashlib
import json

PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Weave Tapestry</title>
<style>
:root {
  --bg: #f7f6f3; --panel: #ffffff; --ink: #1d1c1a; --muted: #6b6862; --line: #e3e0da;
  --accent: #7a4fd6;
  --s-planned: #9a968e; --s-ready: #2f7fd1; --s-progress: #d18a1f; --s-paused: #b07ad9;
  --s-await: #1f9fa6; --s-rework: #d1493f; --s-verified: #3d9a50; --s-integrated: #24693a;
  --s-blocked: #b3261e; --s-cancelled: #b8b4ac;
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --bg: #141413; --panel: #1e1d1b; --ink: #ecebe7; --muted: #9b978f; --line: #34322e; --accent: #a888ef;
}}
:root[data-theme="dark"] { --bg: #141413; --panel: #1e1d1b; --ink: #ecebe7; --muted: #9b978f; --line: #34322e; --accent: #a888ef; }
:root { color-scheme: light dark; }
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--ink); font: 14px/1.45 ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif; }
header { padding: 16px; display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: baseline; border-bottom: 1px solid var(--line); }
header h1 { font-size: 18px; margin: 0; }
header .meta { color: var(--muted); font-size: 12px; }
nav { display: flex; gap: 4px; padding: 8px 16px; overflow-x: auto; border-bottom: 1px solid var(--line); }
nav a { padding: 6px 10px; border-radius: 6px; color: var(--muted); text-decoration: none; white-space: nowrap; }
nav a.on { background: var(--panel); color: var(--ink); box-shadow: 0 0 0 1px var(--line); }
main { padding: 16px; max-width: 1400px; margin: 0 auto; }
.card { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; margin-bottom: 12px; }
.muted { color: var(--muted); }
.pill { display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; color: #fff; }
.bar { height: 8px; border-radius: 4px; background: var(--line); overflow: hidden; display: flex; margin: 8px 0; }
.bar span { display: block; height: 100%; }
.board { display: grid; grid-auto-flow: column; grid-auto-columns: minmax(200px, 1fr); gap: 10px; overflow-x: auto; padding-bottom: 8px; }
.col h3 { font-size: 12px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); margin: 0 0 8px; }
.tk { background: var(--panel); border: 1px solid var(--line); border-left: 4px solid var(--c); border-radius: 8px; padding: 8px 10px; margin-bottom: 8px; }
.tk b { font-size: 12px; }
.tk .t { margin: 2px 0; }
table { width: 100%; border-collapse: collapse; }
th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line); vertical-align: top; }
th { font-size: 12px; color: var(--muted); font-weight: 600; }
.next li { margin: 2px 0; }
code { font: 12px ui-monospace, SFMono-Regular, Menlo, monospace; }
svg text { fill: var(--ink); font: 11px ui-sans-serif, system-ui, sans-serif; }
.graphwrap { overflow: auto; }
.ok { color: var(--s-verified); } .bad { color: var(--s-rework); }
.legend { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; align-items: center; }
:root { --m-blocked: #c62f26; --m-attention: #d18a1f; --m-active: #2f7fd1; --m-done: #2f8a4a; --m-idle: var(--line); }
#toast { position: fixed; right: 16px; bottom: 16px; max-width: min(420px, calc(100vw - 32px)); z-index: 10;
  background: var(--panel); border: 1px solid var(--line); border-left: 4px solid var(--accent); border-radius: 10px;
  padding: 10px 12px; box-shadow: 0 6px 24px rgba(0,0,0,.18); display: none; }
#toast.on { display: block; }
#toast.you { border-left-color: var(--m-blocked); }
#toast ul { margin: 4px 0 8px; padding-left: 18px; max-height: 40vh; overflow: auto; }
#toast button { font: inherit; padding: 4px 10px; border-radius: 6px; border: 1px solid var(--line); background: var(--bg); color: var(--ink); cursor: pointer; }
#toast button.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
.mapctl { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 8px; }
.mapctl input { font: inherit; padding: 4px 8px; border-radius: 6px; border: 1px solid var(--line); background: var(--bg); color: var(--ink); min-width: 180px; }
.mapctl button { font: inherit; padding: 4px 10px; border-radius: 6px; border: 1px solid var(--line); background: var(--bg); color: var(--ink); cursor: pointer; }
.mapwrap { overflow: auto; border-radius: 8px; }
.mapwrap.zoomable { overflow: hidden; height: 70vh; cursor: grab; border: 1px solid var(--line); touch-action: none; }
.mapwrap svg text.sub { fill: var(--muted); font-size: 10.5px; }
.mapwrap svg .elabel { fill: var(--muted); font-size: 10px; }
.mapwrap svg g.dim { opacity: .2; }
@keyframes pulse { 0%,100% { stroke-opacity: 1; } 50% { stroke-opacity: .35; } }
.mapwrap svg rect.active { animation: pulse 1.6s ease-in-out infinite; }
@media (prefers-reduced-motion: reduce) { .mapwrap svg rect.active { animation: none; } }
.swatch { display: inline-block; width: 12px; height: 12px; border-radius: 3px; border: 2px solid var(--c); vertical-align: -2px; margin-right: 4px; }
</style>
</head>
<body>
<header>
  <h1>Weave Tapestry</h1>
  <span class="meta" id="meta"></span>
</header>
<nav id="tabs"></nav>
<main id="view"></main>
<div id="toast" role="status" aria-live="polite"></div>
<script>
let S = null, PENDING = null, TAB = null;
const ORDER = ["PLANNED","READY","IN_PROGRESS","PAUSED","AWAITING_VERIFICATION","REWORK","VERIFIED","INTEGRATED","BLOCKED","CANCELLED"];
const VAR = {PLANNED:"planned",READY:"ready",IN_PROGRESS:"progress",PAUSED:"paused",AWAITING_VERIFICATION:"await",REWORK:"rework",VERIFIED:"verified",INTEGRATED:"integrated",BLOCKED:"blocked",CANCELLED:"cancelled"};
const col = s => `var(--s-${VAR[s]||'planned'})`;
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const pill = s => `<span class="pill" style="background:${col(s)}">${s.replace(/_/g," ").toLowerCase()}</span>`;
let T = [];
const ago = ts => { if(!ts) return "never"; const s=(Date.now()-Date.parse(ts))/1000; return s<90?`${s|0}s ago`:s<5400?`${s/60|0}m ago`:s<172800?`${s/3600|0}h ago`:`${s/86400|0}d ago`; };

const TABS = {
  map() { return mapView(); },
  roadmap() {
    const total = T.length, done = T.filter(t => t.state === "INTEGRATED").length;
    let h = `<div class="card"><b>${done}/${total}</b> Tickets integrated across ${S.features.length} Features
      ${bar(T)}<div class="next"><b>Next</b><ul>${(S.next.length?S.next:["nothing to do"]).map(n=>`<li>${esc(n)}</li>`).join("")}</ul></div></div>`;
    for (const f of S.features) {
      const ts = f.tickets.map(i => S.tickets[i]);
      const blocked = ts.filter(t => t.state === "BLOCKED");
      h += `<div class="card"><b>${esc(f.title)}</b> <span class="muted">${esc(f.slug)} · ${esc(f.branch)}</span>
        ${f.approved ? "" : ' <span class="pill" style="background:var(--s-planned)">plan not approved</span>'}
        ${f.done ? ' <span class="pill" style="background:var(--s-integrated)">ready for PR</span>' : ""}
        ${bar(ts)}
        <table><tr><th>Ticket</th><th>State</th><th>Size</th><th>Risk</th><th>Blocked by</th></tr>
        ${ts.map(t => `<tr><td><code>${t.id}</code> ${esc(t.title)}</td><td>${pill(t.state)}</td><td>${t.size||"?"}</td><td>${t.risk||"?"}</td><td>${t.deps.map(d=>`<code>${d}</code>`).join(" ")||'<span class="muted">none</span>'}</td></tr>`).join("")}
        </table>${blocked.map(t => `<p class="bad">⚠ ${t.id}: ${esc(t.snag)}</p>`).join("")}</div>`;
    }
    return h;
  },
  board() {
    const cols = ORDER.filter(s => s !== "CANCELLED" || T.some(t => t.state === s));
    return `<div class="board">${cols.map(s => `<div class="col"><h3>${s.replace(/_/g," ").toLowerCase()} · ${T.filter(t=>t.state===s).length}</h3>
      ${T.filter(t => t.state === s).map(t => `<div class="tk" style="--c:${col(s)}"><b><code>${t.id}</code></b>
        <div class="t">${esc(t.title)}</div><div class="muted">${t.size||"?"} · ${t.risk||"?"} risk · ${t.tier}
        ${t.attempts ? ` · rework ×${t.attempts}` : ""}${t.claim ? `<br>${t.claim_live ? "⟳" : "✗ stale"} ${esc(t.claim.agent)} · ${ago(t.claim.beat)}` : ""}</div></div>`).join("")}
      </div>`).join("")}</div>`;
  },
  graph() {
    const depth = {}; const get = id => {
      if (depth[id] !== undefined) return depth[id];
      depth[id] = 0; const t = S.tickets[id]; if (!t) return 0;
      depth[id] = t.deps.length ? 1 + Math.max(...t.deps.map(get)) : 0; return depth[id]; };
    T.forEach(t => get(t.id));
    const layers = {}; T.forEach(t => (layers[depth[t.id]] ||= []).push(t));
    const W = 190, H = 46, GX = 70, GY = 18, pos = {};
    let maxRows = 0;
    Object.entries(layers).forEach(([d, ts]) => { ts.sort((a,b)=>a.id.localeCompare(b.id)); maxRows = Math.max(maxRows, ts.length);
      ts.forEach((t, r) => pos[t.id] = {x: 10 + d * (W + GX), y: 10 + r * (H + GY)}); });
    const width = 20 + (Object.keys(layers).length) * (W + GX), height = 20 + maxRows * (H + GY);
    let edges = "", nodes = "";
    T.forEach(t => t.deps.forEach(d => { const a = pos[d], b = pos[t.id]; if (!a || !b) return;
      const crit = S.tickets[d].state !== "INTEGRATED";
      edges += `<path d="M${a.x+W},${a.y+H/2} C${a.x+W+GX/2},${a.y+H/2} ${b.x-GX/2},${b.y+H/2} ${b.x},${b.y+H/2}" fill="none"
        stroke="${crit ? "var(--s-rework)" : "var(--line)"}" stroke-width="${crit?2:1.5}" ${crit?"":'stroke-dasharray="4 3"'}/>`; }));
    T.forEach(t => { const p = pos[t.id];
      nodes += `<g><rect x="${p.x}" y="${p.y}" width="${W}" height="${H}" rx="8" fill="var(--panel)" stroke="${col(t.state)}" stroke-width="2"/>
        <rect x="${p.x}" y="${p.y}" width="6" height="${H}" rx="3" fill="${col(t.state)}"/>
        <text x="${p.x+14}" y="${p.y+18}" font-weight="600">${esc(t.id)} · ${t.state.replace(/_/g," ").toLowerCase()}</text>
        <text x="${p.x+14}" y="${p.y+34}">${esc(t.title.length > 26 ? t.title.slice(0,25) + "…" : t.title)}</text><title>${esc(t.title)}</title></g>`; });
    const legend = ORDER.map(s => pill(s)).join("");
    return `<div class="card"><div class="legend">${legend}</div><p class="muted">Columns are dependency depth: Tickets in the same column can run in parallel.
      Solid red edges are prerequisites not yet integrated (the critical path); dashed edges are satisfied.</p>
      <div class="graphwrap"><svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">${edges}${nodes}</svg></div></div>`;
  },
  agents() {
    const claims = T.filter(t => t.claim);
    return `<div class="card"><b>Claims</b> <span class="muted">· an agent actively holding a Ticket (separate from Ticket state)</span>
      <table><tr><th>Agent</th><th>Ticket</th><th>Role</th><th>Harness</th><th>Last heartbeat</th><th>Checkpoint</th></tr>
      ${claims.map(t => `<tr><td>${t.claim_live?"⟳":"✗ stale"} ${esc(t.claim.agent)}</td><td><code>${t.id}</code> ${pill(t.state)}</td>
        <td>${esc(t.claim.role)}</td><td>${esc(t.claim.harness)}</td><td>${ago(t.claim.beat)}</td><td>${t.last_checkpoint?`<code>${esc(t.last_checkpoint.split("/").pop())}</code>`:'<span class="muted">none</span>'}</td></tr>`).join("") || '<tr><td colspan="6" class="muted">No live agents.</td></tr>'}
      </table></div>
      <div class="card"><b>Recent activity</b><table><tr><th>When</th><th>Agent</th><th>Event</th><th>Ticket</th></tr>
      ${S.events_tail.slice().reverse().slice(0,40).map(e => `<tr><td>${ago(e.ts)}</td><td>${esc(e.agent)}</td><td>${esc(e.ev)}${e.data&&e.data.to?` → ${esc(e.data.to)}`:""}</td><td>${e.ticket?`<code>${esc(e.ticket)}</code>`:""}</td></tr>`).join("")}
      </table></div>`;
  },
  verification() {
    return T.map(t => { const r = t.rounds[t.rounds.length-1] || {}; const m = r.machine;
      return `<div class="card"><b><code>${t.id}</code> ${esc(t.title)}</b> ${pill(t.state)}
        <span class="muted">· round ${r.round||0} · rework ×${t.attempts}${t.tests_by?` · tests by ${esc(t.tests_by)}`:""}</span>
        <table><tr><th>Acceptance criteria</th><th>Verify commands (last run)</th><th>Review</th></tr><tr>
        <td>${t.criteria.map(c => `${c.done?"☑":"☐"} ${esc(c.text)}`).join("<br>") || '<span class="muted">none</span>'}
          ${t.test_contract?"":'<br><span class="bad">no Test contract</span>'}</td>
        <td>${t.verify.map(v => { const c = m && m.checks.find(c => c.cmd === v);
            return `${c ? (c.rc===0?'<span class="ok">✓</span>':'<span class="bad">✗</span>') : '<span class="muted">·</span>'} <code>${esc(v)}</code>`; }).join("<br>")}
          ${m && m.out_of_scope.length ? `<br><span class="bad">outside Owns: ${m.out_of_scope.map(esc).join(", ")}</span>` : ""}
          ${m && m.deleted_tests.length ? `<br><span class="bad">deleted tests: ${m.deleted_tests.map(esc).join(", ")}</span>` : ""}</td>
        <td>${r.review ? `${r.review.verdict==="pass"?'<span class="ok">✓ pass</span>':'<span class="bad">✗ fail</span>'} ${esc(r.review.by)}` : '<span class="muted">pending</span>'}
          ${r.human ? `<br>human: ${r.human.verdict==="pass"?'<span class="ok">✓</span>':'<span class="bad">✗</span>'}` : (t.risk==="high"?'<br><span class="muted">human review required</span>':"")}</td>
        </tr></table></div>`; }).join("") || '<p class="muted">No Tickets yet.</p>';
  },
};
function bar(ts) { const n = ts.length || 1;
  return `<div class="bar">${ORDER.map(s => { const k = ts.filter(t => t.state === s).length;
    return k ? `<span title="${s}: ${k}" style="width:${100*k/n}%;background:${col(s)}"></span>` : ""; }).join("")}</div>`; }
function show() {
  T = Object.values(S.tickets);
  if (!TAB) { TAB = (location.hash.slice(1) in TABS) ? location.hash.slice(1) : (S.default_tab in TABS ? S.default_tab : "roadmap");
    try { history.replaceState(null, "", "#" + TAB); } catch {} }
  document.getElementById('meta').textContent =
    `${S.harness} · ${S.tier} dispatch · ${S.autonomy} · concurrency ${S.concurrency} · data from ${new Date(S.generated).toLocaleTimeString()}`;
  document.getElementById('tabs').innerHTML = Object.keys(TABS).map(k =>
    `<a href="#${k}" class="${k===TAB?"on":""}">${k[0].toUpperCase()+k.slice(1)}</a>`).join("");
  const y = window.scrollY;
  document.getElementById('view').innerHTML = TABS[TAB]();
  if (TAB === "map") wireMap();
  window.scrollTo(0, y);
}
window.addEventListener('hashchange', () => { const h = location.hash.slice(1); if (h in TABS) { TAB = h; show(); } });

/* ---------- the Map ---------- */
const RANK = {BLOCKED: 5, REWORK: 4, AWAITING_VERIFICATION: 4, PAUSED: 4, IN_PROGRESS: 3, VERIFIED: 3, READY: 2, PLANNED: 2, INTEGRATED: 1};
function overlay(c) {
  const ts = c.tickets.map(i => S.tickets[i]).filter(Boolean);
  if (!ts.length) return {c: "var(--m-idle)", cls: "", label: "no Tickets"};
  const top = ts.reduce((a, t) => (RANK[t.state]||0) > (RANK[a.state]||0) ? t : a, ts[0]).state;
  if (top === "BLOCKED") return {c: "var(--m-blocked)", cls: "", label: "blocked"};
  if (RANK[top] === 4) return {c: "var(--m-attention)", cls: "", label: "needs attention"};
  if (RANK[top] === 3) return {c: "var(--m-active)", cls: top === "IN_PROGRESS" ? "active" : "", label: "in flight"};
  if (RANK[top] === 2) return {c: "var(--m-active)", cls: "", dash: true, label: "planned"};
  return {c: "var(--m-done)", cls: "", label: "all integrated"};
}
const active = c => c.tickets.filter(i => S.tickets[i] && !["INTEGRATED","CANCELLED"].includes(S.tickets[i].state)).length;
let VIEW = null, QUERY = "";
function mapLayout(M) {
  const names = M.components.map(c => c.name), out = {}, indeg = {};
  names.forEach(n => { out[n] = []; indeg[n] = 0; });
  M.edges.forEach(e => { if (out[e.from] && e.from !== e.to) { out[e.from].push(e.to); indeg[e.to]++; } });
  const depth = {}, seen = new Set();
  const visit = (n, d, path) => { if (path.has(n)) return; depth[n] = Math.max(depth[n] ?? 0, d);
    if (seen.has(n) && depth[n] > d) return; seen.add(n); path.add(n); out[n].forEach(m => visit(m, d + 1, path)); path.delete(n); };
  names.filter(n => !indeg[n]).forEach(n => visit(n, 0, new Set()));
  names.forEach(n => { if (depth[n] === undefined) visit(n, 0, new Set()); });
  const layers = {}; names.forEach(n => (layers[depth[n]] ||= []).push(n));
  const W = 210, H = 58, GX = 90, GY = 26, pos = {}; let rows = 0;
  Object.entries(layers).forEach(([d, ns]) => { rows = Math.max(rows, ns.length);
    ns.forEach((n, r) => pos[n] = {x: 20 + d * (W + GX), y: 20 + r * (H + GY)}); });
  return {pos, W, H, GX, width: 40 + Object.keys(layers).length * (W + GX) - GX, height: 40 + rows * (H + GY) - GY};
}
function mapView() {
  const M = S.map;
  if (!M) return `<div class="card"><b>No Map yet.</b><p class="muted">Run <code>/weave-status</code> in your agent to draw one.
    It reads the repo once (one sub-agent pass) and writes <code>.orchestrator/MAP.md</code>, which is committed so every later Session reuses it.</p></div>`;
  const L = mapLayout(M), big = M.components.length > 12;
  let edges = "", nodes = "";
  M.edges.forEach(e => { const a = L.pos[e.from], b = L.pos[e.to]; if (!a || !b) return;
    const x1 = a.x + L.W, y1 = a.y + L.H/2, x2 = b.x, y2 = b.y + L.H/2;
    const back = x2 <= x1, d = back ? `M${a.x+L.W/2},${a.y+L.H} C${a.x+L.W/2},${a.y+L.H+40} ${b.x+L.W/2},${b.y+L.H+40} ${b.x+L.W/2},${b.y+L.H}`
      : `M${x1},${y1} C${x1+L.GX/2},${y1} ${x2-L.GX/2},${y2} ${x2-6},${y2}`;
    edges += `<g data-e="${esc(e.from)}|${esc(e.to)}"><path d="${d}" fill="none" stroke="var(--muted)" stroke-width="1.4" marker-end="url(#arrow)"/>
      ${e.label ? `<text class="elabel" x="${back ? (a.x+b.x+L.W)/2 : (x1+x2)/2}" y="${back ? Math.max(a.y,b.y)+L.H+36 : (y1+y2)/2 - 5}" text-anchor="middle">${esc(e.label)}</text>` : ""}</g>`; });
  M.components.forEach(c => { const p = L.pos[c.name], o = overlay(c);
    const tl = c.tickets.map(i => `${i} ${(S.tickets[i]||{}).state||""}`).join("\n");
    nodes += `<g data-n="${esc(c.name)}"><rect class="${o.cls}" x="${p.x}" y="${p.y}" width="${L.W}" height="${L.H}" rx="9" fill="var(--panel)"
        stroke="${o.c}" stroke-width="${o.c === "var(--m-idle)" ? 1.5 : 2.5}" ${o.dash ? 'stroke-dasharray="5 4"' : ""}/>
      <text x="${p.x+12}" y="${p.y+22}" font-weight="600">${esc(c.name.length > 26 ? c.name.slice(0,25) + "…" : c.name)}${active(c) ? ` · ${active(c)} active` : ""}</text>
      <text class="sub" x="${p.x+12}" y="${p.y+40}">${esc(c.purpose.length > 32 ? c.purpose.slice(0,31) + "…" : c.purpose)}</text>
      <title>${esc(c.name)}: ${esc(c.purpose)}\n${c.paths.map(esc).join(", ")} · ${c.files} files\n${o.label}${tl ? "\n" + esc(tl) : ""}</title></g>`; });
  const sw = (c, l) => `<span><span class="swatch" style="--c:${c}"></span>${l}</span>`;
  const d = M.drift || {};
  return `${d.stale ? `<div class="card bad">Map is stale: ${esc(d.reason)}. Run <code>/weave-status</code> to refresh it.</div>` : ""}
    <div class="card"><div class="legend">${sw("var(--m-active)","in progress (pulses)")} ${sw("var(--m-attention)","rework / awaiting verification")}
      ${sw("var(--m-blocked)","blocked")} ${sw("var(--m-done)","all integrated")} ${sw("var(--m-idle)","no Tickets")}</div>
    <p class="muted">${M.components.length} Components · ${M.edges.length} edges · drawn at <code>${esc(M.commit || "?")}</code> · detail ${esc(M.detail)}
      ${M.unmapped ? ` · ${M.unmapped} files unmapped` : ""} · hover a Component for its paths and Tickets.</p>
    ${big ? `<div class="mapctl"><input id="mapq" type="search" placeholder="Find a Component…" value="${esc(QUERY)}">
      <button data-z="1.25">+</button><button data-z="0.8">−</button><button data-z="fit">Fit</button></div>` : ""}
    <div class="mapwrap${big ? " zoomable" : ""}" id="mapwrap"><svg id="mapsvg" width="${big ? "100%" : L.width}" height="${big ? "100%" : L.height}" ${big ? "" : 'style="max-width:100%;height:auto"'} viewBox="0 0 ${L.width} ${L.height}">
      <defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M0,0 L10,5 L0,10 z" fill="var(--muted)"/></marker></defs>${edges}${nodes}</svg></div></div>`;
}
function wireMap() {
  const svg = document.getElementById('mapsvg'), wrap = document.getElementById('mapwrap');
  if (!svg || !wrap.classList.contains('zoomable')) return;
  const base = svg.viewBox.baseVal, full = {x: base.x, y: base.y, w: base.width, h: base.height};
  VIEW ||= {...full};
  const apply = () => svg.setAttribute('viewBox', `${VIEW.x} ${VIEW.y} ${VIEW.w} ${VIEW.h}`);
  const zoom = (k, cx = .5, cy = .5) => { const nw = VIEW.w / k, nh = VIEW.h / k;
    VIEW = {x: VIEW.x + (VIEW.w - nw) * cx, y: VIEW.y + (VIEW.h - nh) * cy, w: nw, h: nh}; apply(); };
  apply();
  document.querySelectorAll('.mapctl button').forEach(b => b.onclick = () => {
    if (b.dataset.z === "fit") { VIEW = {...full}; apply(); } else zoom(+b.dataset.z); });
  wrap.addEventListener('wheel', ev => { ev.preventDefault(); const r = wrap.getBoundingClientRect();
    zoom(ev.deltaY < 0 ? 1.15 : 1/1.15, (ev.clientX - r.left) / r.width, (ev.clientY - r.top) / r.height); }, {passive: false});
  let drag = null;
  wrap.addEventListener('pointerdown', ev => { drag = {x: ev.clientX, y: ev.clientY, v: {...VIEW}}; wrap.setPointerCapture(ev.pointerId); });
  wrap.addEventListener('pointermove', ev => { if (!drag) return; const r = wrap.getBoundingClientRect();
    VIEW = {...drag.v, x: drag.v.x - (ev.clientX - drag.x) * drag.v.w / r.width, y: drag.v.y - (ev.clientY - drag.y) * drag.v.h / r.height}; apply(); });
  wrap.addEventListener('pointerup', () => drag = null);
  const q = document.getElementById('mapq');
  const filter = () => { QUERY = q.value; const s = QUERY.trim().toLowerCase();
    svg.querySelectorAll('g[data-n]').forEach(g => g.classList.toggle('dim', !!s && !g.dataset.n.toLowerCase().includes(s)));
    svg.querySelectorAll('g[data-e]').forEach(g => g.classList.toggle('dim', !!s && !g.dataset.e.toLowerCase().includes(s))); };
  q.oninput = filter; filter();
}

/* ---------- live updates: poll state.js, announce, apply on request ---------- */
function changes(a, b) {
  const out = [];
  for (const [id, t] of Object.entries(b.tickets)) {
    const o = a.tickets[id];
    if (!o) out.push({text: `${id} added (${t.state.toLowerCase()})`, you: false});
    else if (o.state !== t.state) out.push({text: `${id} → ${t.state.replace(/_/g," ")}`, you: t.state === "BLOCKED"});
  }
  for (const id of Object.keys(a.tickets)) if (!b.tickets[id]) out.push({text: `${id} removed`, you: false});
  const human = n => n.startsWith("human:");
  b.next.filter(human).filter(n => !a.next.includes(n)).forEach(n => out.push({text: n.replace(/^human:\s*/, "needs you: "), you: true}));
  const mk = m => m ? JSON.stringify([m.components.map(c => [c.name, c.paths]), m.edges, m.commit]) : "";
  if (mk(a.map) !== mk(b.map)) out.push({text: b.map ? "Map redrawn" : "Map removed", you: false});
  if (!!(a.map && a.map.drift.stale) !== !!(b.map && b.map.drift.stale) && b.map && b.map.drift.stale) out.push({text: "Map is stale", you: false});
  return out;
}
function toast() {
  const el = document.getElementById('toast');
  if (!PENDING) { el.className = ""; document.title = "Weave Tapestry"; return; }
  const ch = changes(S, PENDING), you = ch.some(c => c.you);
  document.title = `(${ch.length}) Weave Tapestry`;
  el.className = "on" + (you ? " you" : "");
  el.innerHTML = `<b>${ch.length} update${ch.length === 1 ? "" : "s"}</b><ul>${ch.slice(0, 12).map(c => `<li>${c.you ? "⚠ " : ""}${esc(c.text)}</li>`).join("")}
    ${ch.length > 12 ? `<li class="muted">…and ${ch.length - 12} more</li>` : ""}</ul>
    <button class="primary" id="t-show">Show</button> <button id="t-later">Later</button>`;
  document.getElementById('t-show').onclick = () => { S = PENDING; PENDING = null; toast(); show(); };
  document.getElementById('t-later').onclick = () => { el.className = ""; };
}
window.weaveState = function (next) {
  if (!S) { S = next; show(); return; }
  const base = PENDING || S;
  if (next.version === base.version) return;
  if (changes(S, next).length === 0 && !PENDING) { S = next; show(); return; }  // heartbeats etc.: apply quietly
  PENDING = next; toast();
};
function poll() {
  const tag = document.createElement('script');
  tag.src = 'state.js?t=' + Date.now();
  tag.onload = tag.onerror = () => tag.remove();
  document.head.appendChild(tag);
}
window.addEventListener('load', () => {
  if (!S) document.getElementById('view').innerHTML = '<p class="muted">Waiting for state.js… run any <code>loom</code> command to write it.</p>';
  setInterval(poll, 1000 * Math.max(5, (S && S.check_seconds) || 30));
});
</script>
<script src="state.js"></script>
</body>
</html>
"""


def render_shell() -> str:
    return PAGE


def render_state(state: dict) -> str:
    """state.js: one call to weaveState(...). `version` ignores the timestamp, so idle rebuilds announce nothing."""
    body = {k: v for k, v in state.items() if k not in ("generated", "dashboard")}
    version = hashlib.sha1(json.dumps(body, sort_keys=True).encode()).hexdigest()[:12]
    data = json.dumps(dict(state, version=version)).replace("</", "<\\/")
    return f"weaveState({data});\n"


def render(state: dict) -> str:
    """Single-file page with the data inlined (for tests and one-off exports)."""
    return PAGE.replace('<script src="state.js"></script>', f"<script>{render_state(state)}</script>")
