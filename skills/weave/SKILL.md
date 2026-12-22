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

1. **Ground.** Run `loom welcome --first; loom pattern` (if `pattern` says to, `loom warp` first; in a folder with no git repo or no commit, ask the user before doing what loom's message says). `welcome --first` prints three lines once per computer, and opens the welcome page; pass them on as written. If `warp` prints the token-mode question, relay its lines as written and wait; on *high*, run `loom warp --token-mode high`. If there is no Weave map, or `pattern` says it or the progress digest is stale, do the pass per [reference/mapper.md](reference/mapper.md) without asking. Read `.orchestrator/weave-map.md` (its Context index lists one Context file per Component), `.orchestrator/PROGRESS.md` and the External plans `pattern` lists, then the agent instructions file, `GLOSSARY.md` and `docs/adr/`, then only the Context files and code of the Components the objective touches. `loom unravel impact <Component>` names what a change there reaches. If `pattern` lists `cited links:` and the objective crosses Components that talk over the network or through queues, offer that pass with its estimate; on yes, follow step 7 of [reference/mapper.md](reference/mapper.md). If it lists `nodes:` and the objective is about where things run, offer that pass the same way; on yes, follow step 8. When the line says the token mode runs it, show the estimate and run the pass without asking. Run `loom tapestry --show`, which opens the dashboard in the user's own browser (its Deployment tab shows where things run, when the map has Deployment rows). If the objective doesn't say which Components, Tickets or External Tickets it concerns, ask the user to pick them from the dashboard. If `pattern` prints `siblings:`, or the objective names a sibling repo's path, run `loom workspace plan [<paths>…]` and show the user its plan: the repos belong in one hub folder (ADR-0026). Only on their yes run the `--apply` line it prints; without a yes, plan in this repo as it is. Done when you can name the Components that change and the commands that test them.
2. **Route.**
   - Bug report → fibre `triage`, then `diagnosing-bugs`, until the cause is known.
   - Too big to plan in one Session (several Features, deep fog) → fibre `wayfinder`; draft each resolved destination as its own Feature with these steps.
   - A design question only code can answer → fibre `prototype` for that question.
3. **Grill.** Fibre `grill-with-docs` and run it until its frontier is empty and the user confirms shared understanding.
4. **Spec.** Pick a short kebab-case Feature slug. Fibre `to-spec`; publish to `.orchestrator/features/<slug>/spec.md`.
5. **Tickets.** Fibre `to-tickets`; publish to `.orchestrator/features/<slug>/issues/`. Extend every Ticket per [reference/ticket-format.md](reference/ticket-format.md), drawing Owns inside the Weave map's Component paths. Write `**Type:**` on every Ticket: `code`, `infra`, `data` or `doc`, or a list such as `code, infra` when its Owns covers Components of several Types; it decides the Ticket's checks. A Ticket that takes over an External Ticket gets `**Source:** <path of that issue>`; leave the original file untouched (ADR-0007). Done when every acceptance criterion has a Test contract line, and each Type the Ticket lists has a check line of that Type. In a workspace (`pattern` prints `workspace ·`), each Ticket names its one repo in `**Repo:**`. When `pattern` prints `machine` lines, add `**Needs:**` per ticket-format.md to a Ticket with a criterion that needs a GUI or the user's own eyes.
   - **Proofs.** Run `loom thread <slug> --proofs` and ask the user which of its offers to take, with their token costs; record each yes per ticket-format.md. Offers it marks `proposed` (high token mode) are recorded unless the user drops them.
   - **New Components.** A Component the plan adds goes in the Weave map as `planned`, with one folder of its own (`billing/**`). `loom draft` then makes that folder with an `AGENTS.md` Context file inside it (ADR-0015). Never move existing code to fit this.
   - **Pipeline.** Run `loom pipeline`. When it prints `offer:`, propose one more Feature, **Pipeline**, blocked by every other Feature: a GitHub Actions workflow (start from `loom pipeline --template`) that runs the suite and every Proof and journey. Say it is built last because it needs the finished tests, and that the Release checklist goes in each PR's description. Record the answer with `loom pipeline --decide planned|later|declined`; a planned Pipeline is drafted with steps 4–6 like any Feature.
6. **Thread.** `loom thread <slug>`; fix every problem it lists until it passes: split any Size L, and any Ticket that fits no Harness (into XS when only a small-window Harness can take it), or pin one with `**Harness:**`.
7. **Approve.** Show the user one table (ID, title, Type, Size, Risk, Blocked by, Owns, and the Harness, and Machine if any, `thread` routed it to), which Tickets can run in parallel, and the `Token mode:` line from `pattern`. On their yes, `loom thread <slug> --approve`. Under `autonomy = "autonomous"`, approve without asking.
8. **Close.** `loom pattern`. Tell the user the plan is ready (an open dashboard announces it) and that `/weave-run` starts the work.
