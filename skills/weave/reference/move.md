# Moving on elsewhere

For `/weave-move`.

## Another app

Run `weave copies move` and pass on its lines. Write the Move note (below). Then tell the user to open this folder there and run weave-run.

## A Move

1. `weave copies move --to <computer>[:<folder>]` shows the plan; it is free and changes nothing on either side. Pass on weave's lines as written, also what it leaves out when the other computer runs another system. If both copies changed and it offers to join them, ask which they want: join them (step 5), or set one side aside with a normal Move.
2. Run `weave pause --reason "moving to <computer>"`. If it prints a `question:` line, ask it; on a yes, run `weave pause --checkpoint`. Then go through what the plan offered, one question each: Docker volumes (`--volumes`), each outside file (`--also <path>`), and `--set-aside` or `--in-place` when the project is already there. Add nothing the user didn't choose. Outside files are often keys to whole accounts; signing in again there is safer where that works. Run the plan again with those options, and settle whatever it lists under `before this Move can run:`.
3. Write the Move note.
4. Give the user the command weave printed, in a code block of its own, to run in their own terminal, and stop.
5. **Rejoin, for two copies from before v0.33 that both changed.** `weave copies join --to <computer>[:<folder>]` is free. Pass on what comes across, what the user will be asked and which numbers change. Don't choose for them. weave must be paused in both copies. Give the user the command weave printed. On Windows it must run in a PowerShell window opened outside the project folder, with nothing else open in it.

**Move note.** From this conversation, draft at most 40 lines under exactly these headings: `## Open questions`, `## Choices not recorded yet`, `## Next step`. Only what weave hasn't recorded: a choice that belongs in a Ticket, a spec or a Decision goes there first, and the note names it. No secrets. Nothing to say → skip the note. Show it, and on a yes save it with `weave copies note -`. If weave prints an unread note, carry over what still holds, show the result, and save with `weave copies note - --replace`.
