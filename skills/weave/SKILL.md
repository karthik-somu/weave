---
name: weave
description: Plan an objective into session-sized, verifiable Tickets kept in the repo. /weave <objective>; bare /weave shows status.
argument-hint: <objective or bug report>
disable-model-invocation: true
---

# Weave: draft the plan

`loom` means `python3 <this skill's base directory>/scripts/loom.py`. Every state change goes through it. The repo is the source of truth; this conversation is not.

No objective given → follow `../weave-status/SKILL.md` instead.

**Fibre**: `loom fibre <name>` prints the path of a current Matt Pocock skill. Read that SKILL.md and follow it inline; where it says to invoke another skill, fibre that one too.

## Steps

1. **Ground.** Run `loom pattern` (if it says to, `loom warp` first). Read the agent instructions file, `GLOSSARY.md`, `docs/adr/`, and the code the objective touches. Done when you can name the modules that change and the commands that test them.
2. **Route.**
   - Bug report → fibre `triage`, then `diagnosing-bugs`, until the cause is known.
   - Too big to plan in one Session (several Features, deep fog) → fibre `wayfinder`; draft each resolved destination as its own Feature with these steps.
   - A design question only code can answer → fibre `prototype` for that question.
3. **Grill.** Fibre `grill-with-docs` and run it until its frontier is empty and the user confirms shared understanding.
4. **Spec.** Pick a short kebab-case Feature slug. Fibre `to-spec`; publish to `.orchestrator/features/<slug>/spec.md`.
5. **Tickets.** Fibre `to-tickets`; publish to `.orchestrator/features/<slug>/issues/`. Extend every Ticket per [reference/ticket-format.md](reference/ticket-format.md). Done when every acceptance criterion has a Test contract line.
6. **Thread.** `loom thread <slug>`; fix every problem it lists, splitting any Size L, until it passes.
7. **Approve.** Show the user one table (ID, title, Size, Risk, Blocked by, Owns) and which Tickets can run in parallel. On their yes, `loom thread <slug> --approve`. Under `autonomy = "autonomous"`, approve without asking.
8. **Close.** `loom pattern`. Tell the user the plan is ready, the dashboard is `.orchestrator/dashboard.html`, and `/weave-run` starts the work.
