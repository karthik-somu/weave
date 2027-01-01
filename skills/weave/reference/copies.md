# Copies of a project

For `/weave-move`. One copy is live; the others are Test copies (ADR-0047).

## A Test copy

1. If weave doesn't know the folder for that computer, ask for one parent folder and save it: `weave copies folder <computer>:<folder>`.
2. `weave copies test --to <computer> [--name <name>]` shows the plan, `--go` makes the copy. Without secrets you may run it. A copy on this computer: `--to here:<folder>`.
3. `.env` and other ignored files stay behind and are listed by name. When a test needs one, the user makes the copy in their own terminal with `--secrets` and says yes to each file. No agent works in such a copy.
4. In the copy: `weave copies set-up` installs its packages. Edits made there stay there.
5. `weave copies run <name>` runs the project's tests there from here (`--command "<command>"` for another one). In a copy with secrets the user approves each command once, in their own terminal; its output comes back redacted.
6. When the tests are done, offer `weave copies remove <name>`.

## Go on there

If there is no copy there yet, this is a Move: [move.md](move.md). If there is one, give the user `weave copies live <name>` in a code block of its own, to run in their own terminal. It joins the work of both copies, tests it, checks every file and only then makes that copy the live one. An autorun (weave works through approved work with nobody there) ends first; ask whether it should go on there. **Recommend that the Live copy stays on the computer the user mainly uses,** and if you don't know which one that is, ask once and save it on that computer: `weave copies main yes`.

## Lend a Change

One Change is planned and built in a Test copy without secrets, also while this computer is off. This copy leaves it alone and goes on with others.

1. **What.** A planned Change: `weave copies lend <change> --to <copy>`. An idea: ask which Components it will touch, then `weave copies lend --idea <name> --areas "<Components>" --to <copy>`. weave refuses when both sides would touch the same files. Several at once: `weave copies lend --suggest` shows which ones fit where; it costs nothing, and one yes covers the list, and `weave copies lend --suggest --yes` then lends them all. Say that several Sessions at once use up a plan limit faster.
2. **There.** The user can open a Session in the copy and type `/weave` or `/weave-run`. For an autorun there, in this order:
   1. **Connect** the other computer in T3 Code, Orca or herdr first. That is the app's own feature, and the user sets it up.
   2. **Start its run from here** with `weave autorun now --copy <name>`, once the Change is planned there. It shows what the run would do and starts nothing; add `--yes` only after the user's yes.
   3. **Follow it in the app.**
3. **Progress:** `weave copies lend`.
4. **Back,** on the user's word: `weave copies lend --back [<copy>…]`. Each one is joined and tested here, one after the other. The user merges it as usual.
5. **Early:** `weave copies lend --take <copy>`. What turns up there later is kept on a branch of its own.

## A copy that exists

- **Refresh:** `weave copies refresh <name>`. If something was changed there, weave shows it and only the user can replace it. `weave copies auto on` refreshes this project's copies at each pause and at the end of a run.
- **Bring its edits in, without a switch:** first `weave pause --reason "bringing in <name>"`, then the user runs `weave copies bring <name>`.
- **Make it live:** as in "Go on there". **The Live copy is lost or off for long:** the user runs `weave copies live --lost` in the Test copy. Say first how old that copy is.
- **Restore a backup,** when the computer with the project is lost: `weave copies restore <place>` lists the backups there, and `weave copies restore <place> <number> [<folder>]` puts one in a new folder as a Test copy. Pass on what it says is missing, and the command it gives to make that copy live: the user runs it. `weave settings backup` shows and chooses the place.
- **Remove:** `weave copies remove <name>`. If it holds anything that is nowhere else, files that git ignores too, weave names it and only the user can delete it.
- **After a switch to another computer** a copy may not be reachable by its old name. Give the way there once: `--to <computer>:<folder>` with `weave copies refresh`, `weave copies bring` or `weave copies lend --back`.
