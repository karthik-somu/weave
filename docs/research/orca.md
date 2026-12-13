# Orca

What weave uses it for: a Host. When Orca is running and the user has agreed (`loom host orca --allow`), loom starts a Ticket's Session as an Orca agent in weave's own worktree. All facts here are from the docs and not yet tested; the user will test Orca next.

## What loom calls

All in `skills/weave/scripts/harness.py` unless noted.

| Call | Where | Purpose |
|---|---|---|
| `orca status --json` (or `orca-ide`) | `HOSTS["orca"]["probe"]`, `host_running` | Is Orca up? loom counts exit 0 as running. |
| `orca repo add --path <root> --json` | `orca_allow` (from `loom.py:cmd_host`) | Register the repo, once, after the user agrees. |
| `orca repo set --repo path:<root> --external-worktree-visibility show --json` | `orca_allow` | Show weave's worktrees (made with `git worktree add`) in Orca's sidebar. |
| `orca agent launch --agent <id> --worktree path:<wt> --model <m> --prompt <brief> --json` | `launch_orca` | Start one agent in an existing worktree. The Brief is passed as an argument. |
| `orca orchestration worker-start --agent <id> --model <m> --worktree path:<wt> --prompt <brief> --json` | `launch_orca` | Used instead only when `[host.orca] orchestration = true` and loom runs inside Orca. |
| env `ORCA_TERMINAL_HANDLE`, `ORCA_CLI_COMMAND` | `HOSTS["orca"]["env"]`, `inside_host` | Detects that loom runs inside Orca. |

Agent ids (`HOSTS["orca"]["ids"]`): `claude`, `codex`, `opencode`, `antigravity`, `hermes`, `copilot`, `cursor`, `goose`, `kiro`.

## From the docs (untested)

- `agent launch` starts a fresh agent in a worktree that already exists and takes `--prompt`, `--model`, `--effort` (orca-cli docs).
- Worktree selectors include `path:<absolutePath>`; `path:` also matches folder workspaces (orca-cli docs).
- `repo add --path` and `repo set --external-worktree-visibility show` are documented as written above (orca-cli docs, orca-worktrees docs).
- Agents open as a chat or a terminal per the user's Chat | CLI setting; the result says which in `result.launch.outcome.kind`, with the handle in `outcome.handle` (orca-cli docs).
- `orca agent installed --json` lists valid `--agent` ids on this host (orca-cli docs). Documented ids include `claude`, `codex`, `copilot`, `cursor`, `antigravity`, `muse`, `opencode`, `opencode2` (orca-orchestration docs).
- Orca injects the project's environment variables and secrets into each agent it starts (orca-secrets docs).
- Orchestration commands need Settings -> Experimental -> orchestration, and print `{"ok":true,"result":{...}}` with `--json`; failures exit non-zero with `error: <code>: <message>` on stderr (orca-orchestration docs).

## Where the docs disagree with loom's code

1. **`worker-start` needs `--task <taskId>`** in every documented example, and its `--worktree` takes `current`, `new-child` or `new-top-level`, not `path:` (orca-orchestration docs). loom passes neither a Task nor a documented worktree value. The orca-cli docs also say not to use `task-create` for plain handoffs. Expect loom's orchestration path to fail as written.
2. **`orca status --json` can exit 0 while Orca is not running**: the docs say it reports `result.app.running: false` (orch.md). loom treats any exit 0 as running.
3. **`--model` is honoured only for some agents**: Claude, Codex, Copilot, Cursor, Antigravity, Grok, Muse, Pi. OpenCode takes it only in an existing worktree when Orca can verify its CLI version; other agents use their own config (orca-orchestration docs). So `hermes`, `goose`, `kiro` may ignore or refuse loom's `--model`. Older Orca hosts refuse `--model` altogether (orca-cli docs).
4. **`hermes`, `goose`, `kiro` are not among the documented agent ids** (orca-orchestration docs). Unknown until `orca agent installed --json` is run.
5. **The executable**: the docs say to use `ORCA_CLI_COMMAND` when set, and on Linux outside Orca's terminals to use `orca-ide`, never bare `orca`, which is the GNOME screen reader (orch.md). loom tries `orca` first and only reads `ORCA_CLI_COMMAND` for detection. On Linux the probe could start the screen reader.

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
