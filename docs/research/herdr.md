# herdr

What weave uses it for: a Host. When herdr is running, loom opens a herdr workspace in weave's worktree, starts the Harness's CLI there, and types the Brief into it. All facts here are from the docs and not yet tested; the user will test herdr next.

## What loom calls

All in `skills/weave/scripts/harness.py`.

| Call | Where | Purpose |
|---|---|---|
| `herdr status` | `HOSTS["herdr"]["probe"]`, `host_running` | Is herdr up? Exit 0 = running. |
| `herdr workspace create --cwd <wt> --label <agent> --no-focus` | `herdr_sequence` | Make a workspace; loom reads the pane id from `.result.root_pane.pane_id` (or `.id`). |
| `herdr agent start <agent> --kind <kind> --pane <pane> [-- <model flag> <model>]` | `herdr_sequence` | Start the Harness CLI in that pane; the model flag comes from the profile's `model_flag` (`model_args`). |
| `herdr agent prompt <agent> <brief>` | `herdr_sequence` | Type the Brief and Enter. |
| env `HERDR_ENV` | `HOSTS["herdr"]["env"]`, `inside_host` | Detects that loom runs inside a herdr pane. |

`launch_herdr` runs the sequence in a detached helper (`harness.py herdr-launch ...`), because `agent start` blocks until the agent is ready. Output goes to the Session log.

Kinds (`HOSTS["herdr"]["ids"]`): `claude`, `codex`, `opencode`, `agy` (Antigravity), `gemini`, `hermes`, `copilot`, `cursor`, `kiro`.

## From the docs (untested)

- `workspace create` prints JSON with `.result.workspace`, `.result.tab`, `.result.root_pane`; the pane id is `.result.root_pane.pane_id` (herdr agent-automation docs).
- `agent start` needs an existing pane at its shell prompt; arguments after `--` go unchanged to the agent's executable (agent-automation docs).
- `agent start` returns only once the agent is detected and ready; default wait 30 s, `--timeout` 3000-300000 ms. If the agent shows a dialog at startup it returns `agent_not_ready` (agent-automation docs).
- All of loom's kinds are in the supported list (agent-automation docs).
- `agent prompt` submits the text plus Enter, using bracketed paste when the terminal has it; it returns `agent_blocked` without typing if the agent shows a dialog (agent-automation docs).
- Errors print JSON to stderr and exit 1; bad CLI syntax exits 2 (agent-automation docs).
- herdr sets `HERDR_ENV=1` in its panes (herdr agent-skill docs).

## Where the docs disagree with loom's code

1. **`herdr status` is not documented** in the pages read (agent-automation and agent-skill docs). If it doesn't exist, the probe always fails and loom never uses herdr.
2. **Agent names must match `[a-z][a-z0-9_-]{0,31}`** (agent-automation docs). loom names agents like `implementer-<feature>-<num>-d<n>` (`loom.py` around line 2887), which can pass 32 characters for a long Feature name, and `agent start` would then refuse.

## Gotchas

- A trust or login dialog at startup makes `agent start` fail with `agent_not_ready`; the helper then stops and the Brief is never sent.
- `agent prompt` without `--wait` returns once submitted; loom relies on the Session reporting through loom, not on herdr's state.
- The Brief is one argv string typed into a TUI; a very long Brief may be slow to paste or hit argv limits.
- `agent read --lines N` on full-screen agents (Claude Code, OpenCode) scrolls their alternate screen and only works while idle (agent-automation docs). loom doesn't read, but a person debugging might.
- A pane id changes if the pane is moved; agent names stay valid (agent-automation docs).

## What to check when testing

- `herdr status`: does it exist, and does it exit non-zero with herdr closed.
- `workspace create ... --no-focus` output: is the pane id at `.result.root_pane.pane_id`.
- `agent start` for `claude`, `codex`, `opencode` with `-- --model X` / `-- -m X`: is the model applied.
- A long Feature name: does the agent name exceed 32 characters and get refused.
- First run in a new worktree: does Claude Code's folder-trust dialog block `agent start`.
- A multi-line Brief through `agent prompt`: does it arrive whole and submit once.
- The Session reports back through loom and `loom wait` wakes.

## Sources

- herdr docs: Agent automation, Agent skill file (from herdrdev/herdr; read 2026-12-12).
