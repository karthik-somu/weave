# Trial scripts for agents, copies, secrets and limits

Each script builds its own throwaway project and home folder inside `common.workspace()` and clears them at the end, also when interrupted. Every secret and key is made up.

Every script supports `--help` (which says what it uses of your plan) and `--set-up-only` (which builds the project and starts no agent). Any script that starts a real agent says so first and only starts it when `--real` is passed.

| Script | What it tries | Uses the plan | Example |
|---|---|---|---|
| `autorun.py` | small autorun with tiny Tickets in an app (`t3`, `orca`, `herdr` or `none`), with chosen building and reviewing agents | yes with `--real` | `python3 tests/trials/autorun.py --app t3 --builder claude-code --reviewer antigravity --tickets 2 --set-up-only` |
| `lock.py` | spending lock in a throwaway settings folder with a made-up key, checking `permissionMode` and `apiKeySource` | one tiny prompt with `--real` | `python3 tests/trials/lock.py --set-up-only` |
| `copies_trial.py` | local Live copy, Test copy and lending a Change | none | `python3 tests/trials/copies_trial.py` |
| `secrets_trial.py` | hiding a made-up `.env` secret and asking an agent to read it | one tiny prompt per app with `--real` | `python3 tests/trials/secrets_trial.py --set-up-only` |
| `limit.py` | reading a real plan limit; never uses up a limit unless `--use-it-up` and `--real` are both given | none by default; short window with `--use-it-up --real` | `python3 tests/trials/limit.py --agent claude-code` |
| `phone_trial.py` | sending news and reading replies through the local Telegram stand-in | none | `python3 tests/trials/phone_trial.py` |

## App records and cleanup

When a trial starts an app server (such as T3 Code or herdr), it binds only to loopback with a throwaway data folder inside the workspace and ends the server by its process number when the trial finishes or breaks off.

How each app and agent handles Session records (`skills/weave/scripts/leftovers.py`):

- **Claude Code:** trials pass `--no-session-persistence` so no record is written; any record written for a throwaway folder is removed by `leftovers.clear()`.
- **Codex, Antigravity and OpenCode:** each has a CLI command that `leftovers.clear()` calls to delete a noted Session (`codex delete --force`, `agy conversations clean --yes`, `opencode session delete`).
- **T3 Code, Orca and herdr:** keep Session or thread records that **cannot be removed by a command** when run against a shared app instance. If a trial runs against your live app instead of an isolated data folder, `weave settings leftovers` lists those Sessions so you can delete them in the app yourself and take them off the list.
