# Projects weave builds from scratch get a folder and an in-place Context file per Component

**Status:** accepted (2026-12-12). ADR-0045 amends it for v0.32: Features last, and each round of work is a Change.

**Extended by ADR-0030 (2026-12-22):** a new project with no code gets Areas (ADR-0028) instead of Component folders, and a new code project's decisions go to a root ADR Area.

When weave plans a new project, each Component gets its own code folder, and its Context file lives inside it as `AGENTS.md`, with a one-line `CLAUDE.md` holding `@AGENTS.md`. Codex, Cursor and Claude Code load these automatically when an agent works in that folder, so routing needs no instructions at all. That is the most Harness-agnostic layout weave can give.

In an existing repo, Context files stay in `.orchestrator/unravel/` (ADR-0014). Where the file lives depends only on who created the folder. weave never moves, restructures or adds files to code it did not create. The file format is the same in both places, and loom finds either.

Features stay plan folders under `.orchestrator/features/<slug>/`, not code folders. Features are temporary and cut across Components, while Components are the code's lasting shape. A user who wants vertical slices makes each slice a Component.

When `/weave` plans a new project, or the first Feature in a repo without a pipeline, it also proposes a final **Pipeline** Feature (GitHub Actions running the suite, Proofs and Journeys as plain commands, so CI needs no weave install). The Release checklist goes into each PR's description, written by `/weave-run` with `loom checklist`. This Feature depends on every other Feature. The user can decline or postpone it, and weave records the answer.
