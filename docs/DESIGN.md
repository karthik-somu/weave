# dev-orchestrate — v1 design

Settled through a `grill-with-docs` session on 2026-11-25. Vocabulary: [GLOSSARY.md](../GLOSSARY.md). Rationale for hard-to-reverse choices: [adr/](adr/).

## Shape

- Harness-agnostic Agent Skills (`SKILL.md` format). Built first for Claude Code; usable from Codex, Cursor, OpenCode, Hermes via manual dispatch.
- No background process: every invocation rebuilds its picture from the repo, does bounded work, writes back (ADR-0001).
- Three thin skills, each `disable-model-invocation: true` (zero context until typed). Shared phase files and the `loom` script live once in the repo; skills read them on demand.
- `loom` — Python 3 stdlib-only CLI. The only thing that changes state (ADR-0003).

## Slash commands

| Command | Does |
|---|---|
| `/weave <objective>` | Plan: `grill-with-docs` → `to-spec` → `to-tickets` → Test contracts → human approval. With no objective, behaves as `/weave-status`. |
| `/weave-status` | `loom rethread`, show status and what should happen next, offer to do it. |
| `/weave-run` | Dispatch the ready frontier, then verify (`inspect`) and integrate (`bind`). |

## `loom` commands

`warp` (init) · `pattern` (text status) · `tapestry` (HTML dashboard) · `shuttle <ID>` (dispatch / print tier-3 prompt) · `pick <ID> [--beat]` (Claim + heartbeat) · `knot <ID>` (Checkpoint) · `splice <ID>` (Handover) · `inspect <ID>` (Orchestrator verification + Reviewer) · `darn <ID>` (rework) · `bind <ID>` (integrate) · `rethread` (recovery + rebuild) · `fibre <skill>` (fetch Matt Pocock skill). `loom help` shows plain meanings.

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

## Dashboard

Single self-contained HTML (vanilla JS, inline SVG graph, no network): Roadmap, Board, Graph, Agents, Verification. Regenerated on every state change; self-reloads every few seconds.

## Scope

- **v1:** spec phases 1–6 on Claude Code + tier-3 for any harness.
- **v2:** Codex profile, API/SDK execution, budget tracking, hybrid mode, scheduled waking.

## Done when

`loom` unit tests (stdlib `unittest`) pass, and an end-to-end trial on a throwaway repo plans a small Feature, dispatches 2 Tickets in parallel, sends one through rework, and resumes a deliberately killed Session.

## Packaging

Private repo `karthik-somu/dev-orchestrate`, skill folders symlinked into `~/.claude/skills/`.
