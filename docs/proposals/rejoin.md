# Proposal: rejoin two copies that both changed (v0.28)

Status: built in v0.28 (ADR-0032), not yet tried on two real computers. "Built differently" lists what the code settled. It builds on the move feature (ADR-0031, `docs/proposals/move.md`) and on a record per repo (ADR-0035).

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

## In a Hub (adapted 2026-12-23, after v0.27)

When this was agreed, one record in the Hub held everything. Since v0.27 each repo of a new-style Hub keeps its own Tickets, events and Decisions, and the Hub keeps Hub tasks, Lead records and its own work (ADR-0035, ADR-0036). A Move still takes the whole Hub, so a Rejoin does too. It is run in the Hub, as a Move is. Every rule below is one of ADR-0032's, applied once per record. None needed a new decision.

| What | In a Hub with a record per repo |
|---|---|
| Event logs | Each record's log is joined with the same record's log in the other copy. Lines never cross from one record to another. The Split record's `events` says where the Hub's logs parted, and `records` says it for each repo. |
| Numbers | Counted inside one record. `infra` and `api` may both have `auth/07`, and only two `auth/07` in the same record clash. Decision ids are counted per repo, as `loom bind` does. |
| Hub tasks (`tasks/<slug>.md`) | A plan file: changed on one side, it comes across; changed on both, the user chooses one whole file. Two new ones with one slug are two things, so the incoming one takes the next free slug. |
| A Hub task that names a renumbered Feature | loom changes the name in the incoming parts, since it can tell them apart. |
| Parts that would wait for each other in a circle | Checked after the join. loom doesn't pick a side: it says so, and the user edits the order with `loom braid`. |
| Lead records (`leads/`, `lead-note*.md`) | Plan files, one per place, so two for one place are a choice and never two Leads. |
| Seats and running Leads | They belong to one computer and never cross. Any Claim or running Lead in either copy stops the Rejoin, in any record. |
| Pause | The Hub's pause covers its repos. Both Hubs must be paused; a repo's own pause isn't asked for. The result is still paused, and `/weave-run` ends that. |
| Approval | Per Feature, per record. |
| Swap and undo | The Hub's folder holds its repos, so one rename moves them all. Repos' worktree folders are renamed in the same journalled step, and a break puts every one back. |
| A repo only the Incoming copy has | Its folder comes across whole. `config.toml` stays the Kept copy's, so loom names the repo and says how to add it. |

**A Hub from before v0.27** keeps one record for all its repos, and works as first designed: one log, one set of numbers, with each Ticket's branch looked up in the repo it names.

**A Split record from before v0.27** has no `records`. Three cases:
- **Neither copy changed its layout:** nothing differs. One log, whose length the record has.
- **Both copies moved to a record per repo since:** the record doesn't say where the repos' logs parted. Both conversions copied the same lines first, so loom takes the lines both logs start with. A Ticket's old text is looked up under its old path. The conversion rewrites Tickets, so loom may ask about one that only one side really changed; it never decides wrongly by itself.
- **Only one copy did:** loom stops. It names the copy to convert with `loom workspace records --apply`, as it stops for two weave versions.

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

## Built differently

- **Commands.** `loom spool --to COMPUTER[:FOLDER] --rejoin` is the plan, which an agent may run. The user adds `--go` in their own terminal. `loom spool --undo-rejoin` goes back.
- **A folder of its own.** `<project>.rejoin-<id>`, readable only by the user, holds a mirror of the Incoming copy, the result while it is built, and the answers. The mirror takes from this computer whatever both copies have, so only what differs is sent. The plan makes its mirror in a temporary folder, leaves out files that may hold secrets, and deletes it. The build needs free space for about two more copies.
- **Recovering by hand.** If the computer stops in the middle of the swap, the project folder may be missing, and loom can't run without one. Before the first rename loom prints a command that puts everything back and needs only Python.
- **A swap or an undo that broke off.** Until it is put right, loom starts no work in the project and names the command that finishes it. If every rename was done, that command finishes. If not, it puts the folders back. A joined copy that holds work done meanwhile is set aside under `.rejoined-<date>`, never deleted.
- **Before the lock** loom looks at the Incoming copy once more. If work was done there after it was read, loom names it, locks the copy, doesn't suggest deleting it, and says how to bring that work: undo, unlock there, and do the Rejoin again. A running Session there stops it first.
- **Every finished Ticket is checked at the end:** if its change is on no branch of the joined copy, it goes to `REWORK`. If git refuses a commit for another reason than a conflict, the Rejoin stops.
- **Dependents on this side too.** A Ticket finished here that builds on one whose version from here isn't in the result goes to `REWORK`, and its commit is taken out.
- **A version not chosen that is on another branch,** such as `main`, because it was merged there with other work, stays there. loom names the branch and the Ticket.
- **This copy's old commits.** When a branch is made anew, its old tip is kept on `weave-saved/<id>/kept/<branch>`.
- **A branch is taken as it is** when this copy has nothing of its own on it and nothing needs a new number. Commits are replayed only otherwise.
- **A Ticket already on GitHub but not chosen** is taken back with a commit of its own, since pushed history isn't rewritten. When the choice was the other copy's version and this copy's isn't pushed, its commits are left out, also when the other copy never touched that branch. An unfinished Ticket begun on such a commit still holds it, so loom names that Ticket.
- **Two pushed versions of a branch.** The chosen one is taken exactly. Finished Tickets of the other are replayed on it. Other commits only in the version not chosen stay on a saved branch, because they are often the same change, amended.
- **No suite.** In a repo with no suite set, the Verify commands of the arriving Tickets are run instead.
- **Approval** holds when a Feature's spec and Tickets are, apart from their progress, what one side had approved. So two sides that each added a Ticket to one Feature need a new yes. Its `READY` Tickets go back to `PLANNED` until then.
- **A Ticket's own yes** (ADR-0036, v0.27.1, v0.27.2) goes with the text it was given for, in the copy the Ticket comes from. A Ticket that waited there because it was added or changed still waits after the join. A new number alone needs no new yes. A yes given in the other copy counts only for the same text. A finished Ticket that goes back to `REWORK` keeps the yes it was finished under. A yes from before v0.27.2 recorded no text and still has none: the text counts as it is when a Lead is next started.
- **Time order** uses each computer's own clock. If one is wrong, events of the two sides may be in the wrong order, but each side keeps its own.
- **Unfinished Tickets** come with what is staged and with a merge that was going on. This copy's side of a Ticket the user gave up is kept on `weave-saved/<id>/kept/…`.
- **This copy's uncommitted edits** stay in the checkout when its branch moves on, joined with the incoming changes. Where both changed the same lines, this copy's file stays and is named.
- **No network.** If the fetch fails, loom asks whether to go on with what the two copies last saw of the remote. The default is no.
- **Not joined:** submodules changed in the Incoming copy are named, and so are ignored files that aren't settings. A repo that only the Incoming copy has comes across whole, with its worktrees, and loom prints how to add it to the Hub.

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
