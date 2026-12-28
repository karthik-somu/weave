---
name: weave-move
description: Move this project's work in progress to another app, or to another computer over SSH. /weave-move [app | computer[:folder]]
argument-hint: "[app | computer[:folder]]"
disable-model-invocation: true
---

# Weave: move

`loom` means `python3 "<this skill's base directory>/scripts/loom.py"` (`python` where there is no `python3`). A name such as `codex` or `cursor` is another app on this computer; anything else the user names is a computer, as `ssh` accepts it. If they named neither, ask which.

1. **Plan.** Another app: run `loom spool`. A computer: run `loom spool --to <computer>[:<folder>]`; it is free and changes nothing on either side. Pass on loom's lines as written, also what it leaves out when the other computer runs another system. If it says this copy moved already, or that secret files wait to be put back, pass that on and stop. If it says both copies changed and offers `--rejoin`, ask the user which they want: join them here (step 5), or set one side aside with a normal Move.
2. **For a computer only:**
   - Run `loom tie --reason "moving to <computer>"`. If it prints a `question:` line, ask it; on a yes, run `loom tie --checkpoint`.
   - Go through what the plan offered, one question each: Docker volumes (`--volumes`), each outside file (`--also <path>`), and `--set-aside` or `--in-place` when the project is already there. Say what loom said about each, and add nothing the user didn't choose. Outside files are often keys to whole accounts; signing in again on the new computer is safer where that works.
   - Run the plan again with those options, so the command it prints has them. Settle whatever it lists under `before this Move can run:` with the user first.
3. **Move note.** From this conversation, draft at most 40 lines under exactly these headings: `## Open questions`, `## Choices not recorded yet`, `## Next step`. Only what weave hasn't recorded: a choice that belongs in a Ticket, a spec or a Decision goes there first, and the note names it. No secrets. Nothing to say → skip the note. Show it, and on a yes save it with `loom spool --note -`. If loom prints an unread note, carry over what still holds, show the result, and save with `--note - --replace`.
4. **Hand over.** Another app: tell the user to open this folder there and run weave-run. A computer: give the user the command loom printed, in a code block of its own, to run in their own terminal, and stop.
5. **Rejoin, instead of steps 2 to 4.** Run `loom spool --to <computer>[:<folder>] --rejoin`; it is free and changes nothing on either side. Pass on what comes across, what the user will be asked and which numbers change. Don't choose for them: the command asks in their terminal. Settle what it lists under `before it can run:` first; weave must be paused in both copies, and the user types `/weave-pause` in the other one themself. Then give the user the command loom printed, in a code block of its own, and stop. On Windows it must run in a PowerShell window opened outside the project folder, with nothing else open in it.

Never run a `loom spool` command with `--go`, `--unpack`, `--unlock` or `--undo-rejoin`: those are the user's, in their own terminal. Never read, list or print `.env` files, `.orchestrator/carried/` or `.orchestrator/moves/`, and never copy the project any other way. Never stop a Session.
