# Hermes Kanban

The question: could weave use Hermes Agent's Kanban board as a Host, so that an Orchestrator running inside Hermes sends a Ticket's Brief through the board to Codex or another CLI, in weave's own worktree, with loom still the single record? Or use the board as a one-way mirror? Read 2026-12-13 against Hermes Agent v1.0.3 (2026.9.24), installed by git at `~/.hermes/hermes-agent` (`hermes --version`). Nothing was created or dispatched.

**Answer: not a Host for Codex or other CLIs, and not worth running as a mirror.** Every Kanban worker is a Hermes agent profile. A board can't hand a task straight to Codex, Claude Code or OpenCode: Hermes's own docs say an "external CLI worker lane" is "not yet a paved path". Building one means writing a plugin `spawn_fn` (docs: kanban-worker-lanes). The one route that could work is narrower: a Host for the **Hermes Harness itself**. That would replace `hermes acp`, which failed in the 2026-12-13 trial (`acp.md`). It may be worth a trial later.

## What it is

- A durable task board that all Hermes profiles share. Each board is one SQLite file: `~/.hermes/kanban.db` for `default`; other boards have their own DB and workspace tree (`hermes kanban --help`, `hermes kanban boards --help`; the file exists on this machine). Tables include `tasks`, `task_runs` (one row per attempt, with summary, metadata and log path) and `task_events` (docs: kanban.md, kanban-worker-lanes.md).
- Statuses: `triage, todo, ready, running, review, blocked, scheduled, done, archived` (`hermes kanban list --help`).
- Three ways in, all through the same `kanban_db` layer (docs: kanban.md):
  - the CLI, `hermes kanban <verb>`. Verbs include `create, list, show, assign, claim, comment, complete, block, request-review, unblock, dispatch, watch, tail, runs, log, context, set-model, link, boards`, and most take `--json` (`hermes kanban --help`);
  - the agent tools `kanban_show/list/create/complete/block/request_review/request_changes/heartbeat/comment/attach/link/unblock/schedule` (source: `tools/kanban_tools_schemas.py`);
  - a dashboard REST API under `/api/plugins/kanban/`, protected by the dashboard's session token (docs: kanban.md "REST surface").
- Not the same as Hermes's `delegate_task`, which runs anonymous Hermes children inside the calling Session. Kanban runs named profiles as separate processes, and they survive restarts (docs: kanban.md "Kanban vs. delegate_task").

## Create, assign, model, folder

- Create a task with `hermes kanban create <title> --body-file <path|-> --assignee <profile> --workspace <ws> [--branch b] [--model m --provider p] [--max-runtime 2h] [--idempotency-key k] [--goal] --json` (`hermes kanban create --help`).
- **The assignee is a Hermes profile.** The dispatcher runs in the gateway (default tick 60 s; `hermes kanban dispatch` runs a single pass by hand). It claims ready tasks and starts one worker per task (docs: kanban.md "Gateway-embedded dispatcher"). The docs say the worker runs `hermes -p <profile> chat -q`. The installed code instead starts `python -m hermes_cli.kanban_worker_client`, which hands the claim to the profile's owner process (source: `hermes_cli/kanban_db_dispatch.py:2470`, `hermes_cli/kanban_worker_client.py:1`). Docs and code disagree.
- An assignee that is not a profile is a "control-plane lane", for example a Claude Code terminal. The dispatcher skips its tasks (`skipped_nonspawnable`), and the outside process is expected to pull them with `claim` (source: `kanban_db_dispatch.py:91,1902`).
- **Codex and other CLIs** can only be reached indirectly:
  - A Hermes worker runs `codex exec` through its terminal tool, using the bundled `codex` / `claude-code` / `opencode` skills (source: `skills/autonomous-ai-agents/codex/SKILL.md`).
  - Or a profile uses the optional Codex app-server runtime, which covers OpenAI and Codex models only (docs: codex-app-server-runtime.md).
  - A native CLI lane needs a plugin `spawn_fn`. Proposal issue #19931 is still open, and the Codex PR #19924 was closed without merging (docs: kanban-worker-lanes.md).
- **Model:** `--model` / `--provider` pin the worker's model for that task only, without changing the profile (`create --help`, `set-model --help`).
- **Folder** (source: `hermes_cli/kanban_db_workspace.py:780`):
  - `scratch` (the default) is deleted when the task completes.
  - `dir:<abs path>` uses an existing folder as-is. This is the fit for weave's worktree.
  - `worktree:<path>` reuses an existing linked worktree only if it is on the task's branch (default `wt/<task-id>`). Otherwise Hermes makes its own under `<repo>/.worktrees/<id>`.
  - The worker's cwd and `TERMINAL_CWD` are set to the workspace (source: `kanban_db_dispatch.py`, worker env block).
