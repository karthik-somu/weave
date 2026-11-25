---
name: weave-status
description: Show weave progress, recover interrupted work, and offer the next step.
disable-model-invocation: true
---

# Weave: status

`loom` means `python3 <this skill's base directory>/../weave/scripts/loom.py`.

1. **Recover.** `loom rethread`. It pauses any Ticket whose Claim went stale (never fails it) and rebuilds the indexes.
2. **Read.** `loom pattern`. If no `.orchestrator/` exists, tell the user to start with `/weave <objective>` and stop.
3. **Report.** Per Feature: one line of progress, then only the Tickets that are in flight, waiting on verification, blocked, or recovered. Then the `next` list and the dashboard path `.orchestrator/dashboard.html`.
4. **Offer.** Ask about the top `next` item only:
   - `dispatch` / `verify` / `integrate` / `recover` → on yes, follow `../weave-run/SKILL.md`.
   - `approve plan` → show the plan table from the Feature's Tickets; on yes, `loom thread <slug> --approve`.
   - `blocked` → show the snag reason and the latest rework notes; ask how to proceed.
   - `open a PR` → on yes, open a PR from `weave/<slug>` to the base branch. The merge stays the user's.
