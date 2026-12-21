# herdr (herdr-core, `hc`)

What weave uses it for: a Host. When herdr's server is running, loom starts the Harness's interactive CLI in an `hc` terminal in weave's own worktree, waits until it is ready, and sends it the Brief. Tested 2026-12-13 with `hc` 0.1.23: OpenCode ran a whole Ticket this way.

herdr's current release is **herdr-core**, CLI `hc` (also installed as `herdr-core`). It is not `herdr`, the older terminal multiplexer, whose `workspace` / `agent start` / `agent prompt` commands loom used before; loom no longer supports that one (hc manual: `hc --skill`).

## What loom calls

All in `skills/weave/scripts/harness.py`.

| Call | Where | Purpose |
|---|---|---|
| `hc server status --json` | `HOSTS["herdr"]["probe"]`, `host_running` | Is herdr up? JSON with `live`, `version`; exit 0 (trial). |
| env `HC_TERMINAL_ID` | `HOSTS["herdr"]["env"]`, `inside_host` | loom runs inside an hc terminal. |
| `hc run --bg --json --name <n> --cwd <wt> --outlive-parent <agent command…>` | `herdr_sequence` | Start the agent in the worktree; returns `{"address": "t5", …}` (trial). |
| `hc wait <n> --timeout 45 --json` (up to 3 times) | `herdr_sequence` | Until the agent is ready. |
| `hc send <n> <brief> --json` | `herdr_sequence` | Paste the Brief and press enter; `{"started": true}` (trial). |

The agent command comes from `agent_argv`: the Harness's CLI (`HOSTS["herdr"]["ids"]`, e.g. `codex`, `opencode`, `claude`) and its model. The sequence runs in a detached helper (`harness.py herdr-launch`), because waiting can take a minute.

## Confirmed by the trial (2026-12-13)

- `hc wait`'s `ended: true` means the *wait* ended, not the program. An agent at its prompt gives `reason: "status"`, `status: "idle"`; a program that quit gives `reason: "exit"` with `exit_code`. A wait that runs out gives `reason: "timeout"` (a check-in, not a failure).
- `hc send` to a ready agent pastes multi-line text and submits it.
- hc recognises the agent (`status.app: "opencode"`, `state: working`) even when it is started through `env …`.
- OpenCode 2.x has no model flag in its TUI. loom passes the model as `env OPENCODE_CONFIG_CONTENT={"model": …} opencode --standalone`; `--standalone` gives it a private server that reads that config (without it, the TUI joins OpenCode's shared background service).
- Names: 1–32 of `a-z 0-9 - _` (`hc run --help`). `harness.py:herdr_name` keeps loom's name when it fits, else shortens it with a hash.


## Session state and cleanup (v0.15)

- `hc get <name> --json` gives `state` (`live` while running), `status` (`idle`, `working`, `done`, `blocked`, `error`, or null for plain programs), `turn` and `exit_code` (hc 0.1.23, read 2026-12-13). `loom wait` counts an exit code or a non-live state as ended, `blocked` / `done` / `error` / `idle` after its first turn as stopped (`harness.py:session_state`).
- `loom bind` runs `hc kill <name>` then `hc rm <name>` for each terminal loom started for the Ticket (`harness.py:herdr_close`).
- A child started with `hc run` types notes into its parent terminal when it finishes, blocks, errors or exits, and `hc wait --children any` waits on them (`hc wait --help`, `hc --skill`). An Orchestrator running in an hc terminal can use that instead of `loom wait`, then `loom collect`.
## Gotchas

- Run agents interactively, never in a one-shot print mode, so people can watch and steer them (hc manual).
- A send to an agent that is still booting can be dropped: wait first (hc manual). loom does.
- The agent's terminal stays after the Handover; `hc kill <name>` and `hc rm <name>` clear it. loom does this at `loom bind` from v0.15.
- Permission prompts in the agent's TUI show as `status: blocked`; someone has to answer them in herdr.

## Sources

- `hc --help`, `hc run --help`, `hc wait --help`, `hc --skill` (hc 0.1.23, read 2026-12-13).
- herdr docs for the older `herdr` CLI: agent automation, agent skill file (read 2026-12-12), and https://github.com/herdrdev/herdr/blob/master/skills/herdr/SKILL.md (read 2026-12-13).

## Machines (read 2026-12-18, for ADR-0023)

Read from `hc machine --help`, `hc machine add --help`, `hc connect --help`, `hc run --help` and `hc --skill` (hc 0.1.23). Not yet tried against a real second computer; the v0.21 trial does that.

- **Hub and spokes.** The computer that runs `hc machine add <target>` is the hub. `<target>` is anything `ssh` reaches: `vps`, `user@10.0.0.7:2222`, or a Host from `~/.ssh/config`. The hub runs `ssh <target> hc connect` and speaks hc's protocol over stdin/stdout. `--via '<command>'` replaces ssh with any command that passes bytes both ways and asks nothing, for example `fly ssh console -a app --pty=false -C`, or WSL. A `--via` Machine needs `--name`.
- **Who connects.** Only the hub opens connections. Workers never talk to each other or to the hub. Each worker runs its own hc core, which owns its terminals; they keep running when the hub disconnects, or after `machine rm`.
- **Addresses** look like `<machine>/t7`. They work with `hc wait`, `hc send`, `hc get` and `hc wait --children`.
- **Remote commands:**
  - `hc run --on <m> [--cwd <dir>] <argv>` starts a terminal there, and `--bg` starts it in the background. Remote paths start at that machine's home unless `--cwd` is set.
  - `hc exec --on <m> --cwd <dir> <cmd>` runs a short command and returns its exact output, without a terminal.
  - `hc file read|write|edit --on <m> <path>` reads and writes files there. `file edit` applies all its replacements or none.
- **Upkeep:**
  - `hc machine add --install` (or answering yes in a terminal) copies this hc there. `hc machine update` replaces it and restarts the core, and its terminals keep running.
  - A failed SSH login shows `needs_login` and is retried slowly, up to every 10 minutes. `hc machine login <name>` reconnects now.
  - `--temp` marks a short-lived sandbox Machine.
- **Linux.** hc tries to enable systemd lingering so terminals outlive the login, and `machine add` warns if it can't.
- **On the test Mac,** `hc machine ls --json` gave `{"machines":[]}` (2026-12-18).

Settled from `hc schema --json` (every API method and result as JSON Schema; 0.1.23, read 2026-12-20):
- `machine.list` → `{"machines": [MachineView]}`. Each has `name`, `target` (an SSH target, or a command when `via` is true), `state` (`connecting`, `connected`, `needs_login` or `unreachable`), `why`, `since_ms`, `host`, `version`.
- `machine.exec` → `ExecResult`: `code` (null when a signal ended it), `stdout` and `stderr` in base64 (first 8 MB and 1 MB), `timed_out`, `truncated`. `hc exec --json` exits 0 even when the program failed (tried locally).
- `file.read` gives text only; other files fail with `not_text` and the hint "for bytes: hc exec cat".
- Errors are `{"error": {"kind", "message", "hint"}}`. An unknown Machine is `machine_unknown` (exit 4) and a missing terminal `not_found` (exit 3), both tried locally.

Unconfirmed until the trial (`docs/proposals/machines-trial.md`):
- what `hc get <machine>/tN --json` gives while the hub can't reach that worker; the schema lists only `not_found` and `machine_unknown` for it
- that git over SSH works with every form of `target`
