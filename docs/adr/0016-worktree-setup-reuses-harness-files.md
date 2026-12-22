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

## Considered options

- **A weave setup file.** It would be one more file to maintain, saying what these already say.
- **Let the harness make the worktrees.** Each harness does it differently, and manual dispatch has none. loom would lose control of where work happens.
- **Codex's `.codex/` or a Cursor file.** Codex's format isn't documented, and neither adds a step these two lack.
- **The Ticket branch's own `t3.json`.** Setup would match the code exactly, but an agent could then change what loom runs without anyone noticing.
- **Hide setup's leftovers with git's `info/exclude`.** That file is shared by every worktree of the repo, so it would change the user's own checkout.
