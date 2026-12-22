# Research notes

Facts about outside tools that weave (`loom`) depends on, with what the trial confirmed and what is still open. Terms as in `GLOSSARY.md`. Design: `docs/proposals/multi-harness.md`, `docs/adr/0018-one-repo-dispatches-to-many-harnesses.md`.

| Note | About | Read |
|---|---|---|
| [t3-code.md](t3-code.md) | T3 Code as a Host: `t3 project`/`t3 thread` calls, instance ids | 2026-12-12, trial 2026-12-13 |
| [orca.md](orca.md) | Orca as a Host: `agent launch`, `worker-start`, repo setup (untested) | 2026-12-12/13 |
| [herdr.md](herdr.md) | herdr as a Host (`hc run`, `wait`, `send`); other Machines over SSH (`hc machine`, `--on`) | 2026-12-12, trial 2026-12-13, Machines 2026-12-18 and 2026-12-20 (`hc schema`) |
| [local-models.md](local-models.md) | Context windows from Ollama, llama.cpp, LM Studio (untested) | 2026-12-12/13 |
| [acp.md](acp.md) | Agent Client Protocol client in `acp.py` | 2026-12-12, trial 2026-12-13 |
| [codex.md](codex.md) | Codex's model catalog and how loom reaches Codex | trial 2026-12-13 |
| [hermes-kanban.md](hermes-kanban.md) | Hermes Kanban board: not a Host for Codex/other CLIs; a Host for Hermes itself from v0.15 | 2026-12-13 |
| [skydive.md](skydive.md) | Skydive (ChatGPT macOS app, no CLI or API) and the computer-use Harnesses weave can drive; evidence for ADR-0023 | 2026-12-18 |
| [deployment-diagrams.md](deployment-diagrams.md) | How C4, arc42, 4+1, cloud vendors and diagram tools show deployment next to architecture; evidence for ADR-0020 | 2026-12-15 |
| [home-repo.md](home-repo.md) | Matt Pocock's Home Repo, department folders with leads, and how Harnesses load context from parent folders | 2026-12-23 |

Each note lists where the docs disagree with what loom's code calls.
