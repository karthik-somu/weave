"""tapestry: renders loom's derived state as one self-contained HTML dashboard.

No network, no dependencies. The page embeds its data and reloads itself every 5 seconds,
so it always reflects the latest `loom` change. Never a source of truth.
"""
from __future__ import annotations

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
.legend { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
</style>
</head>
<body>
<header>
  <h1>Weave Tapestry</h1>
  <span class="meta" id="meta"></span>
</header>
<nav id="tabs"></nav>
<main id="view"></main>
<script id="state" type="application/json">__STATE__</script>
<script>
const S = JSON.parse(document.getElementById('state').textContent);
const ORDER = ["PLANNED","READY","IN_PROGRESS","PAUSED","AWAITING_VERIFICATION","REWORK","VERIFIED","INTEGRATED","BLOCKED","CANCELLED"];
const VAR = {PLANNED:"planned",READY:"ready",IN_PROGRESS:"progress",PAUSED:"paused",AWAITING_VERIFICATION:"await",REWORK:"rework",VERIFIED:"verified",INTEGRATED:"integrated",BLOCKED:"blocked",CANCELLED:"cancelled"};
const col = s => `var(--s-${VAR[s]||'planned'})`;
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const pill = s => `<span class="pill" style="background:${col(s)}">${s.replace(/_/g," ").toLowerCase()}</span>`;
const T = Object.values(S.tickets);
const ago = ts => { if(!ts) return "never"; const s=(Date.now()-Date.parse(ts))/1000; return s<90?`${s|0}s ago`:s<5400?`${s/60|0}m ago`:s<172800?`${s/3600|0}h ago`:`${s/86400|0}d ago`; };

document.getElementById('meta').textContent =
  `${S.harness} · ${S.tier} dispatch · ${S.autonomy} · concurrency ${S.concurrency} · generated ${new Date(S.generated).toLocaleTimeString()}`;

const TABS = {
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
  const tab = (location.hash.slice(1) in TABS) ? location.hash.slice(1) : "roadmap";
  document.getElementById('tabs').innerHTML = Object.keys(TABS).map(k =>
    `<a href="#${k}" class="${k===tab?"on":""}">${k[0].toUpperCase()+k.slice(1)}</a>`).join("");
  document.getElementById('view').innerHTML = TABS[tab]();
}
window.addEventListener('hashchange', show);
show();
const y = (() => { try { return +sessionStorage.getItem('weave-y') || 0; } catch { return 0; } })();
if (y) window.scrollTo(0, y);
setTimeout(() => { try { sessionStorage.setItem('weave-y', String(window.scrollY)); } catch {} location.reload(); }, 5000);
</script>
</body>
</html>
"""


def render(state: dict) -> str:
    data = json.dumps(state).replace("</", "<\\/")
    return PAGE.replace("__STATE__", data)
