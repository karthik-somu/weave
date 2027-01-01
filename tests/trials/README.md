# Trial scripts

For trials of weave on real computers. They are kept here, used again and added to, so that no build writes its own.

Run them from the checkout whose commit you want to try. They send or build what is committed.

| Script | What it does | Example |
|---|---|---|
| `computers.py` | runs the tests of the current commit on a computer, all of them or those named, and prints the failures, the time and ends with the tests' exit code | `python3 tests/trials/computers.py this test_leftovers` |
| `projects.py` | makes a throwaway project, group of repos or home with a build of weave, runs a command in it, and clears it | `python3 tests/trials/projects.py group -- git -C app log --oneline` |
| `common.py` | not run by itself: the private file, the folders that are cleared, the throwaway home | `with common.workspace() as root:` |
| `test_common.py` | the tests of these scripts | `python3 -m unittest discover -s tests/trials -p "test_common.py"` |
| `autorun.py` | runs a small autorun with tiny Tickets in an app (t3, orca, herdr or none) and chosen building and reviewing agents (see `apps.md`) | `python3 tests/trials/autorun.py --app t3 --builder claude-code --reviewer antigravity --tickets 2 --set-up-only` |
| `lock.py` | tries the spending lock in a throwaway settings folder with a made-up key and checks permissionMode and apiKeySource | `python3 tests/trials/lock.py --set-up-only` |
| `copies_trial.py` | tries a local Live copy, a Test copy, and lending a Change back and forth | `python3 tests/trials/copies_trial.py` |
| `secrets_trial.py` | hides a made-up `.env` secret and asks an agent to read it | `python3 tests/trials/secrets_trial.py --set-up-only` |
| `limit.py` | reads a real plan limit, and never uses it up unless `--use-it-up` and `--real` are both given | `python3 tests/trials/limit.py --agent claude-code` |
| `phone_trial.py` | sends news and reads replies through the local Telegram stand-in | `python3 tests/trials/phone_trial.py` |
| `test_runs.py` | the tests of the agent, copy, secret, limit and phone trial scripts | `python3 -m unittest discover -s tests/trials -p "test_runs.py"` |

## Your computers

`this` is the computer you are on. Every other computer is in `~/.weave/trials.toml`, which is yours and stays out of the repo. A made-up example:

```toml
[computers.made-up-linux]
ssh = "made-up-linux"        # a name from your ssh settings, or what you give ssh
system = "linux"             # linux or windows

[computers.made-up-windows]
ssh = "made-up-windows"
system = "windows"
folder = "D:/made-up/trials" # optional: where temporary folders are made there
python = "python"            # optional

[computers.made-up-wsl]
ssh = "made-up-windows"      # WSL, when only Windows answers
system = "linux"
wsl = "Ubuntu"
```

A computer needs Python 3.11 or later and Git. ssh runs with `BatchMode=yes`, so it must get in with a key.

## For a new script

- Make everything inside `common.workspace()`. It is noted with `leftovers.py` and cleared at the end, also after a failure or Ctrl+C. Start programs with `common.running()`, so that they end too.
- Give what you start `common.throwaway_env(home)`. Never read or change the installed weave, the real home's settings or another project. Exception: when a script runs a real agent with `--real` that needs the user's sign-in (`autorun.py`, `secrets_trial.py`, `limit.py`), call `lock.refuse_paid()` before the first agent, give the agent `lock.sign_in()` (a short list of names, no key and no token) and the loom that starts it `lock.loom_env(home)`, which keeps weave's own state, settings and timers in the throwaway home. Write no environment to a file. Note any Session record it leaves with `lock.note_session()`, and say which can't be noted with `lock.say_records_stay()`.
- No real name, address or folder in a file here.
- A script that answers questions in a terminal of its own uses `pty`.
- Name it in the table above.

The full tests don't run `test_common.py`: run it yourself after a change here.
