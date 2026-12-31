---
name: weave-move
description: Copy this project to another computer for tests, make another copy the Live one, lend a Change to a copy, or move on to another app. /weave-move [app | computer[:folder] | copy]
argument-hint: "[app | computer[:folder] | copy]"
disable-model-invocation: true
---

# Weave: move

`loom` means `python3 "<this skill's base directory>/scripts/loom.py"` (`python` where there is no `python3`). A project has one **Live copy**, where work goes on, and any number of **Test copies** (ADR-0047). `loom spool --copies` says which one this is and lists the others.

**Find out what the user wants.** A name such as `codex` or `cursor` is another app on this computer: section E. For a computer, ask with one question, and put the user's default first (`loom spool --to <computer>` prints it; without one, the Move):

- **A copy to test in; the work stays here** → A
- **Go on there; this copy becomes a Test copy** → B
- **Build one Change there while I go on here** → C
- **Something with a copy that exists:** refresh, bring its edits in, make it live, remove it → D

## A. A Test copy

1. If loom doesn't know the folder for that computer, ask for one parent folder and save it: `loom spool --folder <computer>:<folder>`.
2. `loom spool --to <computer> --test [--name <name>]` shows the plan, `--go` makes the copy. Without secrets you may run it. A copy on this computer: `--to here:<folder>`.
3. `.env` and other ignored files stay behind and are listed by name. When a test needs one, the user makes the copy in their own terminal with `--secrets` and says yes to each file. No agent works in such a copy.
4. In the copy: `loom spool --set-up` installs its packages. Edits made there stay there.
5. When the tests are done, offer `loom spool --remove <name>`.

## B. Go on there

If there is no copy there yet, this is a Move: section F. If there is one, give the user `loom spool --live <name>` in a code block of its own, to run in their own terminal. It joins the work of both copies, tests it, checks every file and only then makes that copy the live one. An Unattended run ends first; ask whether it should go on there. **Recommend that the Live copy stays on the computer the user mainly uses,** and if you don't know which one that is, ask once and save it on that computer: `loom spool --main yes`.

## C. Lend a Change

One Change is planned and built in a Test copy without secrets, also while this computer is off. This copy leaves it alone and goes on with others.

1. **What.** A planned Change: `loom lend <change> --to <copy>`. An idea: ask which Components it will touch, then `loom lend --idea <name> --areas "<Components>" --to <copy>`. loom refuses when both sides would touch the same files. Several at once: `loom lend --suggest` shows which ones fit where; it costs nothing, and one yes covers the list.
2. **There,** the user opens a Session in the copy and types `/weave` or `/weave-run`. They start each Unattended run on that computer themself.
3. **Progress:** `loom lend`.
4. **Back,** on the user's word: `loom lend --back [<copy>…]`. Each one is joined and tested here, one after the other. The user merges it as usual.
5. **Early:** `loom lend --take <copy>`. What turns up there later is kept on a branch of its own.

## D. A copy that exists

- **Refresh:** `loom spool --refresh <name>`. If something was changed there, loom shows it and only the user can replace it. `--auto on` refreshes this project's copies at each pause and at the end of a run.
- **Bring its edits in, without a switch:** first `loom tie --reason "bringing in <name>"`, then the user runs `loom spool --bring <name>`.
- **Make it live:** B. **The Live copy is lost or off for long:** the user runs `loom spool --live --lost` in the Test copy. Say first how old that copy is.
- **Remove:** `loom spool --remove <name>`.

## E. Another app on this computer

Run `loom spool` and pass on its lines. Write the Move note (below). Then tell the user to open this folder there and run weave-run.

## F. A Move to another computer

1. `loom spool --to <computer>[:<folder>]` shows the plan; it is free and changes nothing on either side. Pass on loom's lines as written, also what it leaves out when the other computer runs another system. If both copies changed and it offers `--rejoin`, ask which they want: join them (step 5), or set one side aside with a normal Move.
2. Run `loom tie --reason "moving to <computer>"`. If it prints a `question:` line, ask it; on a yes, run `loom tie --checkpoint`. Then go through what the plan offered, one question each: Docker volumes (`--volumes`), each outside file (`--also <path>`), and `--set-aside` or `--in-place` when the project is already there. Add nothing the user didn't choose. Outside files are often keys to whole accounts; signing in again there is safer where that works. Run the plan again with those options, and settle whatever it lists under `before this Move can run:`.
3. Write the Move note.
4. Give the user the command loom printed, in a code block of its own, to run in their own terminal, and stop.
5. **Rejoin, for two copies from before v0.33 that both changed.** `loom spool --to <computer>[:<folder>] --rejoin` is free. Pass on what comes across, what the user will be asked and which numbers change. Don't choose for them. weave must be paused in both copies. Give the user the command loom printed. On Windows it must run in a PowerShell window opened outside the project folder, with nothing else open in it.

**Move note.** From this conversation, draft at most 40 lines under exactly these headings: `## Open questions`, `## Choices not recorded yet`, `## Next step`. Only what weave hasn't recorded: a choice that belongs in a Ticket, a spec or a Decision goes there first, and the note names it. No secrets. Nothing to say → skip the note. Show it, and on a yes save it with `loom spool --note -`. If loom prints an unread note, carry over what still holds, show the result, and save with `--note - --replace`.

## Always

These are the user's, in their own terminal: a Move's `--go`, `--live`, `--lost`, `--bring`, `--secrets`, `--unpack` and `--undo-rejoin`. When loom says something needs the user's own terminal, give them the command in a code block and stop. Never read, list or print `.env` files, `.orchestrator/carried/` or `.orchestrator/moves/`, and never copy the project any other way. Never stop a Session.
