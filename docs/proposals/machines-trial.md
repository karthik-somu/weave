# Trial: Machines on a real second computer (v0.21)

For whoever picks up the draft v0.21 PR. Nothing here assumes you saw it being built. v0.21 lets `/weave-run` send Sessions to other computers through herdr (`hc`, over SSH). It was built and tested **without a second computer**: the unit tests use a fake `hc` and `ssh` (`tests/fake_hc.py`). This trial is what allows the merge.

Design: `docs/adr/0023-machines-through-herdr-and-default-placement.md`. What was built, and where it differs: "Built differently" in `docs/proposals/machines.md`.

Words: the **main machine** runs `/weave-run` and keeps all state. The **worker** is the second computer, called `mini` below. `loom` means `python3 <this checkout>/skills/weave/scripts/loom.py`.

**Rules**
- Use a throwaway repo, never one of the user's real ones.
- The user does part 1. Don't add Machines, sign in to anything or change system settings for them.
- Run `loom` from the PR's branch. The installed skills are symlinks to the main checkout, which is still on v0.20.

## 1. The user prepares the worker

- [ ] **SSH.** On the worker, turn on Remote Login (macOS: System Settings → General → Sharing). From the main machine, `ssh <target> true` must work with a key and ask nothing. loom never types a password.
- [ ] **herdr.** On the main machine, run `hc machine add <target>`. It offers to install `hc` on the worker. Then `hc machine ls` must show it connected.
- [ ] **Tools.** On the worker: git, and at least Codex and Claude Code, each signed in. Open each once. Their programs must be found by `hc exec --on mini sh -lc 'command -v codex claude git'`. If not, the PATH is set only for interactive shells: set it in `~/.zprofile`, then `hc server restart --fresh` on the worker.
- [ ] **Screen, for part 5 only.** Someone must be logged in at the worker's own screen, with the screen unlocked. Give Screen Recording and Accessibility to the program that macOS asks about: for terminals herdr starts, that is *Herdr Core*, not the Herdr app. Codex's and Claude Code's computer-use docs list what each needs on the worker's macOS version.
- [ ] **Screen Sharing** on the worker, if the user wants to watch.

## 2. Set up a throwaway repo

```bash
mkdir -p ~/weave-trial/shop && cd ~/weave-trial/shop && git init -b main && echo "# shop" > README.md && git add . && git commit -m init
```

- [ ] `loom warp`, then `loom frame mini`. **Expect:** `mini: connected · Harnesses: …` with the versions, a `[machine.mini]` table in `.orchestrator/config.toml` whose lines are marked `# loom:`, and no `labels` or `computer_use` in it.
- [ ] If it says `ssh <target>` needs a password, go back to part 1.
- [ ] **The user** adds, by hand:

```toml
[machine.mini]
labels = ["computer-use"]      # add this line to the table loom wrote

[machine.mini.harness.codex]
computer_use = true
models = { deep = "gpt-6.3-astra", standard = "gpt-6.3-astra" }   # what the trial tests
```

- [ ] `loom pattern` prints `machine mini · connected · 0/2 Sessions · computer-use`.

## 3. A headless Ticket on the worker

Plan one small code Ticket (for example a function with a test). The quickest way is `/weave` with a one-line objective; `skills/weave/reference/ticket-format.md` has the fields if you write it by hand.

- [ ] `loom thread <slug> --approve`. **Expect:** the routing line ends `mini (headless, default)`.
- [ ] `loom shuttle <ID>`. **Expect:** `Launched implementer … in herdr on mini · … Terminal: mini/tN.`
- [ ] `hc read mini/tN`. **Expect:** the agent is working from the brief. The first Session in a new folder may stop at a "trust this folder" question. Then `loom wait` says `stopped (waiting at its prompt on mini: hc attach mini/tN)`, and the user answers it there.
- [ ] Every path in the brief exists on the worker: `hc exec --on mini ls <worktree>/.weave/brief`.
- [ ] If Codex ran it: `hc get mini/tN --json` shows `--no-daemon --disable computer_use` in `argv`.
- [ ] `loom wait <ID>`. **Expect:** `<ID> is done (N commit(s))`, and the commits are in the Ticket's worktree on the main machine.
- [ ] `loom inspect <ID>`, then `loom inspect <ID> --brief`. **Expect:** a Reviewer on another Harness than the Implementer's. After `loom wait <ID>`, the Ticket is VERIFIED.
- [ ] `loom bind <ID>`. **Expect:** `mini: closed 2 terminal(s) and removed its worktree`. On the worker, `hc ls` no longer shows them, `~/.weave/worktrees/…` is gone and `~/.weave/clones/…` is still there.

## 4. A `you-look` Ticket on the main machine

- [ ] Add `**Needs:** you-look` to a Ticket. `loom thread` says `main (you-look)`, and `loom shuttle` starts it here, not on mini.

## 5. A computer-use Ticket

