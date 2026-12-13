# Orca

What weave uses it for: a Host. When Orca is running and the user has agreed (`loom host orca --allow`), loom starts a Ticket's Session as an Orca agent in weave's own worktree. Tested 2026-12-13 with Orca 1.4.309: Codex ran a whole Ticket this way.

## What loom calls

All in `skills/weave/scripts/harness.py` unless noted.

| Call | Where | Purpose |
|---|---|---|
| `orca status --json` (`$ORCA_CLI_COMMAND`, else `orca`; on Linux `orca-ide`) | `HOSTS["orca"]["probe"]`, `host_running` | Is Orca up? Exit 0 and `result.app.running` not false. |
| `orca repo add --path <root> --json` | `orca_allow` (from `loom.py:cmd_host`) | Register the repo, once, after the user agrees. |
| `orca repo set --repo path:<root> --external-worktree-visibility show --json` | `orca_allow` | Show weave's worktrees (made with `git worktree add`) in Orca's sidebar. |
| `orca agent launch --agent <id> --worktree path:<wt> --model <m> --prompt <brief> --json` | `launch_orca` | Start one agent in an existing worktree. The Brief is passed as an argument. |
| env `ORCA_TERMINAL_HANDLE`, `ORCA_CLI_COMMAND` | `HOSTS["orca"]["env"]`, `inside_host` | Detects that loom runs inside Orca. |

Agent ids (`HOSTS["orca"]["ids"]`): `claude`, `codex`, `opencode`, `antigravity`, `copilot`, `cursor` (the documented ones).

## Confirmed by the trial (2026-12-13)

- Orca's CLI ships inside the app (`/Applications/Orca.app/Contents/Resources/bin/orca`) and is on PATH only after installing it or in Orca's own terminals. `host_bin` falls back to the app bundle on macOS.
- `orca status --json` gives `result.app.running` as the docs say.
- `orca agent installed --json` on this machine: `claude`, `codex`, `opencode`, `opencode2`, `pi`, `antigravity`, `hermes`. The docs' list missed `hermes`, so loom asks Orca (`orca_agents`) before routing there instead of trusting a fixed list.
- `repo add --path` and `repo set --external-worktree-visibility show` worked as written.
- Orca finds a new git worktree on its own a moment after loom makes it, and refuses `path:<wt>` until then ("orca failed (1): … List the exact values … with `orca worktree ps --json`"). loom now waits up to 15 s until `orca worktree ps --json` lists the path (`orca_sees`).
- `agent launch --agent codex --worktree path:<wt> --model gpt-6-luna --prompt <brief>` ran Codex on that model, and it reported through loom.

## From the docs

- `agent launch` starts a fresh agent in a worktree that already exists and takes `--prompt`, `--model`, `--effort` (orca-cli docs).
- Worktree selectors include `path:<absolutePath>`; `path:` also matches folder workspaces (orca-cli docs).
- `repo add --path` and `repo set --external-worktree-visibility show` are documented as written above (orca-cli docs, orca-worktrees docs).
- Agents open as a chat or a terminal per the user's Chat | CLI setting; the result says which in `result.launch.outcome.kind`, with the handle in `outcome.handle` (orca-cli docs).
- `orca agent installed --json` lists valid `--agent` ids on this host (orca-cli docs). Documented ids include `claude`, `codex`, `copilot`, `cursor`, `antigravity`, `muse`, `opencode`, `opencode2` (orca-orchestration docs).
- Orca injects the project's environment variables and secrets into each agent it starts (orca-secrets docs).
- Orchestration commands need Settings -> Experimental -> orchestration, and print `{"ok":true,"result":{...}}` with `--json`; failures exit non-zero with `error: <code>: <message>` on stderr (orca-orchestration docs).

## Where the docs disagreed with loom's code (fixed 2026-12-13)

1. **`worker-start` needs `--task <taskId>`** in every documented example, and its `--worktree` takes `current`, `new-child` or `new-top-level`, not `path:` (orca-orchestration docs). loom passes neither a Task nor a documented worktree value. The orca-cli docs also say not to use `task-create` for plain handoffs. Expect loom's orchestration path to fail as written. **Fixed:** loom always uses `agent launch`; `[host.orca] orchestration` is ignored, and `loom host` says so (`harness.py:launch_orca`).
2. **`orca status --json` can exit 0 while Orca is not running**: the docs say it reports `result.app.running: false` (orch.md). loom treats any exit 0 as running. **Fixed:** the probe reads `result.app.running` (`HOSTS["orca"]["running"]`, `host_running`).
3. **`--model` is honoured only for some agents**: Claude, Codex, Copilot, Cursor, Antigravity, Grok, Muse, Pi. OpenCode takes it only in an existing worktree when Orca can verify its CLI version; other agents use their own config (orca-orchestration docs). So `hermes`, `goose`, `kiro` may ignore or refuse loom's `--model`. Older Orca hosts refuse `--model` altogether (orca-cli docs). **Fixed:** `--model` goes only to agents in `ORCA_MODEL_AGENTS`; for others the launch prints a note that Orca uses the agent's own model setting.
4. **`hermes`, `goose`, `kiro` are not among the documented agent ids** (orca-orchestration docs). Unknown until `orca agent installed --json` is run. **Fixed:** `hermes`, `goose` and `kiro` are dropped from Orca's ids, so loom routes them elsewhere; a profile can still name one with `hosts = { orca = "…" }`.
5. **The executable**: the docs say to use `ORCA_CLI_COMMAND` when set, and on Linux outside Orca's terminals to use `orca-ide`, never bare `orca`, which is the GNOME screen reader (orch.md). loom tries `orca` first and only reads `ORCA_CLI_COMMAND` for detection. On Linux the probe could start the screen reader. **Fixed:** `host_bin` tries `ORCA_CLI_COMMAND` first, and on Linux only `orca-ide`.


