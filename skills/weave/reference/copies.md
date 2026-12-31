# Copies of a project

For `/weave-move`. One copy is live; the others are Test copies (ADR-0047).

## A Test copy

1. If loom doesn't know the folder for that computer, ask for one parent folder and save it: `loom spool --folder <computer>:<folder>`.
2. `loom spool --to <computer> --test [--name <name>]` shows the plan, `--go` makes the copy. Without secrets you may run it. A copy on this computer: `--to here:<folder>`.
3. `.env` and other ignored files stay behind and are listed by name. When a test needs one, the user makes the copy in their own terminal with `--secrets` and says yes to each file. No agent works in such a copy.
4. In the copy: `loom spool --set-up` installs its packages. Edits made there stay there.
5. `loom spool --run <name>` runs the project's tests there from here (`--command "<command>"` for another one). In a copy with secrets the user approves each command once, in their own terminal; its output comes back redacted.
6. When the tests are done, offer `loom spool --remove <name>`.

## Go on there

If there is no copy there yet, this is a Move: [move.md](move.md). If there is one, give the user `loom spool --live <name>` in a code block of its own, to run in their own terminal. It joins the work of both copies, tests it, checks every file and only then makes that copy the live one. An Unattended run ends first; ask whether it should go on there. **Recommend that the Live copy stays on the computer the user mainly uses,** and if you don't know which one that is, ask once and save it on that computer: `loom spool --main yes`.

## Lend a Change

One Change is planned and built in a Test copy without secrets, also while this computer is off. This copy leaves it alone and goes on with others.

1. **What.** A planned Change: `loom lend <change> --to <copy>`. An idea: ask which Components it will touch, then `loom lend --idea <name> --areas "<Components>" --to <copy>`. loom refuses when both sides would touch the same files. Several at once: `loom lend --suggest` shows which ones fit where; it costs nothing, and one yes covers the list, and `loom lend --suggest --yes` then lends them all. Say that several Sessions at once use up a plan's limits faster.
2. **There,** the user opens a Session in the copy and types `/weave` or `/weave-run`. They start each Unattended run on that computer themself.
3. **Progress:** `loom lend`.
4. **Back,** on the user's word: `loom lend --back [<copy>…]`. Each one is joined and tested here, one after the other. The user merges it as usual.
5. **Early:** `loom lend --take <copy>`. What turns up there later is kept on a branch of its own.

## A copy that exists

- **Refresh:** `loom spool --refresh <name>`. If something was changed there, loom shows it and only the user can replace it. `--auto on` refreshes this project's copies at each pause and at the end of a run.
- **Bring its edits in, without a switch:** first `loom tie --reason "bringing in <name>"`, then the user runs `loom spool --bring <name>`.
- **Make it live:** as in "Go on there". **The Live copy is lost or off for long:** the user runs `loom spool --live --lost` in the Test copy. Say first how old that copy is.
- **Remove:** `loom spool --remove <name>`. If it holds anything that is nowhere else, files that git ignores too, loom names it and only the user can delete it.
- **After a switch to another computer** a copy may not be reachable by its old name. Give the way there once: `--to <computer>:<folder>` with `--refresh`, `--bring` or `loom lend --back`.
