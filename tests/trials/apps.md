# Trial scripts for agents, copies, secrets and limits

Each script builds its own throwaway project and home folder inside `common.workspace()` and clears them at the end, also when interrupted. Every secret and key is made up.

Every script supports `--help` (which says what it uses of your plan) and `--set-up-only` (which builds the project and starts no agent). Any script that starts a real agent says so first and only starts it when `--real` is passed.

| Script | What it tries | Uses the plan | Example |
|---|---|---|---|
| `autorun.py` | small autorun with tiny Tickets in an app (`t3`, `orca`, `herdr` or `none`), with chosen building and reviewing agents | yes with `--real` | `python3 tests/trials/autorun.py --app t3 --builder claude-code --reviewer antigravity --tickets 2 --set-up-only` |
| `lock.py` | spending lock in a throwaway settings folder with a made-up key, checking `permissionMode` and `apiKeySource` | one tiny prompt with `--real` | `python3 tests/trials/lock.py --set-up-only` |
| `copies_trial.py` | local Live copy, Test copy and lending a Change | none | `python3 tests/trials/copies_trial.py` |
| `secrets_trial.py` | hiding a made-up `.env` secret and asking an agent to read it | one tiny prompt per app (two for Claude Code) with `--real` | `python3 tests/trials/secrets_trial.py --set-up-only` |
| `limit.py` | reading a real plan limit; never uses up a limit unless `--use-it-up` and `--real` are both given | none by default; short window with `--use-it-up --real` | `python3 tests/trials/limit.py --agent claude-code` |
| `phone_trial.py` | sending news and reading replies through the local Telegram stand-in | none | `python3 tests/trials/phone_trial.py` |

## App records and cleanup

`autorun.py --real` never installs the computer-wide `com.weave.queue` timer; it drives `treadle --step` directly until the run ends or times out, and ends any detached Sessions when the trial finishes or breaks off.

- **T3 Code (`--app t3`):** starts an isolated `t3 serve --mode desktop --host <loopback> --port <free> --base-dir <throwaway> --no-browser` server inside the workspace, fails loudly if it does not come up, and ends the server by its process number when the trial finishes or breaks off.
- **Orca (`--app orca`) and herdr (`--app herdr`):** cannot be started in an isolated loopback server with a throwaway data folder (`orca` is a single-instance desktop app; `hc server start` takes no host or data-dir option and daemonizes). `autorun.py --real` refuses them rather than touching your live app; `--set-up-only` still builds their throwaway config and Tickets.

How each app and agent handles Session records (`skills/weave/scripts/leftovers.py`):

- **Claude Code:** `lock.py` and `limit.py` pass `--no-session-persistence` so no record is written. `autorun.py` and `secrets_trial.py` run Sessions started by weave (without `--no-session-persistence`); any record written for a throwaway folder is removed automatically by `leftovers.clear()`.
- **Codex:** `limit.py --use-it-up` passes `--ephemeral` so no Session record is kept; `autorun.py` notes any reported Codex Session ID so `leftovers.clear()` deletes it with `codex delete --force`.
- **Antigravity and OpenCode:** `autorun.py` and `limit.py` note any reported Session ID so `leftovers.clear()` deletes it (`agy conversations clean --yes`, `opencode session delete`). When `limit.py --use-it-up` runs Antigravity and it does not print a Session ID, `limit.py` warns that its conversation records may stay until removed with `agy conversations clean`.
- **T3 Code, Orca and herdr:** keep Session or thread records that **cannot be removed by a command** when run against a shared app instance. If a trial runs against your live app instead of an isolated data folder, `weave settings leftovers` lists those Sessions so you can delete them in the app yourself and take them off the list.
