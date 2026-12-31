# Every repo of a restored copy keeps its worktrees inside the copy

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket backup/04

**Evidence:** `skills/weave/scripts/backup_restore.py`

**Supersedes:** ADR-0060

A restored project keeps outside worktrees in `.weave-worktrees/`, and a repo in a group keeps its own in `<repo>.weave/` beside it. Any `worktree_dir` that leads out of the copy is changed to that, in the project's config, in a child repo's own config and under `[workspace.<name>]`. The report names each change; where git tracks the file, it shows as modified.