- **Permissions:** workers run unattended. With `approvals.single_query_mode: deny`, a command that needs approval is denied rather than asked about. Workers can't merge PRs, publish or push to `main` (docs: kanban.md ~l.1357). Which shell commands need approval depends on each profile's config (unconfirmed for weave's commands).

## Completion and reporting back

- Each run has to end with exactly one of `kanban_complete(summary, metadata)`, `kanban_request_review`, or `kanban_block`. A worker that exits without one is counted as `crashed`. Runs that time out or hit the failure limit end as `timed_out` or `gave_up` (docs: kanban-worker-lanes.md).
- How the parent finds out:
  - A gateway, TUI or Desktop chat that creates a task is subscribed by default to its completion and block events ("notify+wake").
  - A task created from the CLI or a script is not subscribed (docs: kanban.md; source: `tools/kanban_tools.py:1221-1290`).
  - Scripts poll `hermes kanban show <id> --json` or `runs <id> --json`, or follow `hermes kanban watch --kinds completed,blocked,gave_up,crashed,timed_out`.
  - Worker logs are at `<board-root>/logs/<id>.log` (`hermes kanban log <id>`).
- **Descendant fence:** shell children of a Kanban worker (which would include a `loom` run inside it) are not allowed to change the board. They can still read it (docs: kanban-worker-lanes.md "Descendant process scope").

## Can loom script it?

Yes. Everything is a CLI verb with `--json`, and loom doesn't need to be inside a Hermes Session to call it. Dispatch only happens while a gateway is running: `hermes gateway status` shows one on this machine, and the board here is empty with the single profile `default` (`hermes kanban assignees`).

## Fit for weave

- **Host for Codex or another CLI: no.** The board can't start those CLIs itself. Going through a Hermes worker that shells out to `codex exec` stacks two agents, two models and two approval systems for a single Ticket. That's worse than loom's existing Codex routes (`codex.md`) and the T3 Code, Orca and herdr Hosts.
- **Host for the Hermes Harness: possible, untested.** loom would call:
  1. `hermes kanban create "<ticket title>" --body-file <brief.md> --assignee <profile> --workspace dir:<wt> --model <m> [--provider <p>] --idempotency-key weave-<ticket> --max-runtime <cap> --json` (returns the task id);
  2. `hermes kanban show <id> --json` until the status is `done`, `blocked` or `review` (or watch as above).

  The Brief would still tell the worker to do its Handover with `loom` in the worktree, the same as every other Harness, so loom stays the record. The Kanban card only says whether the run ended.
- **Mirror: little value.** loom could create cards assigned to a non-profile name such as `weave` and close them with `complete --result`. Those cards are never dispatched, and after 30 min `hermes kanban diagnostics` raises a `stranded_in_ready` warning about them (docs: kanban-worker-lanes.md). It would be a second board to keep in sync, for nobody but Hermes's dashboard.


## Built in v0.15 (ADR-0019)

loom uses the board as a Host for the Hermes Harness only, when `"hermes"` is in `[run] hosts` and `hermes gateway status` says the gateway is running (`harness.py:HOSTS["hermes"]`, `launch_hermes`):
- `hermes kanban create "<ID> <role>" --body-file <brief> --assignee <profile> --workspace dir:<wt> [--model m] --idempotency-key weave-<agent> --json`; the task's `id` comes back in the JSON (source: `hermes_cli/kanban.py`, `_task_to_dict`).
- `loom wait` reads `hermes kanban show <id> --json`: `task.status` `done`/`archived` or a last run `crashed`/`timed_out`/`gave_up` is ended; `blocked`/`review` is stopped (source: `_cmd_show`).
- The worker reports by writing `.weave/handover.md` in the worktree, like every Harness; it runs no `loom`, so the descendant fence and loom's own commands are no longer a concern. In the trial (2026-12-13, Hermes v1.0.3, profile `default`) a kanban worker ran the tests, committed on the Ticket branch and wrote its note with no approval prompt, so `"hermes"` is in the default `[run] hosts` (after herdr, which can also run Hermes). A kanban Reviewer wrote its verdict note while its card still showed `running`: the board is not the record.
## Unconfirmed

- ~~Whether a Kanban worker in a `dir:` workspace may run `loom` (or `git`) without an approval prompt that ends in deny.~~ Settled for `git` by the v0.15 trial (it may, with the `default` profile); workers no longer run `loom`.
- Whether `complete` from a process that doesn't hold the claim needs `--force` when the task was claimed with `hermes kanban claim` (the help hints at a live-claim guard).
- How loom would detect from the env that it's running inside Hermes. `KNOWN["hermes"]["env"]` uses `HERMES_AGENT`; workers set `HERMES_KANBAN_TASK` and `HERMES_PROFILE` (source: `kanban_db_dispatch.py`). Not checked inside a live Session.
- Whether the docs' description of how a worker is started (`hermes -p … chat -q`) matches the installed owner-client path at run time.

## Sources

- `hermes --help`, `hermes kanban --help`, and `--help` for `create, assign, claim, complete, dispatch, show, list, watch, runs, context, set-model, boards, block, request-review`; also `hermes kanban boards list`, `assignees`, `list --json` and `hermes gateway status` (v1.0.3, 2026-12-13).
- Source under `~/.hermes/hermes-agent` (commit 0d1146454c): files cited above.
- Docs: https://hermes-agent.nousresearch.com/docs/user-guide/features/kanban (now served from hermesagent.com) and `kanban-worker-lanes`, `codex-app-server-runtime`, `delegation`. Read 2026-12-13 from the site and from the matching files under `apps/docs/content/en/user-guide/features/` in the installed repo.
