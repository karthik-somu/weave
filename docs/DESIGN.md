# weave — design

v1 was settled through a `grill-with-docs` session on 2026-11-25, and the Map and live dashboard (v0.2) in a second one on 2026-11-27. Vocabulary: [GLOSSARY.md](../GLOSSARY.md). Rationale for hard-to-reverse choices: [adr/](adr/).

## Shape

- Harness-agnostic Agent Skills (`SKILL.md` format). Built first for Claude Code; usable from Codex, Cursor, OpenCode, Hermes via manual dispatch.
- No background process: every invocation rebuilds its picture from the repo, does bounded work, writes back (ADR-0001).
- Three thin skills, each `disable-model-invocation: true` (zero context until typed). Shared phase files and the `loom` script live once in the repo; skills read them on demand.
- `loom` — Python 3 stdlib-only CLI. The only thing that changes state (ADR-0003).

## Slash commands

| Command | Does |
|---|---|
| `/weave <objective>` | Plan: read or draw the Map, show the dashboard → `grill-with-docs` → `to-spec` → `to-tickets` → Test contracts → human approval. With no objective, behaves as `/weave-status`. |
| `/weave-status` | Offer to draw the Map if there is none (works on a repo weave has never touched), `loom rethread`, open the dashboard, show status and what should happen next, offer to do it. |
| `/weave-run` | Dispatch the ready frontier, then verify (`inspect`) and integrate (`bind`). |

## `loom` commands

`warp` (init) · `pattern` (text status) · `tapestry` (HTML dashboard) · `shuttle <ID>` (dispatch / print tier-3 prompt) · `pick <ID> [--beat]` (Claim + heartbeat) · `knot <ID>` (Checkpoint) · `splice <ID>` (Handover) · `inspect <ID>` (Orchestrator verification + Reviewer) · `darn <ID>` (rework) · `bind <ID>` (integrate) · `rethread` (recovery + rebuild) · `draft` (validate the Map, redraw its diagram, print the outline a mapper reads) · `fibre <skill>` (fetch Matt Pocock skill). `loom help` shows plain meanings.

## Matt Pocock skills

Fetched from `mattpocock/skills@main` on use, cached by commit SHA ≤24h, followed inline; fall back to local install offline (ADR-0002).

| Situation | Skill |
|---|---|
| Vague objective / new Feature | `grill-with-docs` |
| Bigger than one Session can plan | `wayfinder` |
| Conversation → spec | `to-spec` |
| Spec → Tickets | `to-tickets` |
| Bug report | `triage` → `diagnosing-bugs` |
| Implementer | `tdd` (+ `implement`) |
| Uncertain design | `prototype` |
| Reviewer | `code-review` |
| Session ending | `handoff` |
| Decision for someone else | `to-questionnaire` |

## Records

```
.orchestrator/
  config.toml                 # gates, autonomy, concurrency, harness profile, tier→model map
  features/<slug>/spec.md
  features/<slug>/issues/NN-<slug>.md   # canonical Ticket (Matt local-tracker format + extensions)
  checkpoints/  handovers/  verification/
  events.jsonl                # canonical append-only history
  STATE.json  dashboard.html  # derived, gitignored (ADR-0004)
```

Ticket ID `<feature>/NN`. Extension fields (bold-line style): `Owns`, `Size` (S/M/L — L must split), `Risk` (low/medium/high), `Tier`, `Verify`, `Attempts`.

`loom` always resolves `.orchestrator/` in the main checkout (`git rev-parse --git-common-dir`); writes take a file lock.

## Lifecycle

`PLANNED → READY → IN_PROGRESS ⇄ PAUSED → AWAITING_VERIFICATION → (REWORK → IN_PROGRESS) → VERIFIED → INTEGRATED`, plus `BLOCKED`, `CANCELLED`. Claims and Checkpoints are separate facts. A stale Claim is inspected and resumed, never auto-failed. Only the Orchestrator sets `VERIFIED`/`INTEGRATED`.

## Execution

