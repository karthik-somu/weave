# Proposal: rejoin two copies that both changed (v0.28)

Status: agreed, not built (ADR-0032). It needs the move feature first (ADR-0031, `docs/proposals/move.md`), and is built after v0.27 gives each repo its own record (ADR-0035). The Hub steps below assume one record in the Hub, and need adapting to that before the build. Command and file names here are suggestions until it's built.

## The problem

After a Move, the old copy is locked. If the user unlocks it and works there, both copies hold work the other lacks, and choosing one loses the other's.

## What the user does

1. Go to the computer whose copy they want to keep, and type `/weave-move` with the other computer's name. loom sees that both copies changed since the split and offers a Rejoin, next to setting a copy aside or updating it in place.
2. Read the plan: what comes across by itself, what needs a choice, which numbers change.
3. Run the one command it gives, in their own terminal, and answer its questions there.
4. Type `/weave-run`. Tickets that didn't fit are waiting as `REWORK`.
5. Once it works, delete the leftovers with the steps loom prints.

## What it starts from

Every Move to a second computer leaves a Split record and a Split snapshot in both copies (`docs/proposals/move.md`):
- the **record** says what each branch, plan file, event count and file fingerprint was
- the **snapshot** holds the uncommitted edits as they were, and keeps the commits from that moment

Both copies must hold the same Move's record. Without it there is no Rejoin: loom says so and offers the other two choices. If only a snapshot is missing (a repo with a mirror remote), loom goes on, and for a file that was uncommitted at the split it shows both versions without the original.

## Steps

Until step 8 the Kept copy is unchanged.

1. **Check:** both copies paused, no Session running, the same weave version on both, the same Split record in both, enough disk space. The Kept copy may be a Locked copy; the result is unlocked.
2. **Fetch** each repo's `origin`, in the new folder only.
3. **Compare** each side with the record, and sort every Feature, Ticket, plan file, Decision and branch into: unchanged, changed on one side, changed on both.
4. **Ask** for each thing changed on both, and show the list of new numbers. Answers are saved. A second run reuses them, and asks again only about what has changed since.
5. **Build** in a new folder beside the Kept copy, starting as a copy of it:
   - bring the Incoming copy's commits in as saved branches, `weave-saved/<id>/<branch>`
   - take what is already on GitHub as it is
   - replay the rest in the order it was finished: each Ticket's merge commit, and the user's own commits
   - copy unfinished Tickets with their records and worktrees
   - join the two event logs from the split onward in time order, dropping nothing
6. **Test:** the suite on the Kept copy's code, then on the result. If there is a new failure, go back and test Ticket by Ticket to find which one caused it.
7. **Settle misfits:** move them to `REWORK` with a note saying what conflicted or failed, and rebuild without their commits.
8. **Swap:** rename the Kept copy to `<folder>.before-<date>`, rename the result into its place, and repair the worktrees before any other git command (as ADR-0031 does). Undo renames them back and repairs them again. A hub swaps all its repos or puts them all back.
9. **Lock** the Incoming copy, remove the used Split record and snapshot from the result, and print what's next.

## Changed on both sides

| What | What happens |
|---|---|
| Different Tickets of one Feature | both come across, no question |
| The same Ticket | the user chooses; the furthest along is suggested |
| Finished on one side, cancelled on the other | the user chooses, with no suggestion |
| A spec, Ticket text, the Weave map | the user chooses one whole file |
| A Decision (one entry, not the whole `DECISIONS.md`) | the user chooses; entries only one side has come across |
| Finished Tickets filed into an Area (v0.24) | treated as Tickets, wherever the file is |
| `config.toml` | the Kept copy's; differing names listed |
| `.env` and other ignored settings files | the user chooses per setting, names only, in the terminal |
| Uncommitted edits | the Kept copy's stay; the other's go on a saved branch |
| Docker volumes | not touched |
| `STATE.json`, `STATUS.md`, the dashboard, Area indexes, `CHANGELOG.md` | rebuilt |

## Numbers

- Only things created after the split can clash. A number that both sides had at the split is the same thing.
- The incoming one takes the next free number that neither side uses.
- loom changes the mentions it can tell apart: `Blocked by`, record folders, branch names, and Tagged mentions in lines the Incoming copy added since the split. Commit messages keep the old number. Anything else is listed for the user.
- Two Features with one slug are treated the same way. Approval is recorded by slug, so joining the event logs without a new slug would approve both plans.

## What the code has to allow for

- `INTEGRATED` is a final state today (`TRANSITIONS`). A Rejoin needs its own way to put an incoming finished Ticket into `REWORK`, which nothing else may use.
- `cmd_bind` already merges, runs the suite, checks for clashing Decision ids and sends a misfit to `REWORK`. Share its parts instead of writing them again.
- A replayed Ticket gets a new commit id, while its events and records name the old one. A `rejoin` event lists old and new ids, and new numbers, so both can be followed.
- Event times are to the second, so lines with the same time keep their order within each copy.
- `cmd_adopt` stops when a Feature name is taken. Rejoin renumbers, so the two don't share that step.

## Done when

- **Offline tests pass**, with the fake `ssh` from the move feature:
  - each row of the table above, for a single repo and a hub
  - the same Ticket finished on both sides, with either side chosen, and a later Ticket still arriving
  - clashing Ticket, Feature and Decision numbers
  - a misfit and its dependents go to `REWORK` while the rest arrives
  - a suite that already failed doesn't count against incoming work
  - work already on GitHub isn't duplicated
  - a break at every step leaves the Kept copy usable, and a second run finishes
  - an Incoming copy that isn't paused stops the Rejoin and isn't changed
  - an uncommitted edit at the split, changed on both sides, is shown with its original
  - undo straight away, and undo after new work
  - a planted secret never appears in the output
- **A trial on two real computers** with a throwaway project, after move has had its own.

## Checked so far (2026-12-22, on throwaway repos)

- git's own merge of two changed copies conflicts on `events.jsonl` and on a Ticket file both changed. Different Ticket files merge.
- Replaying one Ticket's merge commit (`git cherry-pick -m 1`) brings that Ticket without the conflicting one before it.

## Settled after the grilling (2026-12-22)

1. A commit of the user's own that conflicts isn't a Ticket, so it can't go to `REWORK`. It stays on its saved branch and is listed.
2. The event logs are joined in time order.
3. Finished on one side and cancelled on the other always goes to the user.
4. Both copies must be on the same weave version.
5. loom doesn't pause the Incoming copy itself, since it only reads it. If it isn't paused, loom stops and asks the user to run `/weave-pause` there.
6. A Rejoin can be done once per Move. It uses up the Split record, so if the Incoming copy is unlocked and worked on again, that work can't be rejoined. Unlocking says so. The next Move makes a new record.
