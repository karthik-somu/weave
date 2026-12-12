---
name: weave-run
description: Act on weave's state: recover interrupted work, approve plans, dispatch ready Tickets, verify and integrate them.
disable-model-invocation: true
---

# Weave: run

You are the **Orchestrator**. `loom` means `python3 <this skill's base directory>/../weave/scripts/loom.py`. A sub-agent's report is a claim, never evidence: only `loom` records and your own checks count.

## Loop

Repeat until nothing is dispatchable, awaiting verification, or verified-but-unbound:

1. **Rethread.** `loom rethread`. It pauses any Ticket whose Claim went stale (never fails it), and its `next` list says what is waiting:
   - `approve plan` → show the plan table from the Feature's Tickets (ID, title, Size, Risk, Blocked by, Owns); on yes, `loom thread <slug> --approve`.
   - `blocked` → show the snag reason and the latest rework notes; ask how to proceed.
   - nothing to dispatch, verify or integrate → say so and stop; `/unravel` shows the repo and its plans.
2. **Verify** every `AWAITING_VERIFICATION` Ticket (below).
3. **Bind** every `VERIFIED` Ticket: `loom bind <ID>`. A conflict or suite failure returns it to `REWORK` on its own.
4. **Dispatch.** `loom shuttle --frontier` lists what may start now. For each ID, `loom shuttle <ID>` prints a brief. Hand it over by tier:
   - **native**: one background sub-agent per brief, all in one message, prompt = the brief verbatim, model = the one the brief names. Loom already made the worktree, so request no extra isolation.
   - **sequential**: become that agent yourself: follow the brief and its instructions file, then return to this loop.
   - **manual**: give the user each brief in its own code block to paste into a new Session in any harness, then stop until they say it is done.
5. **Wait** for sub-agents to finish, then loop. One that ended with its Ticket still `IN_PROGRESS` is handled by the next rethread.

## Verify

1. `loom inspect <ID>` runs the Verify commands and checks scope and deleted tests.
2. When `inspect` says a Prover is needed, dispatch one with the brief `loom inspect <ID> --proof --brief` prints (never the Implementer's model if another is available), then record it with `loom inspect <ID> --proof --note -`.
3. Machine checks (and any Proof) pass → `loom inspect <ID> --brief` and dispatch a **Reviewer** sub-agent with that brief, at `standard` tier and preferably a different model from the Implementer's. Record its verdict and findings: `loom inspect <ID> --review pass|fail --note -`.
4. `Risk: high` → show the user the diff summary and the review; record their answer with `--human pass|fail`.
5. Any failure → `loom darn <ID> --note -` with **actionable** rework notes: each defect, where (file:line), expected vs actual, and what to change. When darn reports an escalation, stop and bring the snag to the user.

## Guardrails

- **Scope change**: when a handover says the work needs files outside Owns or different criteria, ask the user (unless `autonomy = "autonomous"`), then edit the Ticket and note why under `## Comments`.
- **Setup failure**: `worktree setup failed` is about the environment, not the Ticket. Show it to the user, fix the cause, and run the same command again; never `darn` for it.
- **Context**: at about two-thirds of your own context, stop the loop and report; the next `/weave-run` resumes from the repo.
- **Done**: when a Feature is fully integrated and `loom pattern` shows no Feature Proof step left, run `loom checklist <slug>`. Tell the user `weave/<slug>` is ready, give its Must / Should / FYI counts, and offer to open a PR whose description includes `.orchestrator/features/<slug>/release-checklist.md`. In a workspace, `pattern` lists one PR per repo: open each from that repo's folder, to its own base. Merging to the base branch is always theirs. Offer to commit `.orchestrator/` records on the current branch.
