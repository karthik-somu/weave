# dev-orchestrate

Weave is a persistent multi-agent development orchestrator, packaged as three agent skills plus `loom`, a state engine written in Python using only the standard library. You give it an objective. It turns that into small Tickets that each fit in one session, and every Ticket has its tests defined before any code is written. Sub-agents carry out the Tickets in parallel git worktrees. Their work is verified independently, then merged into a feature branch. Everything is recorded in the repo, so any session in any harness can pick up where the last one stopped.

## Commands

| Command | What it does |
|---|---|
| `/weave <objective>` | Grills you on the objective, then writes a spec, Tickets and Test contracts, and asks for your approval |
| `/weave-status` | Recovers interrupted work, shows progress, and offers the next step |
| `/weave-run` | Dispatches ready Tickets, verifies the work, and integrates it |

All three skills are user-invoked (`disable-model-invocation: true`). They cost no context until you type them.

## Install

```bash
./install.sh                    # symlinks into ~/.claude/skills
./install.sh ~/.agents/skills   # any other harness that reads SKILL.md folders
```

Requires git and Python 3.11+.

## How it works

- **Records**: everything lives in `.orchestrator/` inside the project. The ticket files and `events.jsonl` are the source of truth. `STATE.json` and `dashboard.html` are rebuilt from them by `loom` and are gitignored.
- **Matt Pocock skills**: `loom fibre <name>` fetches the current version from [mattpocock/skills](https://github.com/mattpocock/skills), caches it for 24 hours, and the orchestrator follows it inline. Planning uses `grill-with-docs`, `to-spec` and `to-tickets`. Implementation uses `tdd`, review uses `code-review`, and bugs go through `triage` and `diagnosing-bugs`.
- **Any harness**: if the harness has no native sub-agents, `loom shuttle <ID>` prints a self-contained brief you can paste into a new session in Codex, Cursor, OpenCode, Hermes or anything else that can run a shell command.
- **Dashboard**: `.orchestrator/dashboard.html` has Roadmap, Board, Graph, Agents and Verification tabs. It refreshes itself every 5 seconds.

`python3 skills/weave/scripts/loom.py help` lists the `loom` verbs, with the plain meaning of each.

## Docs

- [docs/DESIGN.md](docs/DESIGN.md): v1 design
- [GLOSSARY.md](GLOSSARY.md): vocabulary
- [docs/adr/](docs/adr/): records of the decisions that are hard to reverse

## Tests

```bash
python3 -m unittest discover -s tests -v
```