Write a Ticket with `**Needs:** computer-use` and `**Verify:** evidence`, no Owns, and a criterion such as "TextEdit opens and shows the typed word `weave`". Pin `**Harness:** codex`.

- [ ] `loom shuttle <ID>` prints `(computer-use)`. `hc get mini/tN --json` shows `--enable computer_use` and the gpt-6.3-astra model. `loom pattern` says `screen held by <ID>`.
- [ ] A second such Ticket stays READY: `loom shuttle` says `mini's screen is in use by <ID>`.
- [ ] Codex asks before it acts, in its normal permission mode. The user answers on mini.
- [ ] After `loom wait`: `done (0 commit(s), evidence only)`, at most 3 screenshots in `.weave/evidence/` in the local worktree, and `mini's screen is free again`. If it says the screen stays locked because the Session is still working, `loom rethread` a moment later frees it.
- [ ] The Reviewer runs on Claude Code and judges the words first. `loom bind` works with nothing to merge.

## 6. The worker drops off mid-Session

- [ ] Start another headless Ticket on mini. While it works, take mini off the network (Wi-Fi off), with `loom wait <ID>` running.
- [ ] **Expect:** `<ID>: unreachable (…); its implementer may still be running there, so loom keeps waiting`. The Ticket stays IN_PROGRESS. `loom pattern` and the dashboard's Agents tab show mini as unreachable.
- [ ] While it is off, run and keep the output of: `hc machine ls --json` and `hc get mini/tN --json; echo $?`. They settle unknown 2 below.
- [ ] Turn the network back on. **Expect:** the same terminal is still there, and `loom wait` goes on to collect it.
- [ ] Take it off again before `loom bind` of a Ticket that ran there. **Expect:** `not cleaned up yet`. Once it is back, `loom rethread` cleans it up.

## 7. What is assumed, and where to fix it

Each assumption is in one small function in `skills/weave/scripts/machines.py`, unless it says otherwise. `tests/test_machines.py` (`HcShapeTests`) has a test for each: change the test and `tests/fake_hc.py` to the real output first, then the function.

| # | Assumption | Settle it with | If wrong, change |
|---|---|---|---|
| 1 | `hc machine ls --json` has `target`, `via`, `why` and `state` (`connected`, `connecting`, `needs_login`, `unreachable`). Read from `hc schema`, not seen with a real Machine | `hc machine ls --json`, connected and off the network | `parse_lines`, `offline` |
| 2 | **Unknown:** what `hc get mini/tN --json` gives while mini is off. loom treats anything but `not_found` from a connected Machine as unreachable | part 6 | `session_state` |
| 3 | `hc run --on mini --json` gives `address` as `mini/tN`; a bare `tN` also works | part 3 | `parse_address` |
| 4 | `hc exec --on mini --json` has the same shape as the local call | `hc exec --on mini --json -- git --version` | `parse_exec` |
| 5 | `ssh://<target>/~/<path>` reaches the clone for the user's form of target | `git ls-remote ssh://<target>/~/.weave/clones/<name>` | `git_url`, `ssh_target` |
| 6 | **Unknown:** how to switch on Claude Code's `computer-use` server for one launch. Its docs name only the `/mcp` menu, so loom prints a note and passes no flag. It also can't switch the server off for coding Sessions | `claude --help` and https://code.claude.com/docs/en/computer-use on the day; with the server on in `/mcp`, whether a `--settings` or `--disallowedTools` value removes its tools in a new Session | `computer_args` in `harness.py` |
| 7 | `codex --no-daemon --enable computer_use -m <model>` starts an interactive Session that can use the screen from an hc terminal | part 5 | `computer_args`, `remote_args` in `harness.py` |
| 8 | `sh -lc` on the worker finds the Harnesses | `loom frame mini` | `cmd_frame` in `loom.py` |

## 8. Finish

- [ ] Write what you saw under "Built differently" in `docs/proposals/machines.md` and in `docs/research/herdr.md` (Machines), with the date. Drop "not yet tried" from both, from ADR-0023's status and from `docs/DESIGN.md`'s v0.21 line.
- [ ] Run the whole suite (over 5 minutes): `python3 -m unittest discover -s tests`.
- [ ] Review the PR's diff against `main` (the `code-review` skill). Look hardest at `fetch_work` and `make_ready` in `loom.py`, which move branches, and at `carry` and `copy_list`, which decide what leaves the main machine.
- [ ] Mark the PR ready: `gh pr ready <number>`. Wait for CI.
- [ ] With the user's yes, squash-merge it: `gh pr merge <number> --squash`.
- [ ] Tag the merge commit with an annotated tag, like the earlier ones, and push the tag:

```bash
git tag -a v0.21.0 -m "v0.21.0: Machines through herdr, computer use and default placement (ADR-0023)" <merge commit>
```

```bash
git push origin v0.21.0
```

- [ ] Pull `main` in the user's main checkout, where the installed skills point.
- [ ] Remove the trial: `~/weave-trial` here, and `~/.weave/clones/shop-*` on the worker.
