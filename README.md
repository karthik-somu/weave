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

## Acknowledgements

Weave stands on other people's work.

### Matt Pocock: [mattpocock/skills](https://github.com/mattpocock/skills) (MIT)

The planning, implementation, review and handover phases run Matt Pocock's skills. This repo does not bundle them. `loom fibre` downloads each skill from his repository when it is needed and follows it as written, so you always get his current version. Credit for these skills, and for the ideas behind them, belongs to Matt and the repository's contributors:

| Weave phase | Skill |
|---|---|
| Requirements interview, glossary, ADRs | `grill-with-docs` (`grilling` + `domain-modeling`) |
| Plans too big for one session | `wayfinder` |
| Spec and ticket breakdown | `to-spec`, `to-tickets` |
| Bug intake and diagnosis | `triage`, `diagnosing-bugs` |
| Test-first implementation | `tdd`, `implement` |
| Design spikes | `prototype` |
| Independent review | `code-review` |
| Session handover, deferred decisions | `handoff`, `to-questionnaire` |

Several parts of this repo adapt his material directly:

- **Ticket format.** Weave keeps his local-tracker ticket format and folder layout, moved from `.scratch/` to `.orchestrator/features/`, and adds its own fields.
- **Tracker doc.** The tracker doc that `loom warp` writes is adapted from his `issue-tracker-local.md`.
- **Domain docs.** `GLOSSARY.md` and `docs/adr/` follow the formats from his `domain-modeling` skill.
- **Skill writing.** The skill files were written following his `writing-for-agents` guidance.
- **Design process.** Weave's own design was settled in a `grill-with-docs` session.

That adapted material is used under the MIT License:

> Copyright (c) 2026 Matt Pocock
>
> Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

### Agent Skills

The skills use the open [Agent Skills](https://agentskills.io) `SKILL.md` format, which Anthropic introduced. That shared format is what lets the same skill folders load in Claude Code, Codex, Cursor, OpenCode and other harnesses.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

[MIT](LICENSE) © 2026 karthik-somu. Material adapted from Matt Pocock's skills remains © 2026 Matt Pocock under MIT; see [Acknowledgements](#acknowledgements).
