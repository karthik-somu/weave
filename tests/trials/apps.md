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

## Before a real agent starts

`autorun.py`, `secrets_trial.py` and `limit.py` run real agents in your own sign-in. Each first reads your real settings with weave's guard (`guard.why_not`) and starts no agent when one of them might cost money: a key or `apiKeyHelper` for Claude Code, paid credits or another provider for Antigravity, another provider or address for Codex. A settings file that can't be read, and an agent that weave can't check, end the script too, and so does paid use that you allowed for other work. Nothing in your settings is changed, and no key is shown. With `--app t3`, weave's spending lock has to be on in your Claude Code settings when Claude Code takes part, since T3 Code starts it without weave's own settings. `limit.py` also stops as soon as paid credits show or the plan limit can't be read.

The agents get only what tells them where your sign-in is, and what any program needs, such as `PATH`. No other variable of yours reaches them, and no environment is written to a file.

## App records and cleanup

`autorun.py --real` never installs the computer-wide `com.weave.queue` timer; it drives `treadle --step` directly until the run ends or times out, and ends any detached Sessions when the trial finishes or breaks off. Its project keeps 1 GB of disk space free where weave's own default is 10 GB, and with less than 1 GB in the temporary folder no real agent starts.

- **T3 Code (`--app t3`):** starts an isolated `t3 serve --mode desktop --host <loopback> --port <free> --base-dir <throwaway> --no-browser` server inside the workspace, fails loudly if it does not come up, and ends the server by its process number when the trial finishes or breaks off.
- **Orca (`--app orca`) and herdr (`--app herdr`):** cannot be started in an isolated loopback server with a throwaway data folder (`orca` is a single-instance desktop app; `hc server start` takes no host or data-dir option and daemonizes). `autorun.py --real` refuses them rather than touching your live app; `--set-up-only` still builds their throwaway config and Tickets.

How each app and agent handles Session records (`skills/weave/scripts/leftovers.py`):

- **Claude Code:** `lock.py` and `limit.py` pass `--no-session-persistence` so no record is written. `autorun.py` and `secrets_trial.py` run Sessions started by weave (without `--no-session-persistence`); any record written for a throwaway folder is removed automatically by `leftovers.clear()`.
- **Codex:** `limit.py --use-it-up` passes `--ephemeral` so no Session record is kept; `autorun.py` and `secrets_trial.py` note the Session ID that Codex reports, so `leftovers.clear()` deletes the record with `codex delete --force`.
- **Antigravity:** `autorun.py`, `secrets_trial.py` and `limit.py` note the Session ID that it reports, so `leftovers.clear()` deletes the record with `agy conversations clean --yes`.
- **Codex or Antigravity without a reported ID:** the record **stays**, in any of these scripts. The script then ends with a note that names the agent and the command that removes it (`codex delete` or `agy conversations clean`). A Session that runs as a T3 Code thread, or that is broken off early, reports none.
- **T3 Code, Orca and herdr:** keep Session or thread records that **cannot be removed by a command** when run against a shared app instance. If a trial runs against your live app instead of an isolated data folder, `weave settings leftovers` lists those Sessions so you can delete them in the app yourself and take them off the list.
