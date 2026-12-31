# A restored copy keeps its worktrees inside its own folder

**Status:** proposed

**Date:** 2027-01-01

**Decided in:** Ticket backup/04

**Superseded by:** ADR-0065

Worktrees that were outside the project are restored to `.weave-worktrees/` in the new folder, and `worktree_dir` in that copy's `.orchestrator/config.toml` is set to it (ADR-0060). The copied setting can name the original's worktree folder, which loom would then write in. The report says that the setting was changed; where git tracks the file, it shows as modified.
