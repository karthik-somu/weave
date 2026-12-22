# Home repos and department folders (read 2026-12-23)

Asked for: could weave's Hub work like Matt Pocock's setup, with shared context at the top, a coordinator there, and specialised agents per folder? Two separate ideas turned up.

## 1. Matt Pocock's Home Repo

Source: [The Home Repo Pattern](https://www.aihero.dev/the-home-repo-pattern) (updated 2026-11-12), read in full through a fetch agent. His X post about it couldn't be read.

- **Home** is one git repo with the skills, `AGENTS.md`, shared docs (coding standards, glossary, system-wide decisions) and tooling. The agent is started there.
- **Other repos** normally sit outside it. The home `AGENTS.md` has one pointer line per repo: its path and where to clone it from. Cloning them inside the home folder, gitignored, is given as an alternative.
- **Each repo** keeps what is true of it alone: its own `AGENTS.md`, build and test commands, and issue tracker.
- **Size:** about 20 repos works with one line each. For hundreds, pointers are grouped into a file per area.
- **Not in the article:** a coordinator agent, a tech or marketing lead, or an agent per folder.

## 2. Department folders with leads

Source: the text on [a Capitalix TV video page](https://capitalixtv.com/watch/how-matt-pocock-builds-claude-agent-teams-better-than-99). The video is locked and wasn't watched. The page credits the idea to Matt Pocock but links to nothing of his, so treat that as unconfirmed.

- The user sets direction, a `/chief-of-staff` command coordinates, and Tech and Marketing branches hand narrower tasks to specialist sub-agents.
- Folder names, context files, task tracking and limits aren't described.

## How Harnesses load context from parent folders

- **Claude Code** loads `CLAUDE.md` from the start folder and the folders above it ([memory](https://code.claude.com/docs/en/memory)). The docs name no stop at the git root, so a Hub's file should load in a Child repo (inferred, not tried). Skills and `.claude/agents/` are searched only up to the repository root ([skills](https://code.claude.com/docs/en/skills), [sub-agents](https://code.claude.com/docs/en/sub-agents)), so the Hub's likely don't load there.
- **Codex** starts at the project root, typically the git root, and walks down ([AGENTS.md guide](https://learn.chatgpt.com/docs/agent-configuration/agents-md), read as a summary). So a Hub's `AGENTS.md` likely isn't seen from a Child repo. Combined files are capped at 32 KiB by default.
- **On another Machine** there is no Hub folder above the worktree at all.

So shared context reaches every worker only if loom's brief names it.

## Weave today

| The idea | Weave's version | Gap |
|---|---|---|
| Home folder | the Hub, with Child repos inside it, gitignored (ADR-0011, ADR-0026) | none |
| Coordinator | the Orchestrator, run from the Hub | none |
| Shared context | the Hub's `AGENTS.md`, glossary and Decisions | a Child repo's brief names only that repo's rules (`repo_lines` in `loom.py`) |
| Folder context | Context files, Area indexes, the repo's `AGENTS.md` | none |
| Specialist per folder | roles by job only: implementer, test-author, reviewer, prover | no standing instructions, skills or model per folder |
| Tasks per folder | Tickets under the Hub's `features/`, each naming one repo | no view per repo or Area was looked for |
