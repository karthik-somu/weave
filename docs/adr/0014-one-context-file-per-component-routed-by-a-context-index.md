# One Context file per Component, routed by a Context index, so agents load only what a task needs

**Status:** accepted (2026-12-12)

**Amended by ADR-0028 (2026-12-21):** where the folder is the unit, which is an Area, the per-folder files `INDEX.md` and `DECISIONS.md` live in the folder itself. A code Component that isn't an Area keeps its Context file, as below.

Agents in any Harness should read the least they can. Every Component gets a **Context file** on the first run of `/weave` or `/unravel`, at no model cost: the existing Component guide file, whose Links section (Uses, Used by, Outside services, Changes together with, Tests, open Tickets) loom writes from code and `loom mend` keeps fresh. The prose sections are filled only when someone asks for a `guide`. Each Feature's records (spec, Tickets, handovers, checkpoints, verification) move under `features/<slug>/`, so one Session loads one Feature folder. `loom rethread` moves older repos over once.

loom generates a **Context index** in `weave-map.md`: one row per Component and open Feature, with name, purpose, path and freshness. loom owns only the Path and State columns. A user's "Load when" notes and extra rows for their own files are kept. A short routing block in the root `CLAUDE.md` or `AGENTS.md` (written by `loom warp`, or by `/unravel` after the user says yes) says: read the Weave map first, open only the Context files your task names, never load all of `.orchestrator/`, never open vendored files. weave's own briefs list the exact files.

## Considered options

- **A nested `AGENTS.md` in every code folder of an existing repo.** Harnesses load these automatically, but weave would write into code it did not create, a Component spanning two folders needs two files, and ADR-0008 keeps `/unravel` inside `.orchestrator/`. That layout is kept for projects weave builds from scratch (ADR-0015).
- **One file per folder.** Folders are not the unit the map names. Components are.
- **Hand-maintained dependency notes.** They drift. Links come from code.
