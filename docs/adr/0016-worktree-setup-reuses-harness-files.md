# Worktree setup reuses harness files, and loom runs them itself

**Status:** accepted (2026-12-12)

loom makes its worktrees with plain `git worktree add`, so they start without dependencies or a `.env`. Tests then fail for reasons that have nothing to do with the work. Worse, the can-fail check reads that failure as proof that the tests test something. Harnesses already solve this with a file in the repo, but a harness only acts on worktrees it made itself. So weave reads the same files and does the steps itself, in every worktree it makes: Ticket, integration and can-fail.

- **`.worktreeinclude`** (Claude Code, Codex): copy the ignored files it matches from the repo's main checkout.
- **`t3.json`** (T3 Code): run the `scripts` with `"runOnWorktreeCreate": true`, in file order. loom always waits for them, even where T3 would not.

In a workspace, the files are the Child repo's own. `[worktree] setup = false` (or `setup = false` under `[workspace.<name>]`) switches it off. With neither file, nothing changes.

## Decisions

**Which revision counts? The base branch's committed one** (`[git] base`, or the child's `base`), for both files. loom runs `t3.json` commands on the user's machine, and weave never merges to the base branch, so whatever is there a human accepted. A Ticket branch, a Feature branch or an uncommitted edit can't change it. This pins the command, not what the command reads: `pnpm install` still runs the Ticket's own `package.json`, as its Verify commands do.

**Setup fails closed.** If a copy, script or check fails or times out, loom stops, names the command and removes the worktree it had just made. A worktree is ready only when a marker in its private git folder says so, because the folder alone proves nothing. A setup failure during the can-fail check is an error, with nothing recorded.

**Setup may not show up in git.** A copied file must also be ignored on the worktree's branch, and scripts may not leave new changes in `git status`. Otherwise a Ticket could commit a `.env`.

**Copying `.env` makes it readable, so loom guards its records.** It redacts command output, notes and the dashboard before writing or printing them, and warns once when `.worktreeinclude` copies secret-looking files. It can't stop an agent reading a file, because the harness controls that. `loom selvage` prints Claude Code settings that can, and the user chooses whether to apply them.

## Amended 2026-12-31 (v0.33): the user can keep secrets from agents

`loom selvage --on` hides what is on a project's Secrets list, in each app that can do so (`hidden.py`, `blocks.py`). The user runs it in a terminal of their own, and `--off` restores every setting.

- **The app does the blocking, and weave tries it.** An app counts as held only after a Secret trial on that computer and version (`probe.py`). What counts is what the scripts in the trial wrote down. Only for an app's own file tool is it what the agent wrote into a file. An example file must be readable, so a broken setup isn't taken for a block. An unclear trial isn't trusted.
- **Exact paths, not patterns.** Patterns are slow or not followed in the sandboxes on Linux.
- **A Session with nobody there gets the rules on its command line,** so it doesn't depend on a settings file. Codex and Antigravity also lose the ways to ask for more: with `--approve-for-me`, or in Antigravity's Auto, a command can run outside the sandbox, and there the made-up secret was read.
- **Tests that need secrets are Errands** (`errand.py`). loom, started by an agent, is inside that agent's sandbox, so a third timer starts the program that does them. A request is never believed: it only picks among the commands the user approved, word for word. The program works on a commit in a git folder of its own.
- **Outside an agent, only approved commands run.** An agent can have written what a check runs. So loom, when no agent is around it, refuses a check or a setup command that isn't on the list, instead of running it beside the secrets.
- **loom's own git follows no setting an agent could write** (`errand.sound`). An agent can replace the `.git` file of its worktree, or make a repo inside it, and git would then run programs named there. Both were tried, and both worked before this. loom checks where a worktree leads, and switches hooks, `core.fsmonitor` and the repo's own filters off.
- **`.worktreeinclude` no longer brings a hidden file** into a worktree. Only the Errand's private copy gets it.
- **weave's settings file is kept out of `git status` with `info/exclude`,** which this ADR rejected for setup's leftovers because every worktree shares it. Here that is wanted: it names one file of weave's, and `--off` takes the line out.
- **Before the switch is on,** a project with secret files gets no unattended Session, and a run doesn't start (the user's decision, 2026-12-31). It stops runs that worked before v0.33. With the user there, weave warns and they decide. This is one constant, `hidden.BEFORE_ON`.

## Considered options

- **Approve commands by pattern.** An agent could then add an argument that prints the secret.
- **Run Errands without a copy, in the agent's worktree.** The secret file would lie where the agent can read it while the test runs.

- **A weave setup file.** It would be one more file to maintain, saying what these already say.
- **Let the harness make the worktrees.** Each harness does it differently, and manual dispatch has none. loom would lose control of where work happens.
- **Codex's `.codex/` or a Cursor file.** Codex's format isn't documented, and neither adds a step these two lack.
- **The Ticket branch's own `t3.json`.** Setup would match the code exactly, but an agent could then change what loom runs without anyone noticing.
- **Hide setup's leftovers with git's `info/exclude`.** That file is shared by every worktree of the repo, so it would change the user's own checkout.