## Orchestration workers (v0.15, read 2026-12-13 from `orca orchestration worker-start --help`, Orca 1.4.309)

- `worker-start` now takes `--spec <text>` or `--spec-file <path|->` instead of `--task`; "With --spec and no bound Run, a coordinator gets a new Run bound to it". So no Orca Task is needed first.
- `--worktree` takes any selector, including `path:<path>` ("Worktree selector such as … path:<path>, or active/current"). Current and existing worktrees never rerun setup.
- loom uses it only when the Orchestrator runs inside Orca, in a terminal (`ORCA_TERMINAL_HANDLE`) or an agent chat (`ORCA_AGENT_SESSION_ID`): `orca orchestration worker-start --spec-file <brief> --worktree path:<wt> --agent <id> [--model m] --task-title "<ID> <role>" --json` (`harness.py:launch_orca`). Any refusal falls back to `agent launch`, with a note.
- `orca orchestration worker-show --dispatch <id> --json` is what `loom wait` reads; `observation.agentWait` non-null means the worker is waiting on a human (help text).
- v0.15 trial (2026-12-13, Orca 1.4.309): run from a Session the user started in Orca, `loom shuttle` used `agent launch`, not `worker-start`: loom tries a worker only when `ORCA_TERMINAL_HANDLE` is set, and that Session evidently didn't have it (an agent Orca runs may not get it). The OpenCode agent wrote its note and `loom wait` collected it. An agent Orca runs as a chat carries `ORCA_AGENT_SESSION_ID`, `ORCA_STRUCTURED_SESSION=1` and `ORCA_CLI_COMMAND`, not `ORCA_TERMINAL_HANDLE` (`env` in that Session). `worker-start --from` defaults to "the current chat session or ORCA_TERMINAL_HANDLE" (help), so loom now also starts workers when `ORCA_AGENT_SESSION_ID` is set.
- Confirmed live (2026-12-13): from an Orca agent chat (`ORCA_AGENT_SESSION_ID`), `worker-start --spec-file … --worktree path:<wt> --agent claude --model sonnet` started a supervised Claude Code worker in weave's worktree; it committed and wrote its note, and `loom wait` collected it. The receipt carries `dispatchId` (`ctx_…`); `worker-show --dispatch <id> --json` gives `result.state` (`succeeded` when done), `stage` (`settled`), `liveness`, `activity`, `waitingOnHuman` (`unknown` when Orca can't tell) and `autoReleaseAt`. loom reads `state`, and `waitingOnHuman` as stopped.
- Unconfirmed until a trial with Orca running: the receipt field holding the Dispatch id (loom reads `dispatchId`, `dispatch_id`, else the first `id`), the status words worker-show uses for a finished worker (loom treats settled, finished, succeeded, failed, completed, stopped, released, abandoned as ended), and whether the coordinator is woken without the worker sending `worker_done`.
## Gotchas

- `runtime_unavailable` is usually transient while Orca restarts; retry after a few seconds (orch.md).
- Never run `orca open` to retry; it pulls Orca's window over the user's work (orch.md).
- A long Brief goes in argv (`--prompt`); very long Briefs could hit the OS argument limit.

## What to check when testing

- `orca status --json` with Orca closed: exit code and `result.app.running`.
- `orca agent installed --json`: which ids exist; is `claude` right for Claude Code; are `hermes`, `goose`, `kiro` there.
- `loom host orca --allow` on a repo already added: does the "exist" check catch the error text.
- `agent launch --worktree path:<wt>` on a weave worktree before and after `repo set ... show`.
- `--model` with Codex, Claude Code and OpenCode: does the receipt show the model as effective.
- Whether the Session reports back through loom (Handover) and `loom wait` wakes.
- The orchestration path (`worker-start`) only after reading `orca skills get orchestration`; it likely needs a Run and Task first.

## Sources

- Orca docs/skills from github.com/stablyai/orca: `orca-cli` skill, `orchestration` stub (orch.md), Orchestration, Worktrees, Skills, Secrets and environment pages; repo file tree (read 2026-12-12, orca-cli and orch.md re-read 2026-12-13).
