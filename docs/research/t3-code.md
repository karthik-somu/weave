# T3 Code

What weave uses it for: a Host. When T3 Code is running, loom starts a Ticket's Session as a T3 thread in weave's own worktree, in any Harness T3 can drive (Claude Code, Codex, OpenCode, Antigravity, Cursor, Kiro).

## What loom calls

All in `skills/weave/scripts/harness.py` unless noted.

| Call | Where | Purpose |
|---|---|---|
| `t3 thread list --json` | `HOSTS["t3"]["probe"]`, `host_running` | Is a server up? Exit 0 = up. Non-zero = up unless the output contains `No running T3 Code server` (trial). |
| `t3 project add <wt>` | `launch_t3` | Register the worktree as a T3 project. A repeat add fails harmlessly. |
| `t3 thread start --provider <id> --model <m> --json <wt> -` | `launch_t3` | Start the thread; the Brief goes on stdin. Exit 2 is read as "waiting for an answer". |
| `t3 project remove <wt>` | `t3_forget`, called from `loom.py:bind_cleanup` | Drop the project after `bind`; on refusal loom says why once. |
| env `T3CODE_THREAD_ID` | `HOSTS["t3"]["env"]`, `inside_host` | Detects that loom runs inside a T3 thread. |

Inside T3 (`loom.py:hand_over`), loom does not launch: it tells the Orchestrator to call T3's `delegate_task` tool with the provider, model and worktree, and falls back to the two commands above.

Provider instance ids (`HOSTS["t3"]["ids"]`): `claudeAgent`, `codex`, `opencode`, `antigravity`, `cursor`, `kiro`. A profile's `hosts = { t3 = "..." }` overrides them.

## Confirmed by the trial (2026-12-13)

- Flags must come before the positional arguments; `-` reads the Brief from stdin (trial; the CLI source declares `project` and `message` as positionals, thread.ts).
- `t3 project add <wt>` is needed first (trial).
- Instance ids `opencode` and `codex` work (trial).
- `t3 thread list --json` fails outside a T3 project even with the server running (trial); the source explains it: `--project` defaults to `.` (thread.ts). With the server down it prints "No running T3 Code server uses <baseDir>..." (trial, thread.ts `ThreadServerNotRunningError`).
- `t3 project remove <path|id>` exists, but the server refused to remove a project that still has a thread: "The environment rejected the request (invalid_command)" (trial).
- Threads ran with full access; an OpenCode thread and a Codex (gpt-6-luna) thread each ran the whole loom procedure through to a Handover (trial).

## Unconfirmed

- `claudeAgent`, `antigravity`, `cursor`, `kiro` as instance ids: these are T3's default instance names, not tested. A user with several instances of one provider (e.g. two Claude accounts) has other ids (providers-claude docs, providers-codex docs).
- Whether `--json` without `--wait` ever exits 2 (see Gotchas).
- `delegate_task` taking an existing folder instead of making its own worktree (outside-agents docs say only that it can use "an isolated git worktree").


## Thread state (v0.15, read 2026-12-13 from the T3 Code desktop bundle's CLI)

- `t3 thread start --json` prints the launch result, which includes `threadId` (and `runId`); loom keeps the `threadId` (`harness.py:launch_t3`).
- `t3 thread show <id> --json` prints `{thread, messages, error}`; `thread` has `status`, `pendingRequestCount`, `providerInstanceId`, `model`, `worktreePath` (CLI source in the bundle). `loom wait` reads it read-only (`harness.py:session_state`): a pending request means stopped (waiting for an answer).
- Confirmed by the v0.15 trial (2026-12-13, T3 Code v0.1.15): `thread start --json` returned a `threadId` of the form `mcp:<uuid>`; `thread show <id> --json` gave `status: running`, `pendingRequestCount: 0`, `providerInstanceId: opencode`, the model, and `worktreePath: null` (the thread ran in the folder loom passed, not a T3 worktree). An OpenCode thread wrote its note and `loom wait` collected it. At `bind`, T3 again refused to remove the project while its thread exists (`invalid_command`).
- Unconfirmed: the full set of `thread.status` values. loom treats running/starting/pending/working/busy/streaming/queued as working, failed/error/cancelled/interrupted/archived/deleted/rolled_back as ended, and any other value (idle, ready, completed) as stopped at its prompt.
## Gotchas

- Exit code 2 means "waiting for an answer" only with `--wait`; loom does not pass `--wait` (outside-agents docs; thread.ts `waitFlag`). Without it, `thread start` prints the launch JSON and returns. loom used to read exit 2 as "waiting"; **fixed 2026-12-13**: any non-zero exit is now a failed launch (`launch_t3`).
- `--model` defaults to the project's default model; `--provider` should be passed with `--model` (thread.ts).
- `--option id=value` exists for reasoning effort (`reasoningEffort=high` for Codex, `effort=high` for Claude); loom does not use it (outside-agents docs).
- `--worktree <base-ref>` makes T3's own worktree; loom must not pass it, since weave owns the worktree (thread.ts).
- A delegated sub-agent never exceeds its parent thread's permission mode (subagents docs).
- T3 exports `T3CODE_THREAD_ID` to agents it runs (ProviderHost.ts `trackAgent`).

## Sources

- T3 Code docs: `cli.md`, `outside-agents.md`, `subagents.md`, `providers-claude.md`, `providers-codex.md`, `providers-opencode.md` (read 2026-12-12).
- T3 Code source: `thread.ts` (CLI `thread` commands), `ProviderHost.ts`, `ClaudeHome.ts` (read 2026-12-12).
- Trial, 2026-12-13 (see `docs/proposals/multi-harness.md`, Trial).
