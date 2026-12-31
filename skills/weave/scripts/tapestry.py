"""tapestry: renders loom's derived state as an offline HTML dashboard.

Two files, both derived and gitignored: `dashboard.html`, a fixed shell, and `state.js`, the data,
which loom rewrites on every change. The open page re-loads state.js through a <script> tag
(browsers block fetch() on file:// pages but allow same-folder scripts), then shows a banner
instead of reloading. No server, no network, no dependencies. Never a source of truth.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import features_view
import settings_page
import textio as T

PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Weave dashboard</title>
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
.standin { color: var(--m-attention, #c98a1b); font-weight: 600; }
.legend { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; align-items: center; }
:root { --m-blocked: #c62f26; --m-attention: #d18a1f; --m-active: #2f7fd1; --m-done: #2f8a4a; --m-idle: var(--muted); --m-planned: #9b6fe0; }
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
.mapwrap svg g.dim, .mapwrap svg g.qdim { opacity: .2; }  /* qdim: the search box's own, so it never undoes a Lens's */
@keyframes pulse { 0%,100% { stroke-opacity: 1; } 50% { stroke-opacity: .35; } }
.mapwrap svg rect.active { animation: pulse 1.6s ease-in-out infinite; }
@media (prefers-reduced-motion: reduce) { .mapwrap svg rect.active { animation: none; } }
.cpanel { margin-top: 12px; border-top: 1px solid var(--line); padding-top: 12px; }
.cpanel h2 { font-size: 16px; margin: 0 0 4px; }
.cpanel h3 { font-size: 13px; margin: 14px 0 6px; color: var(--muted); text-transform: uppercase; letter-spacing: .04em; }
.cpanel ol { padding-left: 20px; margin: 4px 0; }
.aibar { height: 10px; border-radius: 5px; background: var(--line); overflow: hidden; max-width: 320px; }
.aibar span { display: block; height: 100%; background: var(--accent); }
.mapwrap svg g[data-n] { cursor: pointer; }
.mapwrap svg g.sel rect:first-child { stroke-width: 4; }
.lane text { font-size: 11px; }
.lenses { display: flex; gap: 4px; flex-wrap: wrap; margin: 4px 0 8px; }
.lenses button { font: inherit; padding: 4px 12px; border-radius: 999px; border: 1px solid var(--line); background: var(--bg); color: var(--muted); cursor: pointer; }
.lenses button.on { background: var(--accent); border-color: var(--accent); color: #fff; }
.vizwrap svg { max-width: 100%; height: auto; }
.vizwrap.zoomable svg { max-width: none; width: 100%; height: 100%; }
.vizwrap svg text { fill: var(--ink); font-family: ui-sans-serif, system-ui, sans-serif; }
.vizwrap svg g.node text[font-size="9.00"] { font-size: 9px; }  /* the sizes Graphviz laid the label out with */
.vizwrap svg g.node text[font-size="8.00"] { font-size: 8px; fill: var(--muted); }  /* the Type word (ADR-0020) */
.vizwrap:where(:not(.featwrap)) svg g.node path, .vizwrap:where(:not(.featwrap)) svg g.node polygon, .vizwrap:where(:not(.featwrap)) svg g.node ellipse { fill: var(--panel); stroke: var(--muted); stroke-width: 1.5; }
.vizwrap svg g.node polyline { fill: none; stroke: var(--muted); stroke-width: 1.2; }  /* box3d edges, a note's fold */
.vizwrap svg g.svc path, .vizwrap svg g.svc polygon { fill: var(--bg); stroke: #2f8f9a; }
.vizwrap svg g.cluster polygon, .vizwrap svg g.cluster path { fill: none; stroke: var(--muted); stroke-dasharray: 2 4; stroke-width: 1.2; }
.vizwrap svg g.cluster text { fill: var(--muted); font-size: 11px; }
.vizwrap svg g.edge path { stroke: var(--muted); }
.vizwrap svg g.edge polygon { fill: var(--muted); stroke: var(--muted); }
.vizwrap svg g.edge.cited:not(.code) polygon { fill: var(--panel); }  /* hollow: found by a model reading the code (ADR-0017) */
.vizwrap svg g.edge.tag:not(.map):not(.code) path { stroke-dasharray: 4 3; }  /* cites a Decision by id (ADR-0028) */
.vizwrap svg g.edge text { fill: var(--muted); font-size: 9px; }
.vizwrap svg g.together path { stroke: #9b6fe0; stroke-width: 1.6; }
.vizwrap svg g.together text { fill: #9b6fe0; }
.vizwrap svg g.node, .vizwrap svg g.edge { transition: opacity .15s; }
.vizwrap svg g.node { cursor: pointer; }
.vizwrap svg .hide { display: none; }
.vizwrap svg .dim, .vizwrap svg .qdim { opacity: .15; }
.vizwrap svg g.hit-start path, .vizwrap svg g.hit-start polygon { stroke: var(--accent) !important; stroke-width: 4 !important; }
.vizwrap svg g.hit-must path, .vizwrap svg g.hit-must polygon { stroke: var(--m-blocked) !important; stroke-width: 3 !important; }
.vizwrap svg g.hit-should path, .vizwrap svg g.hit-should polygon { stroke: var(--m-attention) !important; stroke-width: 3 !important; }
.vizwrap svg g.hit-fyi path, .vizwrap svg g.hit-fyi polygon { stroke: var(--muted) !important; stroke-width: 2.5 !important; stroke-dasharray: 4 3; }
.vizwrap svg g.sel path, .vizwrap svg g.sel polygon { stroke-width: 4 !important; }
.keyrow { display: flex; flex-wrap: wrap; gap: 4px 14px; align-items: center; font-size: 12px; color: var(--muted); margin: 2px 0; }
.keyrow b { color: var(--ink); font-weight: 600; margin-right: 2px; }
.keyrow svg { vertical-align: middle; }
.imp h4 { margin: 10px 0 4px; font-size: 13px; }
.imp li { margin: 2px 0; }
.imp .why { color: var(--muted); font-size: 12px; }
.badge { display: inline-block; font-size: 10px; padding: 0 6px; border-radius: 999px; border: 1px solid var(--line); color: var(--muted); margin-left: 4px; }
.vizwrap svg g.ntag { cursor: pointer; }
.vizwrap svg g.ntag rect { fill: var(--bg); stroke: #2f8f9a; stroke-width: 1; }
.vizwrap svg g.ntag text { font-size: 8px; fill: var(--ink); }
.vizwrap svg g.ntag.env rect { stroke-dasharray: 2 2; }
.vizwrap svg g.ntag.sel rect { stroke: var(--accent); stroke-width: 2.2; }
.envsel { font: inherit; padding: 3px 8px; border-radius: 6px; border: 1px solid var(--line); background: var(--bg); color: var(--ink); }
/* the Deployment picture (ADR-0020 Stage C): frames are Nodes; the purple outline is only what you selected */
.deploywrap svg g.cluster.dnode path, .deploywrap svg g.cluster.dnode polygon { fill: transparent; pointer-events: all; stroke: var(--muted); stroke-dasharray: none; stroke-width: 1.2; }
.deploywrap svg g.cluster.is-environment path, .deploywrap svg g.cluster.is-environment polygon { stroke-dasharray: 6 3; stroke-width: 1.5; }
.deploywrap svg g.cluster text { fill: var(--ink); font-size: 11px; }
.deploywrap svg g.cluster text[font-size="9.00"], .deploywrap svg g.node text[font-size="9.00"] { font-size: 9px; fill: var(--muted); }
.deploywrap svg g.svc text[font-size="9.00"] { fill: var(--ink); }
.deploywrap svg g.cluster, .deploywrap svg g.node { cursor: pointer; transition: opacity .15s; }
.deploywrap svg g.edge.dependson path { stroke-dasharray: 5 3; }
.vizwrap svg g.lit path, .vizwrap svg g.lit polygon { stroke: var(--accent) !important; stroke-width: 3 !important; }
.deploywrap svg g.node.dim, .deploywrap svg g.edge.dim, .split .vizwrap svg g.node.dim, .split .vizwrap svg g.edge.dim { opacity: .25; }
.split { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 12px; align-items: start; }
@media (max-width: 900px) { .split { grid-template-columns: minmax(0, 1fr); } }
.split .pane { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 10px; min-width: 0; }
.split .pane h3 { font-size: 12px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); margin: 0 0 6px; }
.split .vizwrap { overflow: auto; max-height: 75vh; }
.split .vizwrap svg { max-width: none; height: auto; }  /* drawn at Graphviz's own size: scroll rather than shrink to unreadable */
.featwrap { overflow: auto; max-height: 75vh; max-width: 100%; border: 1px solid var(--line); border-radius: 8px; -webkit-overflow-scrolling: touch; }
.featwrap svg { max-width: none; height: auto; display: block; }
.featwrap svg g.node path, .featwrap svg g.node polygon { fill: var(--panel); stroke-width: 2; }
.featwrap svg g.edge.builds-on path { stroke: var(--ink); stroke-width: 1.6; }
.featwrap svg g.edge.builds-on polygon { fill: var(--ink); stroke: var(--ink); }
.featwrap svg g.edge.shares-code path { stroke: var(--accent); stroke-width: 1.5; stroke-dasharray: 5 3; }
.featwrap svg g.edge.shares-code text { fill: var(--accent); }
@media (max-width: 640px) {
  .featwrap { max-height: 65vh; }
}
.btn { font: inherit; padding: 4px 10px; border-radius: 6px; border: 1px solid var(--line); background: var(--bg); color: var(--ink); cursor: pointer; }
.btn.on { background: var(--accent); border-color: var(--accent); color: #fff; }
.dtree ul { margin: 2px 0; padding-left: 18px; }
.settopic h3 { font-size: 14px; margin: 0 0 6px; }
.settable { overflow-x: auto; }
.settable table { min-width: 560px; table-layout: fixed; }
.settable td:first-child { width: 48%; } .settable td:nth-child(2) { width: 22%; }
.settable td { overflow-wrap: anywhere; }
.settopic summary { cursor: pointer; padding: 6px 0 2px; }
#setq { width: min(420px, 100%); }
@media (max-width: 640px) {  /* one setting under the other, so that nothing is off the screen */
  .settable table { min-width: 0; } .settable tr, .settable td { display: block; }
  .settable tr { border-bottom: 1px solid var(--line); padding: 6px 0; } .settable tr[hidden] { display: none; }
  .settable td { border: 0; padding: 2px 0; } .settable td:first-child, .settable td:nth-child(2) { width: auto; }
}
.welcome { max-width: 900px; font-size: 15px; line-height: 1.55; } .welcome h3 { border-top: 1px solid var(--line); padding-top: 12px; }
.welcome a { color: var(--accent); } .welcome pre { overflow-x: auto; }
.swatch { display: inline-block; width: 12px; height: 12px; border-radius: 3px; border: 2px solid var(--c); vertical-align: -2px; margin-right: 4px; }
</style>
</head>
<body>
<header>
  <h1><span id="proj">weave</span> <span class="muted" style="font-weight:400">· weave dashboard</span></h1>
  <span class="meta" id="meta"></span>
</header>
<nav id="tabs"></nav>
<main id="view"></main>
<div id="toast" role="status" aria-live="polite"></div>
<script>
let S = null, PENDING = null, TAB = null, SEC = "";
const ORDER = ["PLANNED","READY","IN_PROGRESS","PAUSED","AWAITING_VERIFICATION","REWORK","VERIFIED","INTEGRATED","BLOCKED","CANCELLED"];
const VAR = {PLANNED:"planned",READY:"ready",IN_PROGRESS:"progress",PAUSED:"paused",AWAITING_VERIFICATION:"await",REWORK:"rework",VERIFIED:"verified",INTEGRATED:"integrated",BLOCKED:"blocked",CANCELLED:"cancelled"};
const col = s => `var(--s-${VAR[s]||'planned'})`;
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const pill = s => `<span class="pill" style="background:${col(s)}">${s.replace(/_/g," ").toLowerCase()}</span>`;
let T = [];
const PMARK = {planned: ['◇', 'muted', 'Proof planned, not run yet'], passed: ['✓', 'ok', 'Proof passed'], failed: ['✗', 'bad', 'Proof failed']};
const pmark = t => { const m = PMARK[t.proof_mark]; return m ? `<span class="${m[1]}" title="${m[2]}">${m[0]}</span>` : ""; };
const ago = ts => { if(!ts) return "never"; const s=(Date.now()-Date.parse(ts))/1000; return s<90?`${s|0}s ago`:s<5400?`${s/60|0}m ago`:s<172800?`${s/3600|0}h ago`:`${s/86400|0}d ago`; };

let SEL = null, SELNODE = null, SELSVC = null, ENV = "", ENVD = null, SPLIT = false;
const TABS = {
  start() { return S.welcome ? `<div class="card welcome">${S.welcome}</div>` : `<div class="card">Run <code>weave help --open</code> to build the Start here page.</div>`; },
  tasks() { return taskCard(S.tasks || [], (S.repo_tasks || []).length ? "The group of repos' own" : "Task list") + (S.repo_tasks || []).map(r => taskCard(r.tasks, r.name)).join("")
    + `<p class="muted">Only you close a task of yours, in a terminal of your own. An agent's closes when its Ticket is merged. <code>/weave tasks</code> goes through yours and the shared ones to see what an agent could do.</p>`; },
  map() {
    const fv = S.features_view;
    if (LENS === "features" && fv && fv.has_features) return featuresView();
    return (S.map && S.lenses && VIZ_OK ? lensView() : mapView()) + (S.map ? componentPanel() : "");
  },
  deploy() { return deployView(); },
  flows() { return flowsView(); },
  roadmap() {
    const total = T.length, done = T.filter(t => t.state === "INTEGRATED").length;
    let h = total ? `<div class="card"><b>${done}/${total}</b> Tickets integrated across ${S.features.length} Features
      ${bar(T)}<div class="next"><b>Next</b><ul>${(S.next.length?S.next:["nothing to do"]).map(n=>`<li>${esc(n)}</li>`).join("")}</ul></div></div>`
      : (S.next.length ? `<div class="card next"><b>Next</b><ul>${S.next.map(n=>`<li>${esc(n)}</li>`).join("")}</ul></div>` : "");
    for (const f of S.features.flatMap(f => f.changes || [f])) {
      const ts = f.tickets.map(i => S.tickets[i]);
      const blocked = ts.filter(t => t.state === "BLOCKED");
      h += `<div class="card"><b>${esc(f.title)}</b> <span class="muted">${esc(f.slug)} · ${esc(f.branch)}${(f.repos || []).length ? " in " + f.repos.map(esc).join(", ") : ""}</span>
        ${f.approved ? "" : ' <span class="pill" style="background:var(--s-planned)">plan not approved</span>'}${(f.added || []).length ? ` <span class="pill" style="background:var(--s-planned)">waits for your yes: ${f.added.map(esc).join(", ")}</span>` : ""}
        ${f.done ? ` <span class="pill" style="background:var(--s-integrated)">${f.merged ? "merged" : "ready for PR"}</span>` : ""}
        ${bar(ts)}
        ${f.proof ? `<p class="${f.proof.pass ? "ok" : "bad"}">${f.proof.pass ? "✓" : "✗"} every Proof re-run on ${esc(f.branch)} @ <code>${esc(f.proof.commit)}</code> ${ago(f.proof.at)}</p>` : ""}
        ${f.proof_step ? `<p class="muted">${esc(f.proof_step)}</p>` : ""}
        <table><tr><th>Ticket</th><th>State</th><th>Size</th><th>Risk</th><th>Proof</th><th>Blocked by</th></tr>
        ${ts.map(t => `<tr><td><code>${t.id}</code> ${esc(t.title)}${t.repo ? ` <span class="muted">· ${esc(t.repo)}</span>` : ""}</td><td>${pill(t.state)}</td><td>${t.size||"?"}</td><td>${t.risk||"?"}</td><td>${pmark(t) || '<span class="muted">none</span>'}</td><td>${t.deps.map(d=>`<code>${d}</code>`).join(" ")||'<span class="muted">none</span>'}</td></tr>`).join("")}
        </table>${blocked.map(t => `<p class="bad">⚠ ${t.id}: ${esc((t.snag||"").replace(/^Parked \((\w+)\): (.*?)(?: \(was [A-Z_]+\))?$/s, "waiting for your answer ($1): $2"))}</p>`).join("")}</div>`;
    }
    h = hubPanel() + h;
    const P = S.progress;
    if (P) {
      const k = {}; P.milestones.forEach(m => k[m.status] = (k[m.status] || 0) + 1);
      h += `<div class="card"><b>Progress</b> <span class="muted">· read-only digest of ${P.sources.map(x => `<code>${esc(x)}</code>`).join(", ") || "the repo's docs"} · stamped at <code>${esc(P.commit || "?")}</code></span>
        ${P.drift.stale ? `<p class="bad">Out of date (${esc(P.drift.reason)}). Run <code>/unravel</code> to refresh it.</p>` : ""}
        ${xbar(k, MCOL)}<table><tr><th>Milestone</th><th>Status</th><th>Note</th><th>Source</th></tr>
        ${P.milestones.map(m => `<tr><td>${esc(m.name)}</td><td>${xpill(m.status, MCOL[m.status] || "var(--s-planned)")}</td><td>${esc(m.note)}</td><td><code>${esc(m.source)}</code></td></tr>`).join("")}
        </table>${P.next.length ? `<div class="next"><b>Next, per the docs</b><ul>${P.next.map(n => `<li>${esc(n)}</li>`).join("")}</ul></div>` : ""}</div>`;
    }
    for (const x of EXT()) {
      const live = x.tickets.filter(t => t.bucket !== "done");
      h += `<div class="card"><b>${esc(x.title)}</b> <span class="muted">· External plan · <code>${esc(x.path)}</code> · read-only</span>
        ${x.destination ? `<p class="muted">${esc(x.destination.length > 280 ? x.destination.slice(0, 279) + "…" : x.destination)}</p>` : ""}
        ${xbar(x.counts, BCOL)}<p class="muted">${Object.entries(x.counts).map(([k, v]) => `${v} ${k}`).join(" · ")}</p>${hygList(HYG(x.path))}
        <table><tr><th>Issue</th><th>Status</th><th>Type</th><th>Builds on / blocked by</th></tr>
        ${live.map(t => `<tr><td><code>${esc(t.num)}</code> ${esc(t.title)}${t.taken_over ? ` <span class="muted">→ ${esc(t.taken_over)}</span>` : ""}</td>
          <td>${xpill(t.bucket, BCOL[t.bucket])}${t.bucket === "other" || t.bucket === "in progress" ? `<br><span class="muted">${esc(t.status.length > 90 ? t.status.slice(0, 89) + "…" : t.status)}</span>` : ""}</td>
          <td>${esc(t.type)}</td><td>${t.deps.map(d => `<code>${esc(d.split("#")[1])}</code>`).join(" ") || '<span class="muted">none</span>'}</td></tr>`).join("")}
        </table>${x.counts.done ? `<details><summary class="muted">${x.counts.done} done</summary><ul>${x.tickets.filter(t => t.bucket === "done").map(t => `<li><code>${esc(t.num)}</code> ${esc(t.title)}</li>`).join("")}</ul></details>` : ""}</div>`;
    }
    if (HYG(null).length) h += `<div class="card"><b>Agent docs</b> <span class="muted">· <code>docs/agents/</code> · read-only</span>${hygList(HYG(null))}</div>`;
    if (!T.length && !P && !EXT().length && !S.records) h += `<p class="muted">No plans yet. Plan with <code>/weave &lt;objective&gt;</code>.</p>`;
    return h;
  },
  board() {
    if (!T.length) return externalBoard() || '<p class="muted">No Tickets yet.</p>';
    const cols = ORDER.filter(s => s !== "CANCELLED" || T.some(t => t.state === s));
    return `<div class="board">${cols.map(s => `<div class="col"><h3>${s.replace(/_/g," ").toLowerCase()} · ${T.filter(t=>t.state===s).length}</h3>
      ${T.filter(t => t.state === s).map(t => `<div class="tk" style="--c:${col(s)}"><b><code>${t.id}</code></b> ${pmark(t)}
        <div class="t">${esc(t.title)}</div><div class="muted">${t.size||"?"} · ${t.risk||"?"} risk · ${t.tier}
        ${t.attempts ? ` · rework ×${t.attempts}` : ""}${t.claim ? `<br>${t.claim_live ? "⟳" : "✗ stale"} ${esc(t.claim.agent)} · ${ago(t.claim.beat)}` : ""}${noteLine(t)}</div></div>`).join("")}
      </div>`).join("")}</div>${externalBoard()}`;
  },
  graph() {
    let h = "";
    if (T.length) h += `<div class="card"><b>weave Tickets</b><div class="legend">${ORDER.map(s => pill(s)).join("")}</div>${T.some(t => (t.types || []).length) ? `<div class="keyrow"><b>Type</b>${typeKey()} <span class="muted">· several Types: the code shape with "+infra"</span></div>` : ""}` + depGraph(
      T.map(t => ({id: t.id, label: `${t.id} · ${t.note && t.note.final ? "stopped, not yet checked" : t.state.replace(/_/g," ").toLowerCase()}${t.ready_now ? " · can start" : ""}`, sub: t.title, title: t.title + ((t.types || []).length ? `\nType: ${t.types.join(", ")}` : ""), color: col(t.state), deps: t.deps, done: t.state === "INTEGRATED", critical: t.critical, ready: t.ready_now, types: t.types || []})),
      workNote()) + `</div>`;
    for (const x of EXT()) h += `<div class="card"><b>${esc(x.title)}</b> <span class="muted">· External plan</span><div class="legend">${Object.keys(BCOL).map(k => xpill(k, BCOL[k])).join("")}</div>` + depGraph(
      x.tickets.map(t => ({id: t.id, label: `${t.num} · ${t.bucket}`, sub: t.title, title: `${t.title}\n${t.status}`, color: BCOL[t.bucket], deps: t.deps, done: t.bucket === "done"})),
      "From each issue's Blocked by / Builds on lines. Solid red edges point from issues not yet resolved.") + `</div>`;
    return h || '<p class="muted">No Tickets yet.</p>';
  },
  agents() {
    const live = T.filter(t => t.claim || t.note);
    const M = S.machines || [], down = Object.fromEntries(M.filter(m => !m.ok).map(m => [m.name, m.line]));
    const on = (t, c, n) => { const w = c.machine || (M.find(m => m.sessions.some(x => x.ticket === t.id)) || {}).name; if (!w) return "";
      return esc(w) + (down[w] ? ` <span class="bad" title="${esc(down[w])}">unreachable</span>` : "") + " · "; };
    const strip = !M.length ? "" : `<div class="card"><b>Machines</b> <span class="muted">· where Sessions run; each one's cap is how many at once</span>
      <table><tr><th>Machine</th><th>Now</th><th>Sessions</th><th>Labels</th><th>Screen (computer use)</th></tr>
      ${M.map(m => `<tr><td><b>${esc(m.name)}</b></td><td>${m.ok ? `<span class="ok">${esc(m.line)}</span>` : `<span class="bad">${esc(m.line)}</span>`}</td>
        <td>${m.sessions.length}/${m.cap}${m.sessions.map(x => ` · <code>${esc(x.ticket)}</code> ${esc(x.role)}`).join("")}</td>
        <td>${m.labels.map(esc).join(", ") || '<span class="muted">none</span>'}</td>
        <td>${m.screen ? `held by <code>${esc(m.screen)}</code>` : '<span class="muted">free</span>'}</td></tr>`).join("")}</table></div>`;
    return strip + `<div class="card"><b>Sessions</b> <span class="muted">· who is working on what, and what its note says now (loom records it when the Session finishes)</span>
      <table><tr><th>Agent</th><th>Ticket</th><th>Role</th><th>Where</th><th>Status (from its note)</th><th>Last change</th><th>Checkpoint</th></tr>
      ${live.map(t => { const c = t.claim || {}, n = t.note || {}; return `<tr><td>${t.claim ? (t.claim_live?"⟳":"✗ gone") : "·"} ${esc(c.agent || n.role || "")}</td><td><code>${t.id}</code> ${pill(t.state)}</td>
        <td>${esc(c.role || n.role || "")}</td><td>${on(t, c, n)}${c.route ? esc(HOST[c.route] || c.route) + " · " : ""}${esc(c.harness || "")}${c.model?` · ${esc(c.model)}`:""}${!c.harness && M.length ? esc(((t.ran_on||{})[n.role]||"").split(" · ").slice(1).join(" · ")) : ""}</td>
        <td>${n.status ? esc(n.status) : '<span class="muted">no note yet</span>'}${n.final ? ' <span class="bad">stopped, not yet checked</span>' : ""}</td>
        <td>${ago(n.changed || c.beat)}</td><td>${t.last_checkpoint?`<code>${esc(t.last_checkpoint.split("/").pop())}</code>`:'<span class="muted">none</span>'}</td></tr>`; }).join("") || '<tr><td colspan="7" class="muted">No Sessions working.</td></tr>'}
      </table></div>
      <div class="card"><b>Recent activity</b><table><tr><th>When</th><th>Agent</th><th>Event</th><th>Ticket</th></tr>
      ${S.events_tail.slice().reverse().slice(0,40).map(e => `<tr><td>${ago(e.ts)}</td><td>${esc(e.agent)}</td><td>${esc(e.ev)}${e.data&&e.data.to?` → ${esc(e.data.to)}`:""}</td><td>${e.ticket?`<code>${esc(e.ticket)}</code>`:""}</td></tr>`).join("")}
      </table></div>`;
  },
  verification() {
    return T.map(t => { const r = t.rounds[t.rounds.length-1] || {}; const m = r.machine;
      return `<div class="card"><b><code>${t.id}</code> ${esc(t.title)}</b> ${pill(t.state)}
        <span class="muted">· round ${r.round||0} · rework ×${t.attempts}${t.tests_by?` · tests by ${esc(t.tests_by)}`:""}${(t.ran_on||{}).implementer?` · built on ${esc(t.ran_on.implementer)}`:""}</span>
        <table><tr><th>Acceptance criteria</th><th>Verify commands (last run)</th>${t.proof.length ? `<th>Proof ${pmark(t)}</th>` : ""}<th>Review</th></tr><tr>
        <td>${t.criteria.map(c => `${c.done?"☑":"☐"} ${esc(c.text)}`).join("<br>") || '<span class="muted">none</span>'}
          ${t.test_contract?"":'<br><span class="bad">no Test contract</span>'}</td>
        <td>${t.verify.map(v => { const c = m && m.checks.find(c => c.cmd === v);
            return `${c ? (c.rc===0?'<span class="ok">✓</span>':'<span class="bad">✗</span>') : '<span class="muted">·</span>'} <code>${esc(v)}</code>`; }).join("<br>")}
          ${m && m.out_of_scope.length ? `<br><span class="bad">outside Owns: ${m.out_of_scope.map(esc).join(", ")}</span>` : ""}
          ${m && m.deleted_tests.length ? `<br><span class="bad">deleted tests: ${m.deleted_tests.map(esc).join(", ")}</span>` : ""}
          ${m && (m.proof_touched||[]).length ? `<br><span class="bad">Proof files changed: ${m.proof_touched.map(esc).join(", ")}</span>` : ""}
          ${m && m.can_fail ? `<br>${m.can_fail.pass ? '<span class="ok">✓</span>' : '<span class="bad">✗</span>'} can fail without the implementation` : ""}</td>
        ${t.proof.length ? `<td>${t.proof.map(v => { const c = r.proof && r.proof.checks.find(c => c.cmd === v);
            return `${c ? (c.rc===0?'<span class="ok">✓</span>':'<span class="bad">✗</span>') : '<span class="muted">·</span>'} <code>${esc(v)}</code>${t.proof_existing.includes(v) ? ' <span class="muted">(existing)</span>' : ""}`; }).join("<br>")}
          ${r.proof && r.proof.by ? `<br><span class="muted">by ${esc(r.proof.by)}${(t.ran_on||{}).prover?` (${esc(t.ran_on.prover)})`:""}</span>` : ""}
          ${r.proof && r.proof.can_fail ? `<br>${r.proof.can_fail.pass ? '<span class="ok">✓</span>' : '<span class="bad">✗</span>'} can fail without the implementation` : ""}
          ${r.proof && (r.proof.product_changed||[]).length ? `<br><span class="bad">Prover changed product code: ${r.proof.product_changed.map(esc).join(", ")}</span>` : ""}</td>` : ""}
        <td>${r.review ? `${r.review.verdict==="pass"?'<span class="ok">✓ pass</span>':'<span class="bad">✗ fail</span>'} ${esc(r.review.by)}${(t.ran_on||{}).reviewer?` (${esc(t.ran_on.reviewer)})`:""}` : '<span class="muted">pending</span>'}
          ${r.human ? `<br>human: ${r.human.verdict==="pass"?'<span class="ok">✓</span>':'<span class="bad">✗</span>'}` : (t.risk==="high"?'<br><span class="muted">human review required</span>':(t.sign_off?`<br><span class="muted">sign-off by ${esc(t.sign_off)} required</span>`:""))}</td>
        </tr></table>
        ${(t.skills||[]).length ? `<div class="muted">Skills given: ${t.skills.map(k => `<code>${esc(k.skill)}</code> ${
          k.source.startsWith("stand-in") ? `<span class="standin" title="${esc(k.source)}">stand-in</span>` : esc(k.source.split(" (")[0])}`).join(" · ")}</div>` : ""}</div>`; }).join("") || '<p class="muted">No Tickets yet.</p>';
  },
};
/* v0.24 (ADR-0029): Areas and their Decisions, read-only: the page is static, so a yes goes through loom */
const DCOL = {accepted: "var(--s-integrated)", proposed: "var(--s-ready)", superseded: "var(--s-planned)", retired: "var(--s-planned)"};
TABS.decisions = () => {
  const A = S.areas || [], F = S.decisions || [], W = S.waiting_decisions || [];
  const under = a => { const p = a.path ? a.path + "/" : ""; return F.filter(f => f.file.startsWith(p) && !A.some(b => b !== a && b.path.length > a.path.length && f.file.startsWith(b.path + "/"))); };
  const n = (fs, ...cs) => { const k = fs.filter(f => cs.includes(f.check)).length; return k ? `<span class="bad">${k}</span>` : "0"; };
  const row = e => `<tr><td><code>${esc(e.id)}</code></td><td>${esc(e.title)}</td><td>${xpill(e.open ? "open" : e.status || "no status", DCOL[e.status] || "var(--s-blocked)")}${e.retire ? ` <span class="muted">to be retired: ${esc(e.retire)}</span>` : ""}</td>
    <td>${esc(e.date)}</td><td>${[e.replaces.length ? "replaces " + e.replaces.join(", ") : "", e.by.length ? "replaced by " + e.by.join(", ") : ""].filter(Boolean).map(esc).join("; ")}</td><td><code>${esc(e.at)}</code></td></tr>`;
  return (W.length ? `<div class="card" style="border-left:4px solid var(--s-ready)"><b>${W.length} Decision${W.length > 1 ? "s" : ""} waiting for you.</b> Tell the agent which to accept (it runs <code>weave review decisions --accept &lt;id&gt;…</code>), or set the status in the file yourself.
      <ul>${W.map(d => `<li><code>${esc(d.id)}</code> ${esc(d.title)} <span class="muted">· ${d.retire ? "to be retired: " + esc(d.retire) + " · " : ""}${esc(d.where)}</span></li>`).join("")}</ul></div>` : "")
    + A.map(a => { const fs = under(a), d = a.decisions; return `<div class="card"><h3 style="margin:0">${esc(a.name)} <code>${esc(a.code)}</code> <span class="muted" style="font-weight:400">${esc(a.kind)} · ${esc(a.path ? a.path + "/" : "./")}</span></h3>
      ${a.summary ? `<p class="muted">${esc(a.summary)}</p>` : ""}
      <table><tr><th>Accepted</th><th>Proposed</th><th>Superseded or retired</th><th>Stale tags</th><th>Broken references</th></tr>
      <tr><td>${d.accepted}</td><td>${d.proposed}</td><td>${d.superseded + d.retired}</td><td>${n(fs, "stale tag")}</td><td>${n(fs, "unknown id", "broken link", "not self-contained")}</td></tr></table>
      ${a.entries.length ? `<details data-k="area-${esc(a.path)}"><summary>${a.entries.length} Decision${a.entries.length > 1 ? "s" : ""}</summary><table><tr><th>Id</th><th>Decision</th><th>Status</th><th>Date</th><th></th><th>Where</th></tr>${a.entries.map(row).join("")}</table></details>` : '<p class="muted">No Decisions yet.</p>'}</div>`; }).join("");
};
/* v0.34: every setting, made by settings_page.py; the page only shows it */
TABS.settings = () => S.settings_page;
/* what was typed in its search, and which advanced folds the user opened, kept while the page is drawn again */
let SETQ = "", SETTYPING = false;
const SETOPEN = new Set();
function wireSettings() {
  const q = document.getElementById('setq'); if (!q) return;
  const folds = [...document.querySelectorAll('.settopic details')];
  const filter = () => { const s = SETQ.trim().toLowerCase(); let any = false;
    document.querySelectorAll('.settopic').forEach(card => { let here = false;
      card.querySelectorAll('tr[data-find]').forEach(r => { r.hidden = !r.dataset.find.includes(s); here = here || !r.hidden; });
      card.hidden = !here; any = any || here; });
    folds.forEach((d, i) => d.open = s ? !![...d.querySelectorAll('tr[data-find]')].find(r => !r.hidden) : SETOPEN.has(i));
    document.getElementById('setnone').hidden = any; };
  folds.forEach((d, i) => d.querySelector('summary').addEventListener('click', () => { if (!SETQ.trim()) d.open ? SETOPEN.delete(i) : SETOPEN.add(i); }));
  q.value = SETQ;
  q.oninput = () => { SETQ = q.value; filter(); };
  q.onfocus = () => SETTYPING = true;
  q.onblur = () => { if (q.isConnected) SETTYPING = false; };
  filter();
  if (SETTYPING) q.focus();
}
/* v0.32: everything still to do and whose it is, read from where it is; the page only shows it */
function taskCard(rows, title) {
  const who = {you: ["You", "var(--s-ready)"], both: ["You and an agent", "var(--s-progress)"], agent: ["Agents", "var(--s-planned)"]};
  const part = o => { const rs = rows.filter(r => r.owner === o); return rs.length ? `<tr><th colspan="3">${xpill(who[o][0], who[o][1])} <span class="muted">${rs.length}</span></th></tr>`
    + rs.map(r => `<tr><td><code>${esc(r.id)}</code></td><td>${esc(r.text)}${r.by === "agent" ? ' <span class="muted">· added by an agent</span>' : ""}</td>
      <td>${/^https:\/\//.test(r.now) ? `<a href="${esc(r.now)}">${esc(r.now)}</a>` : esc(r.now)}${r.do ? ` <code>${esc(r.do)}</code>` : ""}</td></tr>`).join("") : ""; };
  return `<div class="card"><b>${esc(title)}</b>${rows.length ? `<table>${Object.keys(who).map(part).join("")}</table>` : ' <span class="muted">· nothing to do</span>'}</div>`;
}
const TAB_ON = k => (k !== "start" || S.welcome) && (k !== "tasks" || S.tasks) && (k !== "decisions" || (S.areas || []).length) && (k !== "settings" || S.settings_page);
const HOST = {native: "sub-agent", sequential: "this Session", manual: "pasted", t3: "T3 Code", orca: "Orca", herdr: "herdr", hermes: "Hermes kanban", acp: "ACP", vscode: "VS Code"};
function noteLine(t) { const n = t.note; return n ? `<br>${n.final ? '<span class="bad">stopped, not yet checked</span>' : esc(n.status || "no note yet")} · ${ago(n.changed)}` : ""; }
const BCOL = {"open": "var(--s-ready)", "in progress": "var(--s-progress)", "done": "var(--s-integrated)", "other": "var(--s-planned)"};
const MCOL = {"done": "var(--s-integrated)", "in progress": "var(--s-progress)", "next": "var(--s-ready)", "later": "var(--s-planned)", "blocked": "var(--s-blocked)"};
const MBUCKET = {"done": "done", "in progress": "in progress", "next": "open", "later": "open", "blocked": "other"};
const xpill = (label, c) => `<span class="pill" style="background:${c}">${esc(label)}</span>`;
const EXT = () => S.external || [];
/* v0.22 (ADR-0027): drift in trackers and agent docs; plan = an External plan's path, or null for docs/agents/ */
const HYG = plan => (S.hygiene || []).filter(f => (f.plan || null) === plan);
const hygList = fs => fs.length ? `<details><summary class="bad">${fs.length} hygiene finding${fs.length > 1 ? "s" : ""}</summary><ul>${fs.map(f =>
  `<li>${esc(f.check)} · <code>${esc(f.file)}${f.line ? ":" + f.line : ""}</code> · ${esc(f.what)}</li>`).join("")}</ul></details>` : "";
function xbar(counts, cols) { const n = Object.values(counts).reduce((a, b) => a + b, 0) || 1;
  return `<div class="bar">${Object.entries(counts).map(([k, v]) => v ? `<span title="${esc(k)}: ${v}" style="width:${100*v/n}%;background:${cols[k]}"></span>` : "").join("")}</div>`; }
function depGraph(items, note) {
  const byId = Object.fromEntries(items.map(i => [i.id, i])), depth = {};
  const get = (id, seen = new Set()) => { if (depth[id] !== undefined) return depth[id]; if (seen.has(id) || !byId[id]) return 0;
    seen.add(id); const ds = byId[id].deps.filter(d => byId[d]); depth[id] = ds.length ? 1 + Math.max(...ds.map(d => get(d, seen))) : 0; return depth[id]; };
  items.forEach(i => get(i.id));
  const layers = {}; items.forEach(i => (layers[depth[i.id]] ||= []).push(i));
  const W = 190, H = 46, GX = 70, GY = 18, pos = {}; let maxRows = 0;
  Object.entries(layers).forEach(([d, is]) => { is.sort((a,b) => a.id.localeCompare(b.id)); maxRows = Math.max(maxRows, is.length);
    is.forEach((i, r) => pos[i.id] = {x: 10 + d * (W + GX), y: 10 + r * (H + GY)}); });
  const width = 20 + Object.keys(layers).length * (W + GX), height = 20 + maxRows * (H + GY);
  let edges = "", nodes = "";
  const hasCrit = items.some(i => i.critical !== undefined);
  items.forEach(i => i.deps.forEach(d => { const a = pos[d], b = pos[i.id]; if (!a || !b) return;
    const open = !byId[d].done, crit = hasCrit ? !!(i.critical && byId[d].critical) : open;
    edges += `<path d="M${a.x+W},${a.y+H/2} C${a.x+W+GX/2},${a.y+H/2} ${b.x-GX/2},${b.y+H/2} ${b.x},${b.y+H/2}" fill="none"
      stroke="${crit ? "var(--s-rework)" : open ? "var(--muted)" : "var(--line)"}" stroke-width="${crit?3:1.5}" stroke-dasharray="${open ? "6 3" : "2 3"}"/>`; }));
  items.forEach(i => { const p = pos[i.id], ty = i.types || [], one = ty.length === 1 ? ty[0] : "code";
    const more = ty.length > 1 ? ty.filter(x => x !== "code").map(x => "+" + x).join(" ") : "";
    nodes += `<g>${typeShape(one, p.x, p.y, W, H, `fill="var(--panel)" stroke="${i.critical ? "var(--s-rework)" : i.color}" stroke-width="${i.critical ? 3 : 2}"`)}
      ${more ? `<text x="${p.x+W-6}" y="${p.y+H-6}" text-anchor="end" font-size="10" fill="var(--muted)">${esc(more)}</text>` : ""}
      <rect x="${p.x}" y="${p.y}" width="6" height="${H}" rx="3" fill="${i.color}"/>
      <text x="${p.x+14}" y="${p.y+18}" font-weight="600">${esc(i.label.length > 28 ? i.label.slice(0,27) + "…" : i.label)}</text>
      <text x="${p.x+14}" y="${p.y+34}">${esc(i.sub.length > 26 ? i.sub.slice(0,25) + "…" : i.sub)}</text><title>${esc(i.title)}</title></g>`; });
  return `<p class="muted">${note}</p><div class="graphwrap"><svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}">${edges}${nodes}</svg></div>`;
}
function externalBoard() {
  const cards = [];
  EXT().forEach(x => x.tickets.forEach(t => cards.push({b: t.bucket, head: `${x.slug} · ${t.num}`, title: t.title,
    sub: [t.type, t.bucket === "done" ? "" : t.status].filter(Boolean).join(" · "), extra: t.taken_over ? `→ ${t.taken_over}` : ""})));
  if (S.progress) S.progress.milestones.forEach(m => cards.push({b: MBUCKET[m.status] || "other", head: `progress · ${m.status}`, title: m.name, sub: m.note, extra: m.source}));
  if (!cards.length) return "";
  return `<h3 class="muted" style="margin:20px 0 8px">External plans and progress <span style="font-weight:400">· read-only, from the repo's own trackers and docs</span></h3>
    <div class="board">${Object.keys(BCOL).map(b => { const cs = cards.filter(c => c.b === b);
      return `<div class="col"><h3>${b} · ${cs.length}</h3>${(b === "done" ? cs.slice(-12) : cs).map(c => `<div class="tk" style="--c:${BCOL[b]}"><b><code>${esc(c.head)}</code></b>
        <div class="t">${esc(c.title)}</div><div class="muted">${esc(c.sub.length > 120 ? c.sub.slice(0, 119) + "…" : c.sub)}${c.extra ? `<br>${esc(c.extra)}` : ""}</div></div>`).join("")}
        ${b === "done" && cs.length > 12 ? `<p class="muted">…and ${cs.length - 12} more (see Roadmap)</p>` : ""}</div>`; }).join("")}</div>`;
}
/* v0.27 (ADR-0035): a group's repos and tasks across them, or the group a repo is part of; read from each repo's record when written */
function seatText(x) { return `${x.area ? "Area " + esc(x.area) + ": " : ""}${esc(x.harness || "a Session")}${x.stopped ? ` <span class="bad">stopped</span>` : ` · active ${ago(x.beat)}`}`; }
/* v0.27 (ADR-0036): the Coordinator, its Leads, and the Tickets under way below each */
function leadTree() {
  const L = S.leads;
  if (!L || !(L.leads.length || L.workers.length)) return "";
  const work = ws => ws.map(w => `<li><code>${esc(w.id)}</code> ${esc(w.title)} ${pill(w.state)} <span class="muted">${[w.role, w.harness, w.model].filter(Boolean).map(esc).join(" · ")}</span></li>`).join("");
  const how = x => x.running ? `<span class="ok">${x.joined ? "at work" : "starting"}</span>${x.route ? " in " + esc(HOST[x.route] || x.route) : ""}`
    : x.gone ? `<span class="bad">${esc(x.gone)}</span>` : x.status === "asked" ? "in a plan, waits for your yes" : x.status === "open" ? "waits for you to open it" : x.status === "done" ? "says its work is done"
    : `<span class="bad">stopped</span>${x.stopped ? " · " + esc(x.stopped) : ""}`;
  const boss = (S.seats || []).find(s => !s.area);
  return `<div class="card"><b>Who is at work</b> <span class="muted">· ${L.on ? `${L.leads.filter(x => x.running).length} of at most ${L.max} Leads` : "Leads are turned off"}</span>
    <ul><li><b>Coordinator</b> · the group of repos <span class="muted">${boss ? seatText(boss) : "nobody now"}</span>
      <ul>${L.leads.map(x => `<li><b>Lead of ${esc(x.place)}</b> · ${how(x)} <span class="muted">${[x.harness, x.model].filter(Boolean).map(esc).join(" · ")}</span>
        ${x.workers.length ? `<ul>${work(x.workers)}</ul>` : ""}</li>`).join("")}${work(L.workers)}</ul></li></ul></div>`;
}
function hubPanel() {
  const R = S.records || [], K = (S.hub_tasks || []), U = S.under, N = S.hub_next || [];
  if (!R.length && !U) return "";
  let h = "";
  if (U) h += `<div class="card">Part of the group of repos <b>${esc(U.name)}</b> <span class="muted">as ${esc(U.as)} · <code>${esc(U.root)}</code> · a group of repos is one folder over several git repos that belong together</span></div>`;
  if (R.length) h += `<div class="card"><b>Group of repos</b> <span class="muted">· one folder over several git repos that belong together · each keeps its own Tickets and map</span>
    <table><tr><th>Repo</th><th>Tickets</th><th>Running</th><th>Managed by</th></tr>${R.map(r => r.missing
      ? `<tr><td><b>${esc(r.name)}</b> <code>${esc(r.path)}</code></td><td colspan="3" class="muted">no record yet</td></tr>`
      : `<tr><td><b>${esc(r.name)}</b> <code>${esc(r.path)}</code>${r.paused ? ' <span class="pill" style="background:var(--s-paused)">paused</span>' : ""}</td>
        <td>${r.counts.INTEGRATED}/${r.tickets} integrated in ${r.features} Feature${r.features === 1 ? "" : "s"}${r.unapproved.length ? `<br><span class="muted">plan not approved: ${r.unapproved.map(esc).join(", ")}</span>` : ""}${(r.added || []).length ? `<br><span class="muted">waits for your yes: ${r.added.map(esc).join(", ")}</span>` : ""}</td>
        <td>${r.running.map(t => `<code>${esc(t.id)}</code> ${esc(t.title)}`).join("<br>") || '<span class="muted">none</span>'}</td>
        <td>${r.seats.map(seatText).join("<br>") || '<span class="muted">nobody now</span>'}</td></tr>`).join("")}</table></div>`;
  h += leadTree();
  for (const t of K.filter(t => !t.closed)) h += `<div class="card"><b>${esc(t.title)}</b> <span class="muted">· task across repos ${esc(t.slug)}</span>
    <table><tr><th>Repo</th><th>Feature</th><th>After</th><th>Now</th></tr>${t.parts.map(p => `<tr><td>${esc(p.repo)}</td><td><code>${esc(p.feature)}</code></td>
      <td>${p.after.map(esc).join(", ") || '<span class="muted">none</span>'}</td><td>${p.done ? '<span class="ok">✓</span> ' : ""}${p.waits.length ? `waits for ${p.waits.map(esc).join(", ")} · ` : ""}${esc(p.words)}</td></tr>`).join("")}</table></div>`;
  if (N.length) h += `<div class="card next"><b>Next${U ? "" : " across the repos"}</b><ul>${N.map(n => `<li>${esc(n)}</li>`).join("")}</ul></div>`;
  return h;
}
/* v0.20 (ADR-0024, ADR-0025): the pause, and each worktree's Compose stack */
function pausedBanner() {
  const p = S.paused, m = S.copy;
  if (m) return `<div class="card" style="border-left:4px solid var(--s-blocked, #c33)"><b>This is a Test copy</b>, last refreshed on ${esc(m.refreshed)}. The Live copy is on ${esc(m.live)}. Work goes on there.</div>`;
  return p ? `<div class="card" style="border-left:4px solid var(--s-paused, #c90)"><b>Paused since ${esc(p.since)}</b>: ${esc(p.reason || "no reason given")}. Running Sessions keep going; no new ones start. <code>/weave-run</code> resumes.</div>` : "";
}
function runtimePanel() {
  const R = S.runtime;
  if (!R) return "";
  if (R.no_docker) return `<div class="card muted">Runtime: Docker not found, so runtime checks are skipped.</div>`;
  const st = R.stacks || [], w = R.warnings || [], v = R.volumes || [];
  if (!st.length && !w.length && !v.length) return "";
  return `<div class="card"><b>Runtime</b>${R.isolate ? "" : ' <span class="muted">(isolation off)</span>'}
    ${st.length ? `<table><tr><th>Worktree</th><th>Compose project</th><th>Services</th><th>Host ports</th><th>Stack</th></tr>${st.map(s => `<tr><td>${esc(s.worktree)}</td><td><code>${esc(s.project)}</code></td><td>${s.services.map(esc).join(", ")}</td><td>${s.ports.join(", ") || "none"}</td><td>${esc(s.status)}</td></tr>`).join("")}</table>` : ""}
    ${w.length ? `<p>Compose can't separate these, so Tickets using them run one at a time:</p><ul>${w.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
    ${v.length ? `<p>Volumes kept by bound Tickets (removed only when you say yes):</p><ul>${v.map(x => `<li><code>${esc(x.project)}</code>: ${x.volumes.map(esc).join(", ")}</li>`).join("")}</ul>` : ""}</div>`;
}
function bar(ts) { const n = ts.length || 1;
  return `<div class="bar">${ORDER.map(s => { const k = ts.filter(t => t.state === s).length;
    return k ? `<span title="${s}: ${k}" style="width:${100*k/n}%;background:${col(s)}"></span>` : ""; }).join("")}</div>`; }
function show() {
  T = Object.values(S.tickets);
  if (!TAB) { const [h, sec] = location.hash.slice(1).split(":");
    TAB = (h in TABS && TAB_ON(h)) ? h : (S.default_tab in TABS ? S.default_tab : "roadmap");
    SEC = TAB === "start" ? (sec || "") : "";
    try { history.replaceState(null, "", "#" + TAB + (SEC ? ":" + SEC : "")); } catch {} }
  document.getElementById('proj').textContent = S.project || "weave";
  document.getElementById('proj').title = S.root || "";
  if (!PENDING) document.title = baseTitle();
  document.getElementById('meta').textContent =
    `last updated ${new Date(S.generated).toLocaleTimeString()} from ${S.harness} · ${S.tier} dispatch · ${S.autonomy} · concurrency ${S.concurrency}`
    + (S.warped ? ` · Token mode: ${S.token_mode || "low"}` : "");
  document.getElementById('tabs').innerHTML = Object.keys(TABS).filter(TAB_ON).map(k =>
    `<a href="#${k}" class="${k===TAB?"on":""}">${k === "map" ? "Weave map" : k === "deploy" ? "Deployment" : k === "start" ? "Start here" : k[0].toUpperCase()+k.slice(1)}</a>`).join("");
  if (LENS === null || LENS === "features" && !(S.features_view && S.features_view.has_features)) LENS = (S.features_view && S.features_view.default_lens) || "deps";
  const y = window.scrollY;
  const prevFeat = document.getElementById('featwrap');
  if (prevFeat) FEAT_SCROLL = {x: prevFeat.scrollLeft || 0, y: prevFeat.scrollTop || 0};
  document.getElementById('view').innerHTML = pausedBanner() + TABS[TAB]() + (TAB === "roadmap" ? runtimePanel() : "");
  if (TAB === "map") {
    if (LENS === "features" && S.features_view && S.features_view.has_features) drawFeatures();
    else if (S.map && S.lenses && VIZ_OK) drawLens();
    else wireMap();
  }
  if (TAB === "map" && SEL) drawInside();
  if (TAB === "deploy") drawDeploy();
  if (TAB === "settings") wireSettings();
  const el = TAB === "start" && SEC ? document.getElementById(SEC) : null;
  if (el) { el.scrollIntoView(); SEC = ""; } else window.scrollTo(0, y);
}
window.addEventListener('hashchange', () => { const [h, sec] = location.hash.slice(1).split(":");
  if (h in TABS) { TAB = h; SEC = h === "start" ? (sec || "") : ""; show(); } });

/* ---------- Lenses: one map, drawn by the vendored Graphviz (ADR-0012) ---------- */
let VIZ = null, VIZ_OK = typeof Viz !== "undefined", LENS = null;
const SVG_CACHE = {};
async function vizSVG(dot) {
  if (SVG_CACHE[dot]) return SVG_CACHE[dot].cloneNode(true);
  VIZ ||= await Viz.instance();
  const el = VIZ.renderSVGElement(dot);
  SVG_CACHE[dot] = el;
  return el.cloneNode(true);
}
function workNote() {
  const w = S.work_order || {critical: [], ready: [], cycle: []};
  if (w.cycle && w.cycle.length) return `<span class="bad">These Tickets wait on each other in a circle, so none can start: ${w.cycle.map(esc).join(" → ")}</span>`;
  return `Read left to right: a Ticket waits for every Ticket that points to it, and Tickets in the same column can run at the same time.
    <b style="color:var(--s-rework)">Thick red</b> is the critical path, the longest chain of unfinished work (${w.critical.length ? w.critical.map(esc).join(" → ") : "none"}).
    Dashed lines are still waiting; dotted lines are done. ${w.ready.length ? `Can start now: ${w.ready.map(esc).join(", ")}.` : ""}`;
}
const LENSES = {features: ["Features", "How the Features relate: what builds on what, and what shares code. Click a Feature to open its page and mark its parts of the code."],
  deps: ["Dependencies", "What uses what: Components, the Outside services they talk to, and how they connect."],
  together: ["Changes together", "Files that usually change in the same commit, from git history. These links can exist even when no code imports the other."],
  impact: ["Impact", "Click a Component to see everything a change to it can reach, and why each one is listed."],
  runs: ["Runs on", "Where each Component runs: the tags under it name its Nodes, from the Deployment and Runs on tables. Pick an environment to dim the Components not deployed there; click a tag to select its Node."]};
const shapeKey = (d, w = 26, h = 16) => `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">${d}</svg>`;
/* Shape shows Type (ADR-0020); colour still means state. Used by every legend and by the Graph's Tickets. */
const TYPE_WORD = {code: "code", infra: "infra: deploys or runs things", data: "data: schema and migrations", doc: "doc: documents", area: "area: Decisions and their output"};
function typeShape(t, x, y, w, h, attrs) {
  if (t === "infra") { const d = Math.min(5, h / 4);
    return `<path d="M${x},${y+d} h${w-d} v${h-d} h${-(w-d)}z" ${attrs}/><path d="M${x},${y+d} l${d},${-d} h${w-d} v${h-d} l${-d},${d} M${x+w-d},${y+d} l${d},${-d}" fill="none" ${attrs.replace(/fill="[^"]*"/, "")}/>`; }
  if (t === "data") { const r = Math.min(4, h / 5);
    return `<path d="M${x},${y+r} a${w/2},${r} 0 0 0 ${w},0 v${h-2*r} a${w/2},${r} 0 0 1 ${-w},0z M${x},${y+r} a${w/2},${r} 0 0 1 ${w},0" ${attrs}/>`; }
  if (t === "doc") { const f = Math.min(6, h / 3);
    return `<path d="M${x},${y} h${w-f} l${f},${f} v${h-f} h${-w}z" ${attrs}/><path d="M${x+w-f},${y} v${f} h${f}" fill="none" ${attrs.replace(/fill="[^"]*"/, "")}/>`; }
  if (t === "area") { const f = Math.min(5, h / 4);
    return `<path d="M${x},${y+f} v${-f} h${w*.4} l${f},${f} h${w*.6-f} v${h-f} h${-w}z" ${attrs}/>`; }
  return `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${Math.min(8, h / 4)}" ${attrs}/>`;
}
const typeKey = () => ["code", "infra", "data", "doc"].concat((S.areas || []).length ? ["area"] : []).map(t => `<span>${shapeKey(typeShape(t, 1, 1, 24, 14, 'fill="var(--panel)" stroke="var(--muted)" stroke-width="1.3"'))} ${TYPE_WORD[t]}</span>`).join("");
function lensKey() {
  const st = 'fill="var(--panel)" stroke="var(--muted)" stroke-width="1.5"';
  const shapes = `<span>${shapeKey(`<rect x="1" y="2" width="24" height="12" rx="4" ${st} stroke-dasharray="3 2"/>`)} planned Component</span>
    <span>${shapeKey(`<rect x="1" y="1" width="24" height="14" rx="3" fill="none" stroke="var(--muted)" stroke-width="1.2" stroke-dasharray="2 3"/>`)} this repo (one frame per repo)</span>
    <span>${shapeKey(`<path d="M3,4 a10,2.5 0 0 0 20,0 v8 a10,2.5 0 0 1 -20,0z M3,4 a10,2.5 0 0 1 20,0" fill="var(--bg)" stroke="#2f8f9a" stroke-width="1.5"/>`)} data store</span>
    <span>${shapeKey(`<polygon points="5,2 21,2 25,8 21,14 5,14 1,8" fill="var(--bg)" stroke="#2f8f9a" stroke-width="1.5"/>`)} Outside service</span>
    <span>${shapeKey(`<polygon points="5,2 21,2 25,8 21,14 5,14 1,8" fill="var(--bg)" stroke="#2f8f9a" stroke-width="1.5" stroke-dasharray="3 2"/>`)} possible (one weak clue)</span>`;
  const lines = `<span>${shapeKey(`<line x1="1" y1="8" x2="25" y2="8" stroke="var(--muted)" stroke-width="1.5"/>`)} uses / calls</span>${(S.areas || []).length ? `<span>${shapeKey(`<line x1="1" y1="8" x2="25" y2="8" stroke="var(--muted)" stroke-width="1.5" stroke-dasharray="4 3"/>`)} cites a Decision</span>` : ""}
    ${(S.lenses.cited || []).some(x => x.status !== "stale") ? `<span>${shapeKey(`<line x1="1" y1="8" x2="19" y2="8" stroke="var(--muted)" stroke-width="1.5"/><polygon points="19,4 25,8 19,12" fill="var(--panel)" stroke="var(--muted)" stroke-width="1.2"/>`)} uses, found by a model reading the code</span>` : ""}
    <span>${shapeKey(`<line x1="1" y1="8" x2="25" y2="8" stroke="#9b6fe0" stroke-width="1.6" stroke-dasharray="1 3"/>`)} usually changes together</span>`;
  const runs = LENS === "runs" ? `<div class="keyrow"><b>Runs on</b>
    <span>${shapeKey(`<rect x="1" y="3" width="24" height="10" rx="3" fill="var(--bg)" stroke="#2f8f9a" stroke-width="1"/>`)} a Node it runs on (click to select it)</span>
    <span>${shapeKey(`<rect x="1" y="2" width="24" height="12" rx="4" ${st} opacity=".2"/>`)} not deployed in the chosen environment</span>
    <span class="muted">No Node is drawn as a box, so every Component stays where it is.</span></div>` : "";
  const imp = LENS === "impact" ? `<div class="keyrow"><b>Impact</b>
    <span>${shapeKey(`<rect x="1" y="2" width="24" height="12" rx="4" fill="var(--panel)" stroke="var(--accent)" stroke-width="3"/>`)} what you picked</span>
    <span>${shapeKey(`<rect x="1" y="2" width="24" height="12" rx="4" fill="var(--panel)" stroke="var(--m-blocked)" stroke-width="3"/>`)} must check</span>
    <span>${shapeKey(`<rect x="1" y="2" width="24" height="12" rx="4" fill="var(--panel)" stroke="var(--m-attention)" stroke-width="3"/>`)} should check</span>
    <span>${shapeKey(`<rect x="1" y="2" width="24" height="12" rx="4" fill="var(--panel)" stroke="var(--muted)" stroke-width="2" stroke-dasharray="3 2"/>`)} for your information</span></div>`
    : `<div class="keyrow"><b>Colour</b> outlines show work in flight: blue in progress or queued, amber needs attention, red blocked, green done.</div>`;
  return `<div class="keyrow"><b>Type</b>${typeKey()}</div><div class="keyrow"><b>Shapes</b>${shapes}</div><div class="keyrow"><b>Lines</b>${lines}</div>${runs}${imp}`;
}
function lensView() {
  const M = S.map, Ls = S.lenses, big = M.components.length + Ls.services.length > 12, d = M.drift || {};
  const found = Ls.services.filter(s => s.status === "found").length;
  const hasF = !!(S.features_view && S.features_view.has_features);
  const lensBtns = Object.entries(LENSES).filter(([k]) => k !== "features" || hasF)
    .map(([k, v]) => `<button data-lens="${k}" class="${k === LENS ? "on" : ""}">${v[0]}</button>`).join("");
  return `${d.stale ? `<div class="card bad">The Weave map is out of date: ${esc(d.reason)}. Run <code>/unravel</code> to refresh it.</div>` : ""}
    <div class="card"><div class="lenses">${lensBtns}</div>
    <p class="muted" style="margin:4px 0 8px">${LENSES[LENS][1]}</p>${lensKey()}${LENS === "runs" ? runsHead() : ""}
    <p class="muted">${M.components.length} Components · ${found} Outside services · ${Ls.code_edges.length} code links · ${Ls.comp_coupling.length} pairs that change together · drawn at <code>${esc(M.commit || "?")}</code>
      ${M.unmapped ? ` · ${M.unmapped} files unmapped` : ""} · hover anything for its evidence; click a Component to open it.</p>
    ${big ? `<div class="mapctl"><input id="mapq" type="search" placeholder="Find a Component…" value="${esc(QUERY)}">
      <button data-z="1.25">+</button><button data-z="0.8">−</button><button data-z="fit">Fit</button></div>` : ""}
    <div class="mapwrap vizwrap${big ? " zoomable" : ""}" id="mapwrap"><p class="muted">Drawing…</p></div>
    <p class="muted" style="font-size:12px">Links found by: ${Object.entries(Ls.methods).map(([k, v]) => `${esc(k)}: ${esc(v)}`).join(" · ")}</p></div>
    ${LENS === "impact" ? impactPanel() : ""}${LENS === "runs" ? nodePanel() : ""}`;
}
/* ---------- the Features view: a box per Feature, and its page (ADR-0045) ---------- */
let FEAT = "", FEAT_SCROLL = null, FEAT_SCROLL_PAGE = false;
const featureNow = () => S.features.find(f => f.slug === FEAT && f.page);
const wlink = u => /^https:\/\//.test(u || "") ? `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(u.replace(/^https:\/\/[^/]+\//, ""))}</a>` : "";
function featuresFallback(fv) {
  const rows = ((fv && fv.features) || []).map(f =>
    `<li><b>${esc(f.title)}</b> <span class="muted">· ${esc(f.state_label)}</span></li>`
  ).join("");
  return `<p class="muted">The map could not be drawn here.</p>${rows ? `<ul>${rows}</ul>` : ""}`;
}
function featuresView() {
  const fv = S.features_view || {features: [], edges: [], by_id: {}, dot: ""};
  const lenses = S.map && S.lenses && VIZ_OK
    ? Object.entries(LENSES).map(([k, v]) => `<button data-lens="${k}" class="${k === LENS ? "on" : ""}">${v[0]}</button>`).join("")
    : `<button data-lens="features" class="on">Features</button><button data-lens="deps">Parts of the code</button>`;
  const linesKey = `<div class="keyrow"><b>Lines</b>
    <span>${shapeKey(`<line x1="1" y1="8" x2="19" y2="8" stroke="var(--ink)" stroke-width="1.6"/><polygon points="19,4 25,8 19,12" fill="var(--ink)"/>`)} builds on</span>
    <span>${shapeKey(`<line x1="1" y1="8" x2="25" y2="8" stroke="var(--accent)" stroke-width="1.5" stroke-dasharray="5 3"/>`)} shares code with</span></div>`;
  const partsCard = FEAT && S.map && S.lenses && VIZ_OK
    ? `<div class="card" id="featparts"><b>Parts of the code for ${esc(FEAT)}</b> <span class="muted">· marked in purple</span>
        <div class="mapwrap vizwrap" id="featpartswrap"><p class="muted">Drawing…</p></div></div>`
    : "";
  const commonNote = (fv.common_files && fv.common_files.length)
    ? `<p class="muted" style="font-size:12px">Shared by many Features (not drawn as lines): ${fv.common_files.map(c => `<code>${esc(c.path)}</code> (${c.count})`).join(", ")}</p>`
    : "";
  const more = fv.shares_left_out || 0;
  const leftOut = more ? `<p class="muted" style="font-size:12px">${more} more pair${more === 1 ? "" : "s"} of Features share${more === 1 ? "s" : ""} code (not drawn, to keep the map readable).</p>` : "";
  return `<div class="card"><div class="lenses">${lenses}</div>
    <p class="muted" style="margin:4px 0 8px">${LENSES.features[1]}</p>${linesKey}
    <p class="muted">${fv.features.length} Feature${fv.features.length === 1 ? "" : "s"} · ${fv.edges.length} link${fv.edges.length === 1 ? "" : "s"} · click a Feature to open its page and mark its parts of the code.</p>${commonNote}${leftOut}
    <div class="mapwrap vizwrap featwrap" id="featwrap"><p class="muted">Drawing…</p></div></div>${featurePage()}${partsCard}`;
}
async function drawFeatures() {
  document.querySelectorAll('.lenses button[data-lens]').forEach(b => b.onclick = () => { LENS = b.dataset.lens; show(); });
  const wrap = document.getElementById('featwrap'), fv = S.features_view;
  if (!wrap || !fv || !fv.dot) return;
  if (!VIZ_OK) { wrap.innerHTML = featuresFallback(fv); return; }
  try {
    const svg = await vizSVG(fv.dot);
    if (!document.body.contains(wrap)) return;
    svg.querySelectorAll('g.node').forEach(g => {
      const info = (fv.by_id || {})[g.id];
      if (!info) return;
      g.dataset.feat = info.slug;
      if (FEAT === info.slug) g.classList.add('sel');
      g.addEventListener('click', ev => {
        ev.stopPropagation();
        FEAT = FEAT === info.slug ? "" : info.slug;
        FEAT_SCROLL_PAGE = !!FEAT;
        show();
      });
    });
    wrap.replaceChildren(svg);
    if (FEAT_SCROLL) {
      wrap.scrollLeft = FEAT_SCROLL.x;
      wrap.scrollTop = FEAT_SCROLL.y;
    }
    if (FEAT_SCROLL_PAGE) {
      FEAT_SCROLL_PAGE = false;
      const pn = document.getElementById('featpage');
      if (pn && FEAT) pn.scrollIntoView({behavior: "smooth", block: "nearest"});
    }
  } catch (e) {
    if (document.body.contains(wrap)) wrap.innerHTML = featuresFallback(fv);
  }
  const pwrap = document.getElementById('featpartswrap');
  if (pwrap && FEAT && S.map && S.lenses && VIZ_OK) {
    try {
      const psvg = await vizSVG(S.lenses.dot);
      if (!document.body.contains(pwrap)) return;
      const names = {}; S.map.components.forEach((c, i) => names["n-c" + (i + 1)] = c.name);
      psvg.querySelectorAll('g.node').forEach(g => { if (names[g.id]) g.dataset.n = names[g.id]; });
      psvg.querySelectorAll('g.edge').forEach(g => { const m = g.id.match(/^[ek]-(\w+)-(\w+)$/);
        if (m) g.dataset.e = `${names["n-" + m[1]] || ""}|${names["n-" + m[2]] || ""}`;
        g.classList.toggle('hide', g.classList.contains('together')); });
      lightFeature(psvg);
      pwrap.replaceChildren(psvg);
    } catch (e) {
      if (document.body.contains(pwrap)) pwrap.innerHTML = '<p class="muted">The map could not be drawn here.</p>';
    }
  }
}
function featurePage() {
  const f = featureNow(); if (!f) return `<div class="card" id="featpage"><p class="muted">Click a Feature box above to see its page.</p></div>`;
  const p = f.page;
  return `<div class="card" id="featpage"><b>${esc(p.title)}</b> <span class="muted">${esc(f.slug)}${(p.joined || []).length ? " · joined to it: " + p.joined.map(esc).join(", ") : ""}</span>
    <p><b>Components</b> ${p.components.map(esc).join(", ") || '<span class="muted">none known yet</span>'}${p.components.length && !p.confirmed ? ' <span class="muted">(suggested; tell /weave if they are right)</span>' : ""}</p>
    <h3>What it does now</h3>${p.now ? mdList(p.now) : `<p class="muted">Nothing yet: no Change of it is merged.</p>`}
    <h3>Changes</h3>${p.changes.length ? `<table><tr><th>Change</th><th>What</th><th>Tickets</th><th>State</th><th>Pull request</th></tr>
    ${p.changes.map(c => `<tr><td><code>${esc(c.key)}</code></td><td>${esc(c.title)}</td><td>${c.tickets.map(i => `<code>${esc(i)}</code>`).join(" ")}</td><td>${esc(c.state)}</td><td>${wlink(c.url) || '<span class="muted">none</span>'}</td></tr>`).join("")}</table>` : `<p class="muted">none yet</p>`}
    ${p.ideas.length ? `<h3>Ideas for later</h3><ul>${p.ideas.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}</div>`;
}
function lightFeature(svg) {
  const f = featureNow();
  const fvItem = ((S.features_view || {}).features || []).find(x => x.slug === FEAT);
  const comps = (f && f.page && f.page.components && f.page.components.length) ? f.page.components : (fvItem ? fvItem.components : []);
  if (!comps.length) return;
  const on = new Set(comps);
  svg.querySelectorAll('g.node').forEach(g => g.classList.add(on.has(g.dataset.n) ? 'lit' : 'dim'));
  svg.querySelectorAll('g.edge').forEach(g => { const [a, b] = (g.dataset.e || "|").split("|"); if (!(on.has(a) && on.has(b))) g.classList.add('dim'); });
}
/* ---------- the Runs on Lens (ADR-0020 Stage B): tags under each Component, an environment filter ---------- */
const DEP = () => (S.lenses && S.lenses.deploy) || {nodes: [], runs_on: [], envs: [], fresh: null};
const NODE = name => DEP().nodes.find(n => n.name === name);
const liveRuns = () => DEP().runs_on.filter(r => !r.stale && NODE(r.node) && !NODE(r.node).stale);
function freshLine(label, x) {
  if (!x) return "";
  const bits = [`${x.read} read by loom`].concat(x.cited ? [`${x.cited} cited from config lines`] : [], x.yours ? [`${x.yours} yours`] : [],
    x.stale ? [`<span class="bad">${x.stale} stale</span>`] : []);
  return `<b>${label}</b> ${x.rows} rows (${bits.join(", ")}) · ${x.behind ? `<span class="bad">${x.behind} to re-read: run <code>weave refresh</code> (free)</span>` : `<span class="ok">up to date</span>`}`;
}
function runsHead() {
  const D = DEP(), F = D.fresh;
  if (!D.nodes.length) return `<p class="muted">No Nodes yet. <code>weave map draw</code> reads them for free from Dockerfiles, compose files, CI deploy jobs and environment variable names; you can also write rows in the Deployment and Runs on tables yourself.</p>`;
  if (ENV && !D.envs.includes(ENV)) ENV = "";
  const pass = F && F.pass && F.pass.files.length ? `<br><span class="muted">${F.pass.files.length} Terraform, Helm or Kubernetes files could add Nodes: one model pass, about ${Math.round(F.pass.tokens / 1000)}k tokens (<code>weave map draw --nodes</code>, ask first).</span>` : "";
  return `<div class="mapctl">${D.envs.length ? `<label class="muted">Environment <select id="envsel" class="envsel"><option value="">every environment</option>${D.envs.map(e => `<option ${e === ENV ? "selected" : ""}>${esc(e)}</option>`).join("")}</select></label>` : `<span class="muted">One environment: the repo names none.</span>`}</div>
    <p class="muted" style="font-size:12px">${freshLine("Deployment", F && F.nodes)}<br>${freshLine("Runs on", F && F.runs_on)}${pass}</p>`;
}
function tagsUnder(svg) {
  const byC = {}; liveRuns().forEach(r => (byC[r.component] ||= []).push(r));
  svg.querySelectorAll('g.node').forEach(g => {
    const n = g.dataset.n; if (!n) return;
    const rs = (byC[n] || []).filter(r => !ENV || NODE(r.node).env === ENV);
    if (ENV) { g.classList.toggle('dim', !rs.length); }
    if (!rs.length) return;
    const bb = g.getBBox(), NS = "http://www.w3.org/2000/svg";
    let x = bb.x, y = bb.y + bb.height + 2;
    rs.slice(0, 6).forEach((r, i) => {
      const nd = NODE(r.node), label = (i === 5 && rs.length > 6) ? `+${rs.length - 5}` : (ENV && r.node.startsWith(ENV + "/") ? r.node.slice(ENV.length + 1) : r.node);
      const w = Math.min(120, 8 + label.length * 4.6);
      if (x > bb.x && x + w > bb.x + bb.width + 10) { x = bb.x; y += 12; }
      const t = document.createElementNS(NS, "g");
      t.setAttribute("class", "ntag" + (nd.is === "environment" ? " env" : "") + (SELNODE === r.node ? " sel" : ""));
      t.dataset.node = r.node;
      t.innerHTML = `<title>${esc(n)} runs on ${esc(r.node)} (${esc(nd.is)}${nd.env ? ", " + esc(nd.env) : ""}): ${esc(r.evidence || "your row")}</title>
        <rect x="${x}" y="${y}" width="${w}" height="10" rx="3"/><text x="${x + 4}" y="${y + 7.5}">${esc(label.length > 26 ? label.slice(0, 25) + "…" : label)}</text>`;
      t.addEventListener('click', ev => { ev.stopPropagation(); SELNODE = SELNODE === r.node ? null : r.node; show();
        const pn = document.getElementById('nodepanel'); if (pn && SELNODE) pn.scrollIntoView({behavior: "smooth", block: "nearest"}); });
      g.appendChild(t); x += w + 3;
    });
  });
  if (ENV) svg.querySelectorAll('g.edge').forEach(g => { const [a, b] = (g.dataset.e || "|").split("|");
    const on = c => liveRuns().some(r => r.component === c && NODE(r.node).env === ENV);
    if (!(on(a) && on(b))) g.classList.add('dim'); });
}
function nodePanel() {
  const D = DEP(); if (!SELNODE) return "";
  const n = NODE(SELNODE); if (!n) { SELNODE = null; return ""; }
  const chain = []; let cur = NODE(n.inside); while (cur && !chain.includes(cur.name)) { chain.push(cur.name); cur = NODE(cur.inside); }
  const on = D.runs_on.filter(r => r.node === n.name), inner = D.nodes.filter(x => x.inside === n.name);
  const who = {read: "read by loom", cited: "cited from a config line", user: "your row"}[n.origin] || n.origin;
  return `<div class="card cpanel" id="nodepanel"><h2>${esc(n.name)} <span class="badge">${esc(n.is)}</span></h2>
    <p class="muted">Node · ${who}${n.stale ? ' · <span class="bad">stale: its line no longer shows it</span>' : ""}${chain.length ? ` · inside ${chain.map(esc).join(" → ")}` : ""}${n.defined_by ? ` · defined by <b>${esc(n.defined_by)}</b>` : ""}</p>
    <p>${n.evidence ? `Evidence: ${cites(n.evidence.replace(/^(stale:\s*)?(read|cited):\s*/i, ""))}` : ""}</p>
    ${(n.ports || []).length ? `<p><b>Ports</b> ${n.ports.map(esc).join(", ")}</p>` : ""}
    ${(n.depends_on || []).length ? `<p><b>Depends on</b> ${n.depends_on.map(esc).join(", ")}</p>` : ""}
    ${n.image ? `<p><b>Image</b> <code>${esc(n.image)}</code></p>` : ""}
    ${inner.length ? `<p><b>Inside it</b> ${inner.map(x => `${esc(x.name)} <span class="muted">(${esc(x.is)})</span>`).join(", ")}</p>` : ""}
    <h3>Runs on it</h3>${on.length ? `<ul>${on.map(r => `<li><b>${esc(r.component)}</b>${r.stale ? ' <span class="bad">stale</span>' : ""} <span class="muted">${cites((r.evidence || "your row").replace(/^(stale:\s*)?(read|cited):\s*/i, ""))}</span></li>`).join("")}</ul>` : `<p class="muted">No Component is recorded as running on it.</p>`}</div>`;
}
/* ---------- the Deployment picture (ADR-0020 Stage C): one environment at a time, beside the map if you like ---------- */
const PIC = () => (DEP().picture || null);
const envName = e => e || "no environment named";
function deployKey() {
  const st = 'fill="var(--panel)" stroke="var(--muted)" stroke-width="1.3"';
  return `<div class="keyrow"><b>Frames</b>
      <span>${shapeKey(`<rect x="1" y="1" width="24" height="14" rx="4" fill="none" stroke="var(--muted)" stroke-width="1.4" stroke-dasharray="4 2"/>`)} the environment</span>
      <span>${shapeKey(`<rect x="1" y="1" width="24" height="14" rx="4" fill="none" stroke="var(--muted)" stroke-width="1.2"/>`)} a Node running inside the frame around it (its kind follows its name)</span>
      <span>${shapeKey(`<path d="M3,4 a10,2.5 0 0 0 20,0 v8 a10,2.5 0 0 1 -20,0z M3,4 a10,2.5 0 0 1 20,0" ${st}/>`)} a store</span>
      <span>${shapeKey(typeShape("infra", 1, 1, 24, 14, st))} a Node with nothing of ours on it</span></div>
    <div class="keyrow"><b>Inside</b>${typeKey()} <span class="muted">· a Component, drawn by its Type, in each Node it runs on</span></div>
    <div class="keyrow"><b>Outside</b><span>${shapeKey(`<rect x="1" y="1" width="24" height="14" fill="var(--bg)" stroke="#2f8f9a" stroke-width="1.2"/><rect x="3" y="3" width="20" height="10" fill="none" stroke="#2f8f9a" stroke-width="1"/>`)} an Outside service: a closed box, outside every environment, showing only what the repo cites (address or region, and the <i>name</i> of the key or the OAuth scope we sign in with, never a value)</span></div>
    <div class="keyrow"><b>Lines</b><span>${shapeKey(`<line x1="1" y1="8" x2="19" y2="8" stroke="var(--muted)" stroke-width="1.5"/><polygon points="19,4 25,8 19,12" fill="var(--muted)"/>`)} from the caller; the label says what it does</span>
      <span>${shapeKey(`<line x1="1" y1="8" x2="25" y2="8" stroke="var(--muted)" stroke-width="1.5" stroke-dasharray="5 3"/>`)} waits for (compose <code>depends_on</code>)</span></div>
    <div class="keyrow"><b>Colour</b> only for state: the purple outline is what you selected and what it is tied to.</div>`;
}
function deployView() {
  if (!S.map) return mapView();
  const D = (S.lenses || {}).deploy;
  if (!D) return `<div class="card"><b>The Deployment picture is turned off.</b><p class="muted"><code>[lenses] deployment = "off"</code> in <code>.orchestrator/config.toml</code> switches off the Deployment and Runs on tables and this tab. Remove it to turn them on.</p></div>`;
  const P = PIC(), F = D.fresh || {};
  if (!P) {
    const pass = F.pass && F.pass.files.length ? `<p>${F.pass.files.length} Terraform, Helm or Kubernetes files could add Nodes: <code>weave map draw --nodes</code> is one model pass, about ${Math.round(F.pass.tokens / 1000)}k tokens (ask first).</p>` : `<p class="muted">For Terraform, Helm or Kubernetes, <code>weave map draw --nodes</code> is the opt-in model pass (it costs tokens, so ask first).</p>`;
    return `<div class="card"><b>No Deployment rows yet</b>, so there is no picture to draw.
      <p>The Deployment table in <code>.orchestrator/weave-map.md</code> is empty. <code>weave map draw</code> (or <code>weave refresh</code>) reads Nodes for free from Dockerfiles, compose files, CI deploy jobs and the environment variable names a platform sets; you can also write rows in the Deployment and Runs on tables yourself.</p>${pass}</div>`;
  }
  if (ENVD === null || !(ENVD in P.pictures)) ENVD = P.default;
  const e = P.envs.find(x => x.env === ENVD) || {nodes: 0, components: 0};
  const sel = `<label class="muted">Environment <select id="envdsel" class="envsel">${P.envs.map(x => `<option value="${esc(x.env)}" ${x.env === ENVD ? "selected" : ""}>${esc(envName(x.env))}</option>`).join("")}</select></label>`;
  const head = `<div class="card"><div class="mapctl">${sel} <button class="btn${SPLIT ? " on" : ""}" id="splitbtn">Beside the Weave map</button></div>
    <p class="muted" style="margin:4px 0 8px">Where things run ${ENVD ? `in <b>${esc(ENVD)}</b>` : "outside any named environment"}: ${e.nodes} Nodes, ${e.components} Components. Frames nest from the environment down to each container or function; click a Component to light the Nodes it runs on, or a Node to light the Components on it.</p>
    ${deployKey()}<p class="muted" style="font-size:12px">${freshLine("Deployment", F.nodes)}<br>${freshLine("Runs on", F.runs_on)}</p></div>`;
  const pic = `<div class="mapwrap vizwrap deploywrap" id="deploywrap"><p class="muted">Drawing…</p></div>`;
  const body = SPLIT ? `<div class="split"><div class="pane"><h3>Weave map</h3><div class="mapwrap vizwrap" id="mapwrap"><p class="muted">Drawing…</p></div></div>
      <div class="pane"><h3>Deployment · ${esc(envName(ENVD))}</h3>${pic}</div></div>` : `<div class="card">${pic}</div>`;
  return head + body + nodePanel() + svcPanel() + runsPanel();
}
function svcPanel() {
  const P = PIC(); if (!SELSVC || !P) return "";
  const f = P.facts[SELSVC] || {}, rows = [];
  [["endpoints", "Address"], ["regions", "Region"], ["keys", "Signs in with (setting name)"], ["scopes", "OAuth scope"]].forEach(([k, l]) =>
    (f[k] || []).forEach(x => rows.push([l, code(x.value), esc(x.component), code(x.cite)])));
  return `<div class="card cpanel" id="svcpanel"><h2>${esc(SELSVC)} <span class="badge">Outside service</span></h2>
    <p class="muted">Only what the repo cites; values are never read.</p>${tbl(["Fact", "What", "Cited by", "Where"], rows) || '<p class="muted">The repo cites no address, region or sign-in for it.</p>'}</div>`;
}
function runsPanel() {
  if (!SEL || SELNODE || SELSVC) return "";
  const P = PIC(); if (!P) return "";
  const here = Object.values(P.pictures[ENVD].ids).filter(v => v.comp === SEL).map(v => v.node);
  const all = liveRuns().filter(r => r.component === SEL);
  return `<div class="card cpanel" id="runspanel"><h2>${esc(SEL)}</h2>
    <p>${here.length ? `<b>Runs on, in ${esc(envName(ENVD))}</b> ${here.map(esc).join(", ")}` : `<span class="muted">Not recorded as running in ${esc(envName(ENVD))}.</span>`}</p>
    ${all.length ? `<ul>${all.map(r => `<li>${esc(r.node)} <span class="muted">${cites((r.evidence || "your row").replace(/^(stale:\s*)?(read|cited):\s*/i, ""))}</span></li>`).join("")}</ul>` : ""}
    <p class="muted"><a href="#map">Open it on the Weave map</a> for its guide and links.</p></div>`;
}
function under(name) {  // a Node and every Node inside it
  const out = new Set([name]); let grew = true;
  while (grew) { grew = false; DEP().nodes.forEach(n => { if (out.has(n.inside) && !out.has(n.name)) { out.add(n.name); grew = true; } }); }
  return out;
}
function deployTree() {  // no Graphviz: the same nesting as a list
  const P = PIC(), ids = Object.values(P.pictures[ENVD].ids), nodes = ids.filter(v => v.node && !v.comp).map(v => v.node);
  const by = Object.fromEntries(DEP().nodes.map(n => [n.name, n]));
  const li = n => `<li><b>${esc(n)}</b> <span class="muted">${esc(by[n].is)}</span>${ids.filter(v => v.comp && v.node === n).map(v => ` · ${esc(v.comp)}`).join("")}
    ${nodes.some(x => by[x].inside === n) ? `<ul>${nodes.filter(x => by[x].inside === n).map(li).join("")}</ul>` : ""}</li>`;
  return `<div class="dtree"><ul>${nodes.filter(n => !nodes.includes(by[n].inside)).map(li).join("")}</ul>
    ${ids.filter(v => v.service).length ? `<p><b>Outside services</b> ${ids.filter(v => v.service).map(v => esc(v.service)).join(", ")}</p>` : ""}</div>`;
}
async function drawDeploy() {
  const P = PIC(); if (!P) return;
  const es = document.getElementById('envdsel'); if (es) es.onchange = () => { ENVD = es.value; SELNODE = null; SELSVC = null; show(); };
  const sb = document.getElementById('splitbtn'); if (sb) sb.onclick = () => { SPLIT = !SPLIT; show(); };
  const wrap = document.getElementById('deploywrap'); if (!wrap) return;
  if (!VIZ_OK) { wrap.innerHTML = deployTree(); return; }
  const pic = P.pictures[ENVD];
  let svg; try { svg = await vizSVG(pic.dot); } catch (e) { wrap.innerHTML = deployTree(); return; }
  if (!document.body.contains(wrap)) return;
  svg.style.height = "auto";  // never larger than Graphviz laid it out
  const lit = new Set(), litNodes = new Set();
  if (SEL) Object.entries(pic.ids).forEach(([k, v]) => { if (v.comp === SEL) { lit.add(k); litNodes.add(v.node); } });
  if (SELNODE) { const u = under(SELNODE); Object.entries(pic.ids).forEach(([k, v]) => { if (v.comp && u.has(v.node)) lit.add(k); }); litNodes.add(SELNODE); }
  const any = SEL || SELNODE || SELSVC;
  const idOf = x => (x || "").trim().replace(/^([pds])(\d+)$/, "$1-$2"), near = new Set();
  const ends = g => ((g.querySelector('title') || {}).textContent || "").split("->").map(idOf);
  svg.querySelectorAll('g.edge').forEach(g => { const [a, b] = ends(g);  // what a lit Component calls stays in view
    if (lit.has(a) || lit.has(b) || (SELSVC && (pic.ids[b] || {}).service === SELSVC)) { near.add(a); near.add(b); } else if (any) g.classList.add('dim'); });
  svg.querySelectorAll('g.node, g.cluster').forEach(g => {
    const v = pic.ids[g.id]; if (!v) return;
    const on = v.comp ? lit.has(g.id) : v.node ? litNodes.has(v.node) : v.service === SELSVC;
    g.classList.toggle('lit', !!on);
    if (any && g.classList.contains('node') && !on && !near.has(g.id) && !(v.node && SELNODE && under(SELNODE).has(v.node))) g.classList.add('dim');
    g.addEventListener('click', ev => { ev.stopPropagation();
      if (v.comp) { SEL = SEL === v.comp ? null : v.comp; SELNODE = null; SELSVC = null; }
      else if (v.node) { SELNODE = SELNODE === v.node ? null : v.node; SEL = null; SELSVC = null; }
      else if (v.service) { SELSVC = SELSVC === v.service ? null : v.service; SEL = null; SELNODE = null; }
      show();
      const pn = document.getElementById(SELNODE ? 'nodepanel' : SELSVC ? 'svcpanel' : 'runspanel'); if (pn && !SPLIT) pn.scrollIntoView({behavior: "smooth", block: "nearest"}); });
  });
  wrap.replaceChildren(svg);
  reveal(wrap, svg);
  if (SPLIT) drawSplitMap();
}
async function drawSplitMap() {  // the Weave map beside it, with the same selection
  const wrap = document.getElementById('mapwrap'), Ls = S.lenses; if (!wrap || !Ls) return;
  let svg; try { svg = await vizSVG(Ls.dot); } catch (e) { wrap.innerHTML = '<p class="muted">The map could not be drawn here.</p>'; return; }
  if (!document.body.contains(wrap)) return;
  svg.id = "mapsvg"; svg.style.height = "auto";
  const names = {}; S.map.components.forEach((c, i) => names["n-c" + (i + 1)] = c.name);
  const on = new Set();
  if (SELNODE) { const u = under(SELNODE); liveRuns().forEach(r => { if (u.has(r.node)) on.add(r.component); }); }
  const svc = SELSVC && Ls.services.find(s => s.name === SELSVC);
  if (svc) svc.uses.forEach(u => on.add(u.component));
  const sids = {}; Ls.services.forEach((s, i) => sids["n-s" + (i + 1)] = s.name);
  const any = SEL || SELNODE || SELSVC;
  svg.querySelectorAll('g.edge').forEach(g => { g.classList.toggle('hide', g.classList.contains('together')); if (any) g.classList.add('dim'); });
  svg.querySelectorAll('g.node').forEach(g => { const n = names[g.id];
    if (!n) { if (sids[g.id] && sids[g.id] === SELSVC) g.classList.add('lit'); else if (any) g.classList.add('dim'); return; }
    g.dataset.n = n;
    if (SEL === n) g.classList.add('sel', 'lit');
    else if (on.has(n)) g.classList.add('lit');
    else if (any) g.classList.add('dim'); });
  svg.querySelectorAll('g.edge').forEach(g => { const m = g.id.match(/^e-(\w+)-(\w+)$/); if (!m) return;  // a link between two lit things stays
    const lt = id => { const x = svg.getElementById ? svg.querySelector(`[id="n-${id}"]`) : null; return x && x.classList.contains('lit'); };
    if (lt(m[1]) && lt(m[2])) g.classList.remove('dim'); });
  wrap.replaceChildren(svg);
  reveal(wrap, svg);
  wireMap();
}
function reveal(wrap, svg) {  // scroll a pane, not the page, to the first lit thing
  const g = svg.querySelector('g.lit'); if (!g || wrap.scrollHeight <= wrap.clientHeight && wrap.scrollWidth <= wrap.clientWidth) return;
  const r = g.getBoundingClientRect(), w = wrap.getBoundingClientRect();
  wrap.scrollLeft += r.left - w.left - w.width / 2 + r.width / 2; wrap.scrollTop += r.top - w.top - w.height / 2 + r.height / 2;
}
async function drawLens() {
  const M = S.map, Ls = S.lenses, wrap = document.getElementById('mapwrap');
  document.querySelectorAll('.lenses button[data-lens]').forEach(b => b.onclick = () => { LENS = b.dataset.lens; show(); });
  const es = document.getElementById('envsel'); if (es) es.onchange = () => { ENV = es.value; show(); };
  let svg;
  try { svg = await vizSVG(Ls.dot); } catch (e) { VIZ_OK = false; show(); return; }
  if (!document.body.contains(wrap)) return;
  svg.id = "mapsvg";
  const names = {}; M.components.forEach((c, i) => names["n-c" + (i + 1)] = c);
  const svcs = {}; Ls.services.forEach((s, i) => svcs["n-s" + (i + 1)] = s);
  const nameOf = id => (names[id] || {}).name || (svcs[id] || {}).name;
  svg.querySelectorAll('g.node').forEach(g => {
    const c = names[g.id];
    if (c) { g.dataset.n = c.name; const o = overlay(c), sh = g.querySelector('path,polygon,ellipse');
      if (sh && o.key !== "idle" && o.key !== "planned") { sh.style.stroke = o.c; sh.style.strokeWidth = "2.5"; if (o.dash) sh.style.strokeDasharray = "5 4"; if (o.cls) sh.classList.add(o.cls); }
      if (SEL === c.name) g.classList.add('sel'); }
    else if (svcs[g.id]) g.dataset.s = svcs[g.id].name;
  });
  svg.querySelectorAll('g.edge').forEach(g => { const m = g.id.match(/^[ek]-(\w+)-(\w+)$/);
    if (m) g.dataset.e = `${nameOf("n-" + m[1])}|${nameOf("n-" + m[2])}`;
    if (LENS === "together") g.classList.toggle('dim', !g.classList.contains('together'));
    else g.classList.toggle('hide', g.classList.contains('together')); });
  if (LENS === "impact" && SEL && Ls.impact[SEL]) {
    const I = Ls.impact[SEL], hit = {}; hit[SEL] = "start";
    ["fyi", "should", "must"].forEach(k => I[k].forEach(it => { if (it.kind === "component" || it.kind === "service") hit[it.name] = k; }));
    svg.querySelectorAll('g.node').forEach(g => { const n = g.dataset.n || g.dataset.s; if (hit[n]) g.classList.add("hit-" + hit[n]); else g.classList.add('dim'); });
    svg.querySelectorAll('g.edge').forEach(g => { const [a, b] = (g.dataset.e || "|").split("|"); if (!(hit[a] && hit[b])) g.classList.add('dim'); });
  }
  wrap.replaceChildren(svg);
  if (LENS === "runs") tagsUnder(svg);
  if (!wrap.classList.contains('zoomable')) { svg.removeAttribute('width'); svg.removeAttribute('height'); }
  else { svg.setAttribute('width', '100%'); svg.setAttribute('height', '100%');
    const vb = svg.viewBox.baseVal; if (vb && vb.width) wrap.style.height = Math.max(320, Math.min(window.innerHeight * 0.75, wrap.clientWidth * vb.height / vb.width + 16)) + "px"; }
  wireMap();
}
function impactPanel() {
  if (!SEL) return `<div class="card" id="impanel"><p class="muted">Pick a Component on the map to see its Impact.</p></div>`;
  const I = S.lenses.impact[SEL]; if (!I) return "";
  const kind = {component: "Component", test: "test", flow: "journey", service: "Outside service", file: "file", node: "Node"};
  const grp = (k, title, note) => `<h4>${title} · ${I[k].length}</h4><p class="muted" style="margin:0 0 4px">${note}</p>` + (I[k].length ? `<ul>${I[k].map(it =>
    `<li><b>${esc(it.name)}</b> <span class="badge">${kind[it.kind] || it.kind}</span><div class="why">${it.why.map(esc).join("; ")}</div></li>`).join("")}</ul>` : `<p class="muted">nothing</p>`);
  return `<div class="card imp" id="impanel"><b>If ${esc(SEL)} changes</b> <span class="muted">· a description of what it reaches, not a verdict · ${I.changed.length} files</span>
    ${grp("must", "Must check", "Uses it directly, tests that cover it, and journeys that pass through it.")}
    ${grp("should", "Should check", "Two or three steps away, or usually changes in the same commit.")}
    ${grp("fyi", "For your information", "Further away, Outside services it talks to, or the Nodes it runs on.")}
    <p class="muted" style="font-size:12px">The same lists, for a Feature's real changes: <code>/weave-run</code> writes them as a Release checklist.</p></div>`;
}
async function drawInside() {
  const el = document.getElementById('vizinside'); if (!el || !VIZ_OK) return;
  const ins = ((S.lenses || {}).inside || {})[SEL]; if (!ins || !ins.edges.length) return;
  try { const svg = await vizSVG(ins.dot); if (document.body.contains(el)) { el.replaceChildren(svg); svg.removeAttribute('width'); svg.removeAttribute('height'); } } catch (e) {}
}
function linksSection(name) {
  const Ls = S.lenses; if (!Ls) return "";
  const out = Ls.code_edges.filter(e => e.from === name), inn = Ls.code_edges.filter(e => e.to === name);
  const svc = Ls.services.filter(s => s.uses.some(u => u.component === name));
  const tog = Ls.comp_coupling.filter(x => x.a === name || x.b === name);
  const ins = (Ls.inside || {})[name];
  const cx = (Ls.cited || []).filter(x => x.status !== "stale" && (x.from === name || x.to === name));
  let h = `<h3>Links found in the code</h3>`;
  h += `<p>${out.length ? `<b>Uses</b> ${out.map(e => `${esc(e.to)} <span class="muted">(${e.count} imports)</span>`).join(", ")}<br>` : ""}
    ${inn.length ? `<b>Used by</b> ${inn.map(e => `${esc(e.from)} <span class="muted">(${e.count})</span>`).join(", ")}<br>` : ""}
    ${svc.length ? `<b>Outside services</b> ${svc.map(s => `${esc(s.name)}${s.status === "possible" ? ' <span class="muted">(possible)</span>' : ""}`).join(", ")}<br>` : ""}
    ${tog.length ? `<b>Changes together with</b> ${tog.map(x => `${esc(x.a === name ? x.b : x.a)} <span class="muted">(${Math.round(100 * x.degree)}%)</span>`).join(", ")}<br>` : ""}
    ${cx.length ? `<b>Found by a model reading the code</b> ${cx.map(x => `${esc(x.from === name ? "uses " + x.to : "used by " + x.from)} <span class="muted">(${cites(x.evidence)})</span>`).join(", ")}` : ""}</p>`;
  if (!out.length && !inn.length && !svc.length && !tog.length && !cx.length) h += `<p class="muted">No links found by code.</p>`;
  const runs = DEP().runs_on.filter(r => r.component === name && !r.stale), defs = DEP().nodes.filter(x => x.defined_by === name && !x.stale);
  if (runs.length || defs.length) h += `<h3>Where it runs</h3><p>${runs.length ? `<b>Runs on</b> ${runs.map(r => esc(r.node)).join(", ")}<br>` : ""}${defs.length ? `<b>Defines</b> ${defs.map(x => `${esc(x.name)} <span class="muted">(${esc(x.is)})</span>`).join(", ")}` : ""}</p>`;
  if (ins && ins.edges.length) h += `<h3>Inside: which parts use which</h3><div class="vizwrap" id="vizinside">${tbl(["From", "To", "Imports"], ins.edges.map(e => [code(e.from), code(e.to), e.count]))}</div>`;
  return h;
}

/* ---------- the Map ---------- */
const WKIND = {BLOCKED: "blocked", REWORK: "attention", AWAITING_VERIFICATION: "attention", PAUSED: "attention",
  IN_PROGRESS: "active", VERIFIED: "active", READY: "queued", PLANNED: "queued", INTEGRATED: "done"};
const KRANK = {blocked: 5, attention: 4, active: 3, queued: 2, done: 1};
const KLOOK = {blocked: ["var(--m-blocked)", "blocked"], attention: ["var(--m-attention)", "needs attention"],
  active: ["var(--m-active)", "in progress"], queued: ["var(--m-active)", "queued"], done: ["var(--m-done)", "all done"]};
function work(c) {  // weave Tickets and linked plan items, as {kind, line}
  const w = c.tickets.map(i => S.tickets[i]).filter(t => t && WKIND[t.state])
    .map(t => ({kind: WKIND[t.state], live: t.state === "IN_PROGRESS", line: `weave ${t.id}: ${t.state.replace(/_/g," ").toLowerCase()}`}));
  const p = (c.plan_items || []).map(i => ({kind: i.kind, live: false, line: `${i.id}: ${i.status} (linked by ${i.how})`}));
  return w.concat(p);
}
function overlay(c) {
  const ws = work(c);
  if (!ws.length) return c.status === "planned" ? {c: "var(--m-planned)", cls: "", dash: true, key: "planned", label: "planned, not built yet"}
                                                 : {c: "var(--m-idle)", cls: "", key: "idle", label: "built, nothing in flight"};
  const top = ws.reduce((a, x) => KRANK[x.kind] > KRANK[a.kind] ? x : a, ws[0]).kind;
  const [col, label] = KLOOK[top];
  return {c: col, key: top, label, dash: top === "queued", cls: top === "active" && ws.some(x => x.live) ? "active" : ""};
}
const active = c => work(c).filter(x => x.kind === "active").length;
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
  const swBar = (S.features_view && S.features_view.has_features)
    ? `<div class="lenses"><button data-lens="features" class="${LENS === "features" ? "on" : ""}">Features</button><button data-lens="deps" class="${LENS !== "features" ? "on" : ""}">Parts of the code</button></div>`
    : "";
  if (!M) return `<div class="card">${swBar}<b>No Weave map yet.</b><p class="muted">Run <code>/unravel</code> in your agent to draw one.
    It reads the repo once (one sub-agent pass) and writes <code>.orchestrator/weave-map.md</code>, which is committed so every later Session reuses it.</p></div>`;
  const L = mapLayout(M), big = M.components.length > 12;
  let edges = "", nodes = "";
  M.edges.forEach(e => { const a = L.pos[e.from], b = L.pos[e.to]; if (!a || !b) return;
    const x1 = a.x + L.W, y1 = a.y + L.H/2, x2 = b.x, y2 = b.y + L.H/2;
    const back = x2 <= x1, d = back ? `M${a.x+L.W/2},${a.y+L.H} C${a.x+L.W/2},${a.y+L.H+40} ${b.x+L.W/2},${b.y+L.H+40} ${b.x+L.W/2},${b.y+L.H}`
      : `M${x1},${y1} C${x1+L.GX/2},${y1} ${x2-L.GX/2},${y2} ${x2-6},${y2}`;
    edges += `<g data-e="${esc(e.from)}|${esc(e.to)}"><path d="${d}" fill="none" stroke="var(--muted)" stroke-width="1.4" marker-end="url(#arrow)"/>
      ${e.label ? `<text class="elabel" x="${back ? (a.x+b.x+L.W)/2 : (x1+x2)/2}" y="${back ? Math.max(a.y,b.y)+L.H+36 : (y1+y2)/2 - 5}" text-anchor="middle">${esc(e.label)}</text>` : ""}</g>`; });
  M.components.forEach(c => { const p = L.pos[c.name], o = overlay(c);
    const tl = work(c).map(x => x.line).join("\n");
    nodes += `<g data-n="${esc(c.name)}" class="${SEL === c.name ? "sel" : ""}">${typeShape(c.type || "code", p.x, p.y, L.W, L.H, `class="${o.cls}" fill="var(--panel)"
        stroke="${o.c}" stroke-width="${o.c === "var(--m-idle)" ? 1.5 : 2.5}" ${o.dash ? 'stroke-dasharray="5 4"' : ""}`)}
      <text x="${p.x+12}" y="${p.y+22}" font-weight="600">${esc(c.name.length > 26 ? c.name.slice(0,25) + "…" : c.name)}${c.proved ? ' <tspan fill="var(--s-verified)">✓</tspan>' : ""}${active(c) ? ` · ${active(c)} in progress` : ""}</text>
      <text class="sub" x="${p.x+12}" y="${p.y+40}">${esc(c.type || "code")} · ${c.status === "planned" ? "planned · " : ""}${esc(c.purpose.length > 32 ? c.purpose.slice(0,31) + "…" : c.purpose)}</text>
      <title>${esc(c.name)}: ${esc(c.purpose)}\n${c.paths.map(esc).join(", ")} · ${c.files} files\n${o.label}${c.proved ? "\nevery Proof on it passed" : ""}${tl ? "\n" + esc(tl) : ""}</title></g>`; });
  const sw = (c, l, dash) => `<span><span class="swatch" style="--c:${c}${dash ? ";border-style:dashed" : ""}"></span>${l}</span>`;
  const KEYS = {active: ["var(--m-active)", "in progress (pulses while a weave agent works on it)"], queued: ["var(--m-active)", "queued: open, next or later", 1],
    attention: ["var(--m-attention)", "rework / awaiting verification"], blocked: ["var(--m-blocked)", "blocked"],
    done: ["var(--m-done)", "all its work done"], idle: ["var(--m-idle)", "built, nothing in flight"], planned: ["var(--m-planned)", "planned, not built yet", 1]};
  const present = new Set(M.components.map(c => overlay(c).key));
  const legend = Object.entries(KEYS).filter(([k]) => present.has(k)).map(([, v]) => sw(v[0], v[1], v[2])).join(" ")
    + (M.components.some(c => c.proved) ? ' <span><span class="ok">✓</span> every Proof on it passed</span>' : "");
  const quiet = !M.components.some(c => work(c).length);
  const loose = (M.unlinked || []).filter(i => i.kind !== "done");
  const d = M.drift || {};
  return `${d.stale ? `<div class="card bad">The Weave map is out of date: ${esc(d.reason)}. Run <code>/unravel</code> to refresh it.</div>` : ""}
    <div class="card">${swBar}<div class="legend">${legend}</div><div class="keyrow"><b>Type</b>${typeKey()}</div>
    ${quiet ? `<p class="muted">Outlines turn blue, amber, red or green as weave Tickets or the repo's plans touch a Component; nothing does yet.</p>` : ""}
    <p class="muted">${M.components.length} Components · ${M.edges.length} edges · drawn at <code>${esc(M.commit || "?")}</code> · detail ${esc(M.detail)}
      ${M.unmapped ? ` · ${M.unmapped} files unmapped` : ""} · hover a Component for its paths and work; click it to unravel it.</p>
    ${big ? `<div class="mapctl"><input id="mapq" type="search" placeholder="Find a Component…" value="${esc(QUERY)}">
      <button data-z="1.25">+</button><button data-z="0.8">−</button><button data-z="fit">Fit</button></div>` : ""}
    <div class="mapwrap${big ? " zoomable" : ""}" id="mapwrap"><svg id="mapsvg" width="${big ? "100%" : L.width}" height="${big ? "100%" : L.height}" ${big ? "" : `style="max-width:100%;height:auto;min-width:${Math.min(L.width, 760)}px"`} viewBox="0 0 ${L.width} ${L.height}">
      <defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M0,0 L10,5 L0,10 z" fill="var(--muted)"/></marker></defs>${edges}${nodes}</svg></div>
    ${(M.linked || M.unlinked && M.unlinked.length) ? `<p class="muted">${M.linked} of ${M.linked + M.unlinked.length} plan items are linked to Components (by commits, paths or names).</p>` : ""}
    ${loose.length ? `<details><summary class="muted">${loose.length} open plan items not tied to code</summary><ul>${loose.map(i =>
      `<li>${esc(i.title)} <span class="muted">· ${esc(i.status)} · <code>${esc(i.source)}</code></span></li>`).join("")}</ul></details>` : ""}</div>`;
}
function wireMap() {
  document.querySelectorAll('.lenses button[data-lens]').forEach(b => b.onclick = () => { LENS = b.dataset.lens; show(); });
  const svg = document.getElementById('mapsvg'), wrap = document.getElementById('mapwrap');
  if (svg) svg.querySelectorAll('g[data-n]').forEach(g => g.addEventListener('click', ev => {
    if (wrap.dataset.dragged === "1") return; SEL = SEL === g.dataset.n ? null : g.dataset.n; if (TAB === "deploy") { SELNODE = null; SELSVC = null; } show();
    const pn = document.getElementById(LENS === "impact" && document.getElementById('impanel') ? 'impanel' : 'cpanel'); if (pn && SEL) pn.scrollIntoView({behavior: "smooth", block: "nearest"}); }));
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
  wrap.addEventListener('pointerdown', ev => { drag = {x: ev.clientX, y: ev.clientY, v: {...VIEW}}; wrap.dataset.dragged = "0"; });
  wrap.addEventListener('pointermove', ev => { if (!drag) return; const r = wrap.getBoundingClientRect();
    if (Math.abs(ev.clientX - drag.x) + Math.abs(ev.clientY - drag.y) > 4) wrap.dataset.dragged = "1";
    VIEW = {...drag.v, x: drag.v.x - (ev.clientX - drag.x) * drag.v.w / r.width, y: drag.v.y - (ev.clientY - drag.y) * drag.v.h / r.height}; apply(); });
  wrap.addEventListener('pointerup', () => drag = null);
  const q = document.getElementById('mapq');
  const filter = () => { QUERY = q.value; const s = QUERY.trim().toLowerCase();
    svg.querySelectorAll('g[data-n]').forEach(g => g.classList.toggle('qdim', !!s && !g.dataset.n.toLowerCase().includes(s)));
    svg.querySelectorAll('g[data-e]').forEach(g => g.classList.toggle('qdim', !!s && !g.dataset.e.toLowerCase().includes(s))); };
  q.oninput = filter; filter();
}

/* ---------- unravel: Component panel and Flows ---------- */
const U = () => S.unravel || {facts: {}, guides: {}, flows: []};
function tbl(head, rows) { return rows.length ? `<table><tr>${head.map(h => `<th>${h}</th>`).join("")}</tr>${rows.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join("")}</tr>`).join("")}</table>` : ""; }
const code = s => `<code>${esc(s)}</code>`;
const cites = s => esc(s).replace(/`([^`]+)`/g, "<code>$1</code>");
function mdList(text) {  // "- item" lines become a list; other lines stay paragraphs
  const lines = text.split("\n").filter(l => l.trim()); let h = "", open = false;
  lines.forEach(l => { const m = l.match(/^\s*[-*]\s+(.*)$/);
    if (m) { if (!open) { h += "<ul>"; open = true; } h += `<li>${cites(m[1])}</li>`; }
    else { if (open) { h += "</ul>"; open = false; } h += `<p>${cites(l)}</p>`; } });
  return h + (open ? "</ul>" : "");
}
function partsDiagram(parts, edges) {
  if (!parts.length) return "";
  const M = {components: parts.map(p => ({name: p.part})), edges: edges.map(e => ({from: e.from, to: e.to, label: e.label || ""}))};
  const L = mapLayout(M); let es = "", ns = "";
  M.edges.forEach(e => { const a = L.pos[e.from], b = L.pos[e.to]; if (!a || !b) return;
    es += `<path d="M${a.x+L.W},${a.y+L.H/2} C${a.x+L.W+L.GX/2},${a.y+L.H/2} ${b.x-L.GX/2},${b.y+L.H/2} ${b.x-6},${b.y+L.H/2}" fill="none" stroke="var(--muted)" stroke-width="1.3" marker-end="url(#arrow2)"/>`; });
  parts.forEach(p => { const q = L.pos[p.part];
    ns += `<g><rect x="${q.x}" y="${q.y}" width="${L.W}" height="${L.H}" rx="9" fill="var(--panel)" stroke="var(--accent)" stroke-width="1.5"/>
      <text x="${q.x+12}" y="${q.y+22}" font-weight="600">${esc(p.part.length > 26 ? p.part.slice(0,25) + "…" : p.part)}</text>
      <text class="sub" x="${q.x+12}" y="${q.y+40}">${esc((p.purpose || "").length > 32 ? p.purpose.slice(0,31) + "…" : (p.purpose || ""))}</text><title>${esc(p.part)}: ${esc(p.purpose || "")}</title></g>`; });
  return `<div class="mapwrap"><svg width="${L.width}" height="${L.height}" style="max-width:100%;height:auto;min-width:${Math.min(L.width, 600)}px" viewBox="0 0 ${L.width} ${L.height}">
    <defs><marker id="arrow2" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="var(--muted)"/></marker></defs>${es}${ns}</svg></div>`;
}
function componentPanel() {
  if (!SEL) return "";
  const c = S.map.components.find(x => x.name === SEL); if (!c) return "";
  const f = U().facts[SEL], cf = U().guides[SEL], g = cf && cf.prose !== false ? cf : null, ws = work(c);
  let h = `<div class="card cpanel" id="cpanel"><h2>${esc(c.name)} ${c.status === "planned" ? xpill("planned", "var(--m-planned)") : ""}</h2>
    <p class="muted">${esc(c.purpose)} · ${c.paths.map(code).join(", ") || "no paths yet"}${(c.aliases || []).length ? ` · also called ${c.aliases.map(esc).join(", ")}` : ""}</p>
    ${cf ? `<p class="muted">Context file: <code>${esc(cf.path)}</code>${g ? "" : " (links from code; prose not written yet)"}</p>` : ""}`;
  if (g) {
    h += g.stale.length ? `<p class="bad">This guide was written before these files changed: ${g.stale.map(code).join(", ")}</p>` : "";
    h += `<h3>Purpose</h3><p>${cites(g.purpose)}</p><h3>Inside</h3>${partsDiagram(g.parts, g.edges)}
      ${tbl(["Part", "Purpose", "Files"], g.parts.map(p => [esc(p.part), cites(p.purpose), cites(p.files)]))}
      <h3>How a call moves through it</h3><ol>${g.steps.map(s => `<li>${cites(s)}</li>`).join("")}</ol>
      ${g.key_types.length ? `<h3>Key types and functions</h3>${tbl(["Name", "Where", "Role"], g.key_types.map(k => [code(k.name), code(k.where), cites(k.role)]))}` : ""}
      ${g.talks_to.length ? `<h3>Talks to</h3>${tbl(["Component", "Direction", "Mechanism"], g.talks_to.map(t => [esc(t.component), esc(t.direction), cites(t.mechanism)]))}` : ""}
      ${g.key_files.length ? `<h3>Key files</h3>${tbl(["File", "What it holds"], g.key_files.map(k => [code(k.file), cites(k.what)]))}` : ""}
      ${g.tests ? `<h3>Tests</h3>${mdList(g.tests)}` : ""}`;
  }
  if (f) {
    const gi = f.git, share = gi.ai_share;
    h += `<h3>${g ? "Facts" : "At a glance"}</h3><p>${f.files} files · ${f.lines.toLocaleString()} lines · ${f.symbol_count} declarations ·
      ${f.tests_inside.length + f.tests_elsewhere.length} test files · ${f.deps.length} external dependencies</p>
      ${g ? "" : tbl(["Part", "Files", "Lines"], f.parts.map(p => [code(p.part), p.files, p.lines]))}
      ${g ? "" : tbl(["Largest files", "Lines"], f.largest.slice(0, 6).map(x => [code(x.file), x.lines]))}
      ${f.entries.length ? `<p><b>Entry points</b> ${f.entries.map(code).join(", ")}</p>` : ""}
      ${f.deps.length ? `<p><b>Depends on</b> ${f.deps.map(d => esc(d.name)).join(", ")}</p>` : ""}
      <h3>Where it came from</h3><p>${gi.commits} commits from ${esc(gi.first || "—")} to ${esc(gi.last || "—")} · most by ${gi.authors.map(a => esc(a.name)).join(", ") || "—"}</p>
      ${share === null ? "" : `<div class="aibar" title="${Math.round(100 * share)}%"><span style="width:${100 * share}%"></span></div>
        <p class="muted">${Math.round(100 * share)}% of added lines are from ${gi.ai_commits} commits marked AI-assisted (a co-author trailer or a weave integration). AI help that a commit doesn't mention can't be seen.</p>`}`;
  }
  h += linksSection(c.name);
  if (ws.length) h += `<h3>Work touching it</h3><ul>${ws.map(x => `<li>${esc(x.line)}</li>`).join("")}</ul>`;
  if (!g) h += `<p class="muted">${f ? "" : "No facts yet: run <code>/unravel " + esc(c.name) + "</code> (free). "}No guide yet: <code>/unravel ${esc(c.name)} guide</code> writes one.</p>`;
  return h + `</div>`;
}
function sequence(fl) {
  const parts = []; fl.steps.forEach(s => { if (!parts.includes(s.component)) parts.push(s.component); });
  const CW = 170, RH = 38, top = 44, w = 20 + parts.length * CW, hgt = top + fl.steps.length * RH + 20;
  const x = c => 20 + parts.indexOf(c) * CW + CW / 2;
  const known = new Set(((S.map || {}).components || []).map(c => c.name));
  let svg = parts.map(p => `<g class="lane"><rect x="${x(p)-CW/2+8}" y="6" width="${CW-16}" height="26" rx="6" fill="var(--panel)"
      stroke="${known.has(p) ? "var(--accent)" : "var(--muted)"}" ${known.has(p) ? "" : 'stroke-dasharray="4 3"'}/>
    <text x="${x(p)}" y="23" text-anchor="middle" font-weight="600">${esc(p.length > 22 ? p.slice(0,21) + "…" : p)}</text>
    <line x1="${x(p)}" y1="32" x2="${x(p)}" y2="${hgt-8}" stroke="var(--line)" stroke-dasharray="3 3"/></g>`).join("");
  let prev = null;
  fl.steps.forEach((s, i) => { const y = top + i * RH + 14, cx = x(s.component), px = prev === null ? cx : x(prev);
    svg += px === cx ? `<path d="M${cx},${y-8} h24 v16 h-18" fill="none" stroke="var(--accent)" stroke-width="1.4" marker-end="url(#arrow3)"/>`
                     : `<line x1="${px}" y1="${y}" x2="${cx + (cx > px ? -6 : 6)}" y2="${y}" stroke="var(--accent)" stroke-width="1.4" marker-end="url(#arrow3)"/>`;
    const w = s.what.replace(/`/g, "");
    svg += `<text x="${(px + cx) / 2 + (px === cx ? 30 : 0)}" y="${y - 5}" text-anchor="${px === cx ? "start" : "middle"}">${esc(s.n)}. ${esc(w.length > 34 ? w.slice(0,33) + "…" : w)}<title>${esc(w)}</title></text>`;
    prev = s.component; });
  return `<div class="mapwrap"><svg width="${w}" height="${hgt}" viewBox="0 0 ${w} ${hgt}">
    <defs><marker id="arrow3" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="var(--accent)"/></marker></defs>${svg}</svg></div>`;
}
function flowsView() {
  const fs = U().flows;
  if (!fs.length) return `<div class="card"><b>No Flows yet.</b><p class="muted">A Flow traces one journey through the repo step by step.
    <code>/unravel flow "&lt;journey&gt;"</code> writes one; <code>/unravel all guide</code> proposes a few.</p></div>`;
  return fs.map(fl => `<div class="card"><b>${esc(fl.title)}</b> <span class="muted">· <code>${esc(fl.path)}</code></span>
    ${fl.stale.length ? `<p class="bad">Written before these files changed: ${fl.stale.map(code).join(", ")}</p>` : ""}
    <p><b>Trigger</b> ${cites(fl.trigger)}</p>${sequence(fl)}
    ${tbl(["#", "Component", "What happens", "Where"], fl.steps.map(s => [esc(s.n), esc(s.component), cites(s.what), code(s.where)]))}
    ${fl.data ? `<p><b>Data</b></p>${mdList(fl.data)}` : ""}</div>`).join("");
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
  const xa = {}; (a.external || []).forEach(x => x.tickets.forEach(t => xa[t.id] = t));
  (b.external || []).forEach(x => x.tickets.forEach(t => { const o = xa[t.id];
    if (!o) out.push({text: `${t.id} added (${t.bucket})`, you: false});
    else if (o.bucket !== t.bucket) out.push({text: `${t.id} → ${t.bucket}`, you: false}); }));
  const ma = {}; ((a.progress || {}).milestones || []).forEach(m => ma[m.name] = m.status);
  ((b.progress || {}).milestones || []).forEach(m => { if (ma[m.name] !== undefined && ma[m.name] !== m.status) out.push({text: `${m.name} → ${m.status}`, you: m.status === "blocked"}); });
  if (!a.progress && b.progress) out.push({text: "Progress digest added", you: false});
  const ga = (a.unravel || {}).guides || {}, gb = (b.unravel || {}).guides || {};
  Object.keys(gb).forEach(n => { if (!ga[n]) out.push({text: `${n} guide written`, you: false});
    else if (!ga[n].stale.length && gb[n].stale.length) out.push({text: `${n} guide out of date`, you: false}); });
  const fa = new Set(((a.unravel || {}).flows || []).map(f => f.slug));
  ((b.unravel || {}).flows || []).forEach(f => { if (!fa.has(f.slug)) out.push({text: `Flow written: ${f.title}`, you: false}); });
  const human = n => n.startsWith("human:");
  b.next.filter(human).filter(n => !a.next.includes(n)).forEach(n => out.push({text: n.replace(/^human:\s*/, "needs you: "), you: true}));
  const mk = m => m ? JSON.stringify([m.components.map(c => [c.name, c.paths]), m.edges, m.commit]) : "";
  if (mk(a.map) !== mk(b.map)) out.push({text: b.map ? "Weave map redrawn" : "Weave map removed", you: false});
  if (!!(a.map && a.map.drift.stale) !== !!(b.map && b.map.drift.stale) && b.map && b.map.drift.stale) out.push({text: "Weave map is out of date", you: false});
  return out;
}
const baseTitle = () => `${(S && S.project) || "weave"} · weave`;
function toast() {
  const el = document.getElementById('toast');
  if (!PENDING) { el.className = ""; document.title = baseTitle(); return; }
  const ch = changes(S, PENDING), you = ch.some(c => c.you);
  document.title = `(${ch.length}) ${baseTitle()}`;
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


VENDOR = Path(__file__).resolve().parent / "vendor" / "viz-global.js"


def render_shell(viz: bool = True) -> str:
    """The fixed page. The vendored Graphviz is inlined, so it draws offline from file:// with no fetch (ADR-0012)."""
    if not (viz and VENDOR.exists()):
        return PAGE
    js = T.read(VENDOR).replace("</script", "<\\/script")
    return PAGE.replace("<script>\nlet S = null", f"<script>{js}</script>\n<script>\nlet S = null", 1)


def render_state(state: dict) -> str:
    """state.js: one call to weaveState(...). `version` ignores the timestamp, so idle rebuilds announce nothing."""
    full = dict(state, features_view=features_view.build(state), settings_page=_settings(state))
    body = {k: v for k, v in full.items() if k not in ("generated", "dashboard")}
    version = hashlib.sha1(json.dumps(body, sort_keys=True).encode()).hexdigest()[:12]
    data = json.dumps(dict(full, version=version)).replace("</", "<\\/")
    return f"weaveState({data});\n"


def _settings(state: dict) -> str:
    try:
        return settings_page.of(state.get("root", ""))
    except Exception as exc:  # one tab must never cost the whole dashboard
        print(f"warning: the dashboard's settings not rebuilt: {exc}", file=sys.stderr)
        return ""


def read_state(text: str) -> dict | None:
    """The state in a state.js this module wrote."""
    try:
        return json.loads(text.strip().removeprefix("weaveState(").removesuffix(");"))
    except ValueError:
        return None


def render(state: dict, viz: bool = False) -> str:
    """Single-file page with the data inlined (for tests and one-off exports)."""
    return render_shell(viz).replace('<script src="state.js"></script>', f"<script>{render_state(state)}</script>")