Dispatch tier from Harness profile (ADR-0005): native parallel sub-agents in worktrees → sequential in-session → manual bootstrap prompt. Branch per Ticket `weave/<feature>-<NN>`; concurrency 3; overlapping `Owns` never run together. VERIFIED → merged into `weave/<feature>` → full suite → INTEGRATED. Feature → `main` is always the human's, via PR. Implementers Checkpoint and hand over at ~⅔ context.

## Verification

Orchestrator writes Test contract at planning → Implementer writes tests first (`tdd`) and records commands/results → Orchestrator re-runs commands → Reviewer (fresh context, `code-review`) checks every criterion is genuinely asserted and no test was weakened. `Risk: high` adds a separate test author before implementation. Max 2 rework cycles, then escalate.

## Human gates (`config.toml`)

Plan approval · scope change · escalation after 2 reworks · human review of `Risk: high` — all on by default; `autonomy = "autonomous"` turns off the first two. Merge to `main` is always human.

## Models

Tiers `deep` / `standard` / `fast`, mapped per Harness. Orchestrator `deep`, Implementer per Ticket (default `standard`), Reviewer `standard` and preferably a different model.

## Map

`.orchestrator/MAP.md` is committed and canonical. It contains a Components table (name, purpose, path globs) and an Edges table (from, to, label), which agents write and `loom draft` validates. `loom draft` regenerates the Mermaid diagram from those tables, so GitHub and IDE previews show the picture without the dashboard (ADR-0006).

- **Drawing.** One sub-agent draws the Map: `standard` tier the first time, `fast` for refreshes. It reads `loom draft --outline`, a capped summary of folders, entry points and imports between folders, so it never needs the whole repo. Procedure: `skills/weave/reference/mapper.md`.
- **When.** `/weave-status` asks once on a repo with no Map, and creates only the Map, no other setup. `/weave` draws it during Ground without asking, since it explores the repo anyway.
- **Detail.** `map.detail`: `standard` allows at most 12 Components and a ~2k-line outline; `full` has no limit and a ~6k-line outline. The dashboard adds pan, zoom and search above 12 Components.
- **Validation.** Errors: too many Components, an edge naming an unknown Component, a path matching no files. Warnings: unmapped files, overlapping paths (the first Component in table order wins).
- **Drift.** The stamp records the commit the Map was drawn at. Each rebuild checks for free, with git alone, for new files no Component covers and for folders added or removed. A stale Map becomes a `next` item, and the refresh sends only the old Map plus what changed.

## Dashboard

There is no server (ADR-0006).

- **Files.** `dashboard.html` is a fixed shell, and `state.js` holds the data, which loom rewrites on every state change. Both are gitignored.
- **Updates.** The open page re-loads `state.js` every `dashboard.check_seconds` (30). A change shows a corner banner listing what moved and a count in the tab title, and clicking **Show** applies it in place. Items that need the human (blocked, a decision) are highlighted. Changes that carry nothing to read, such as heartbeats, apply silently.
- **Tabs.** Map, Roadmap, Board, Graph, Agents and Verification. On the Map, each Component takes the colour of its most urgent Ticket state: blocked red, needs attention amber, in progress pulsing blue, all integrated green.
- **Landing tab.** The page opens on Board while work is in flight, Roadmap while a plan awaits approval, and Map otherwise.
- **Opening.** `loom tapestry --show` opens it with Python's `webbrowser` (WSL through `wslview`). It prints a link instead over SSH, in CI or with no display, and when the dashboard was already opened within `dashboard.reopen_hours` (12). It always uses the system browser, because built-in harness browsers (such as the Claude desktop pane) may not load local `file://` pages.

## Scope

- **v1:** spec phases 1–6 on Claude Code + tier-3 for any harness.
- **v0.2:** the Map and the live dashboard.
- **v2:** Codex profile, API/SDK execution, budget tracking, hybrid mode, scheduled waking.

## Done when

`loom` unit tests (stdlib `unittest`) pass, and an end-to-end trial on a throwaway repo plans a small Feature, dispatches 2 Tickets in parallel, sends one through rework, and resumes a deliberately killed Session.

## Packaging

Private repo `karthik-somu/weave`, skill folders symlinked into `~/.claude/skills/`.
