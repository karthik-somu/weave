---
name: weave
description: Plan an objective into session-sized, verifiable Tickets kept in the repo. /weave <objective>; bare /weave shows the Overview.
argument-hint: <objective or bug report>
disable-model-invocation: true
---

# Weave: draft the plan

`loom` means `python3 <this skill's base directory>/scripts/loom.py`. Every state change goes through it. The repo is the source of truth; this conversation is not.

No objective given → follow `../unravel/SKILL.md` (the Overview) instead.

**Fibre**: `loom fibre <name>` prints the path of an outside skill (a bare name is Matt Pocock's; `pstack:<name>` and the like come from `cursor/plugins`). Read it and follow it inline, and do what loom's note under the path says about other skills it names.

## Steps

1. **Ground.** Run `loom pattern` (if it says to, `loom warp` first). If there is no Weave map, or `pattern` says it or the progress digest is stale, do the pass per [reference/mapper.md](reference/mapper.md) without asking. Read `.orchestrator/weave-map.md`, `.orchestrator/PROGRESS.md` and the External plans `pattern` lists, then the agent instructions file, `GLOSSARY.md` and `docs/adr/`, then only the code in the Components the objective touches. Run `loom tapestry --show`, which opens the dashboard in the user's own browser. If the objective doesn't say which Components, Tickets or External Tickets it concerns, ask the user to pick them from the dashboard. Done when you can name the Components that change and the commands that test them.
2. **Route.**
   - Bug report → fibre `triage`, then `diagnosing-bugs`, until the cause is known.
   - Too big to plan in one Session (several Features, deep fog) → fibre `wayfinder`; draft each resolved destination as its own Feature with these steps.
   - A design question only code can answer → fibre `prototype` for that question.
3. **Grill.** Fibre `grill-with-docs` and run it until its frontier is empty and the user confirms shared understanding.
4. **Spec.** Pick a short kebab-case Feature slug. Fibre `to-spec`; publish to `.orchestrator/features/<slug>/spec.md`.
5. **Tickets.** Fibre `to-tickets`; publish to `.orchestrator/features/<slug>/issues/`. Extend every Ticket per [reference/ticket-format.md](reference/ticket-format.md), drawing Owns inside the Weave map's Component paths. A Ticket that takes over an External Ticket gets `**Source:** <path of that issue>`; leave the original file untouched (ADR-0007). Done when every acceptance criterion has a Test contract line. In a workspace (`pattern` prints `workspace ·`), each Ticket names its one repo in `**Repo:**`.
   - **Proofs.** Run `loom thread <slug> --proofs` and ask the user which of its offers to take, with their token costs; record each yes per ticket-format.md.
6. **Thread.** `loom thread <slug>`; fix every problem it lists, splitting any Size L, until it passes.
7. **Approve.** Show the user one table (ID, title, Size, Risk, Blocked by, Owns) and which Tickets can run in parallel. On their yes, `loom thread <slug> --approve`. Under `autonomy = "autonomous"`, approve without asking.
8. **Close.** `loom pattern`. Tell the user the plan is ready (an open dashboard announces it) and that `/weave-run` starts the work.
