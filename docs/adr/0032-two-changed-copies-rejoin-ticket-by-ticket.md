# Two copies that both changed rejoin one way, Ticket by Ticket

**Status:** accepted (decided in a grilling session on 2026-12-22), built in v0.28, on a record per repo (ADR-0035). Tried between three real computers in v0.33, as part of a switch. Details are in `docs/proposals/rejoin.md`. This extends ADR-0031 (moving work in progress), which leaves this case out. ADR-0047 amends it for v0.33: copies can be joined at every switch, not once per Move.

A Move locks the old copy so that only one accepts work. The user can unlock it, and then both copies may change: different Tickets finished, the same Ticket finished twice, two Ticket 07s, two versions of a plan. ADR-0031 can only set one copy aside.

git alone doesn't solve it. In a trial on two small copies, merging whole branches conflicted as soon as both had changed one Ticket, and the event log conflicted every time. But `loom bind` adds each finished Ticket to its Feature branch as one merge commit, and replaying just the wanted Ticket's commit worked cleanly.

**So the user picks a Kept copy, and loom brings the Incoming copy's work into it Ticket by Ticket. It builds and tests the result beside the Kept copy, and swaps it in only when it is ready.**

## Since v0.33

ADR-0047 changed three things here. A Move no longer leaves a Locked copy that the user can unlock: it leaves a **Test copy**, and there is always one Live copy. The same joining now also runs inside a switch (`loom spool --live`) and to bring in what was done in a Test copy (`--bring`), so it can be done as often as needed: each one leaves a new Split record. And where this text says "Locked copy" below, read "Test copy".

## Decisions

**1. When is a Rejoin offered?** Only for copies made by a Move, when `/weave-move` finds that both have changed. Every Move to a second computer saves a Split record and a Split snapshot in both copies (ADR-0031), so loom knows exactly what each side did since. A Rejoin uses them up: it can be done once per Move.

**2. Which copy is kept?** The one on the computer where the user runs it. The Incoming copy is read over SSH, and never written to except to lock it at the end. So the user pauses it, not loom. To continue on the other computer, the user does a normal Move afterwards.

**3. How does work come across?** Finished Tickets are replayed one at a time, in the order they were finished. So are the user's own commits made outside any Ticket. Work that only one side touched needs no question. Unfinished Tickets come across with their worktrees as they are.

**4. What if both sides changed the same thing?** The user chooses:
- **a Ticket:** loom shows both sides' state, commits, files and results, and suggests the one that got further. The other side's commits stay on a saved branch.
- **a spec, a Ticket's text or the Weave map:** one whole file or the other, after seeing the differences.
- **a Decision:** always the user, with both versions and dates shown, even when one is newer (ADR-0029).

`config.toml` is always the Kept copy's, with the names of the settings that differ listed.

**5. What if both sides gave out the same number?** The Kept copy's numbers never change. The incoming Ticket, Feature or Decision gets the next free one, after the user has seen the list.

**6. How is finished work accepted?** The suite runs on the Kept copy first, so only new failures count, then on the combined result, in its own worktree with its own Compose project (ADR-0016, ADR-0025). An incoming Ticket that conflicts or breaks the suite goes to `REWORK`, with those that depend on it, and the rest carries on.

**7. Does an approval still count?** Yes, if that Feature's plan arrives unchanged. Otherwise the plan needs approving again.

**8. What about work already on GitHub?** loom fetches first, and takes pushed work exactly as it is, so nothing appears twice. If both copies pushed different versions of one branch, it asks which to use. A Rejoin never pushes.

**9. What about things git doesn't hold?** The Kept copy's stay in use. The Incoming copy's uncommitted edits go on a saved branch. For `.env` files, the user chooses in their terminal, seeing only setting names. Databases are never combined.

**10. How is it undone?** The Kept copy as it was stays beside the result under a dated name, and one command swaps back. If work has been done since, undo warns, needs a clear yes, and sets the result aside instead of deleting it. In a hub, every repo swaps or none does.

**11. What happens to the Incoming copy?** It becomes a Locked copy, with guided steps to delete it, as after a Move. The steps name what exists only there.

## Off switch

None. Nothing happens unless the user runs it, and Tickets pass the same checks as before.

## Out of scope

- keeping two copies in step, or more than two copies
- ordinary git clones and other people's copies, which have no record of the split
- combining two sides' work on one Ticket with a model
- combining databases

## Considered options

- **Pick a winner whole.** Small to build, but every useful Ticket on the losing side is brought over by hand.
- **Two-way sync.** The most to build, and it undoes the rule that one copy accepts work.
- **Merge whole branches with git.** It can't leave out one side of a Ticket both finished.
- **An agent combines both versions of a Ticket.** It pays tokens to join two answers to one problem. The other side stays on a saved branch, so a new Ticket can still use it.
- **Review every incoming Ticket again.** It pays again for work that passed. What was never tested is the combination, and the suite tests that.
- **Trust the earlier results.** Nobody would know that the two halves break each other.
- **Change the Kept copy in place.** Uses less disk, but undo would have to put back every branch, Ticket and file.
