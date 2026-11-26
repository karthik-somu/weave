---
name: weave-status
description: Show weave progress, the repo's existing plans and its Weave map, recover interrupted work, and offer the next step.
disable-model-invocation: true
---

# Weave: status

`loom` means `python3 <this skill's base directory>/../weave/scripts/loom.py`.

1. **First pass.** If `.orchestrator/weave-map.md` does not exist, ask once: "Map this repo and read its plans? One sub-agent reads it once (standard detail; say *full* for large repos)." On yes, do the pass per [../weave/reference/mapper.md](../weave/reference/mapper.md), writing both files. If the user says no and the repo has no `.orchestrator/`, tell them to start with `/weave <objective>` and stop.
2. **Recover.** `loom rethread`. It pauses any Ticket whose Claim went stale (never fails it) and rebuilds the indexes.
3. **Read.** `loom pattern`.
4. **Show.** `loom tapestry --show`. It opens the dashboard in the user's own browser, since built-in harness browsers often can't load local files. Pass the printed link on to the user.
5. **Report.** Per Feature: one line of progress, then only the Tickets that are in flight, waiting on verification, blocked, or recovered. Then one line per External plan and one for the progress digest, each with its in-progress items. Then the `next` list.
6. **Offer.** Ask about the top `next` item only:
   - `dispatch` / `verify` / `integrate` / `recover` → on yes, follow `../weave-run/SKILL.md`.
   - `approve plan` → show the plan table from the Feature's Tickets; on yes, `loom thread <slug> --approve`.
   - `blocked` → show the snag reason and the latest rework notes; ask how to proceed.
   - `open a PR` → on yes, open a PR from `weave/<slug>` to the base branch. The merge stays the user's.
   - `weave map` or `progress` (stale or missing) → on yes, refresh it per [../weave/reference/mapper.md](../weave/reference/mapper.md).
   - nothing else to do and External plans exist → offer `/weave` to take over chosen External Tickets.
