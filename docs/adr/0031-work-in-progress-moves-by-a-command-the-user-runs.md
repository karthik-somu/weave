# Work in progress moves to another app or computer by one command the user runs

**Status:** accepted (decided in a grilling session on 2026-12-22), built in v0.25. Details are in `docs/proposals/move.md`. This extends ADR-0024 (pause and resume), ADR-0016 (secrets) and ADR-0026 (moving folders and repairing worktrees). ADR-0047 amends it for v0.33: the old copy becomes a Test copy instead of a locked one.

People start a project in one Harness or on one computer and want to carry on in another. weave's records are in the repo, so a second Harness on the same computer already picks up the Tickets. Two things are lost:

- **What only the chat holds.** Open questions, choices and the next step that nobody has written down yet.
- **What a `git clone` leaves behind.** On a second computer that means uncommitted edits, Ticket worktrees, unpushed branches, stashes, `.env` files, Docker data, and the weave records that `.orchestrator/.gitignore` covers.

**So `/weave-move` covers both kinds of move. The agent plans it and writes a short note of what the chat holds. For a second computer, the user runs one `loom` command in their own terminal, which copies everything over SSH, checks it, and locks the old copy.**

## Decisions

**1. What does a Move carry?** Always a Move note. To a second computer, also the whole project folder: every repo with its history, Ticket worktrees, uncommitted edits, weave's records and ignored files such as `.env`. Folders that can be rebuilt (`node_modules`, virtualenvs, caches) are skipped and listed.

**2. What is a Move note?** At most 40 lines: open questions, choices not yet recorded, and the next step. The user sees it before loom saves it, and can say no to it. The next `/weave-run` reads it once. It is gitignored, so chat content is never pushed. It isn't a second home for Decisions (ADR-0028): a choice that belongs in a Ticket or an ADR goes there, and the note only points at it.

**3. Who copies?** `loom`, started by the user in their own terminal. The agent only runs the free checks and prints the command. The command refuses to run without a terminal, and prints only file names, counts and sizes, errors included. So no model reads a secret on the way, even if one does run the command.

**4. How does it travel?** Straight from one computer to the other, over the `ssh` the user already has. loom sends its own stream and checks every file by hash at the other end. Nothing goes through GitHub or a file the user carries. herdr isn't needed, so nothing depends on Machines (ADR-0023).

**5. What can be added?** The user chooses each, and loom suggests one only when it finds a sign of it:
- **Docker volumes**, when the project's Compose stacks have them. The stacks must be stopped first.
- **Outside secrets**, files the project uses from outside its folder, such as `~/.aws`. They travel inside the project folder as Carried secrets, so the new computer needs access only to that folder.

**6. What happens to Carried secrets on arrival?** They wait in one gitignored folder that only the user's account can read. The user runs one command in their terminal. It shows each file name and where it goes, asks before replacing anything, puts the files back, and deletes the copy in the project folder. The user can decline any file. No Session starts on the new computer until every file has an answer. `loom selvage` blocks agents from reading the folder where the Harness allows it, and loom can't enforce that elsewhere.

**7. What about running Sessions?** Before a move to another computer, loom pauses the project (ADR-0024) and offers to ask the Sessions it can message to commit and leave a note. It copies only when none is running, names work an earlier Session left on another Machine, which a Move can't bring, and names the ones it can't message so the user can wait for them or close them. Where loom can't check a Session, the user can say it is closed; that is never offered when a Host says it is still working. loom never stops a Session, and there is no force option. It can't see editors, dev servers or agent chats weave didn't start, so the command tells the user to close them and waits for Enter once before copying. A move within one computer waits for nothing. It lists the Sessions the new app can't control.

**8. What if the project is already on the other computer?** loom lists what that copy has and the incoming one lacks. Then the user chooses: set it aside under a dated name, or update it in place. Updating in place keeps a dated copy of everything it replaces or removes. loom suggests it for the unchanged Locked copy of an earlier Move, and setting aside otherwise. A Move never merges two copies.

**9. When is the old copy locked?** Only after the new one has been checked, so an interrupted Move leaves the old copy usable. In a Locked copy, loom allows only a short list of commands that show things, refuses every other one, and says where the project went. It can't be moved from either, since the newer work is elsewhere. The lock stops loom, not an editor or another agent chat, so the command ends by reminding the user not to use the old folder. The lock is a gitignored file, never an event: `events.jsonl` is committed, so a lock recorded there would reach the new copy too. Only the user unlocks it, with one command in their own terminal, which warns first if work has been done on the new computer. Unlocking is what lets two copies drift apart, so an agent isn't left to decide it.

**10. How does it move back?** The same way, in reverse. The Locked copy is the project already on that computer, so Decision 8 applies.

**11. Who deletes the old copy?** The user. Once they confirm the new copy works, loom prints the steps, and says that the old one goes stale and still holds secrets.

**12. What is kept for combining two copies later?** Every Move to a second computer saves a Split record in both copies: the Move id, every repo's branch tips, the Ticket and other plan files as they were, the event count, and a fingerprint of every file. A private ref in git, the Split snapshot, keeps the uncommitted edits themselves and stops git deleting the commits both copies started from. Neither holds the contents of `.env`, other ignored files or outside files, except weave's own plan files where a project ignores `.orchestrator/`. The record is gitignored, readable only by the user's account and never printed, because a short secret can be guessed from its hash. It survives unlocking, and stays until a later Move between the same two folders has finished. Rejoin (ADR-0032) needs both, and they can't be made after the fact.

**13. Which computers?** Any two of Mac, Windows and Linux *(ADR-0041, v0.30; before that, Mac to Mac, and Linux with an "untried" warning)*.

## Why copying `.env` is right here and wrong in ADR-0023

ADR-0023 refuses to copy untracked files to a worker unless the user lists them, because dispatch is automatic: loom would send secrets to another computer with nobody deciding to. A Move is started by the user, for one named computer, and asks for everything. That is the decision ADR-0023 says is missing. Its rule for workers doesn't change.

## Off switch

None. A release needs one when it adds token cost or changes what passes verification (`DESIGN.md`). No gate changes. The note costs tokens only when the user types `/weave-move` and approves the note, and `/weave-run` reads one only if it exists. A repo that never moves behaves as before.

## Out of scope

- merging two copies that both changed (Rejoin, ADR-0032)
- moving live Sessions
- app sign-ins and the macOS Keychain
- moving Areas to another hub (ADR-0028 covers it), and renaming Components

## Considered options

- **Move through GitHub.** It would leave out exactly what a clone leaves out, or publish it.
- **A file or disk the user carries.** It would be a complete copy of the project, secrets included, that someone has to remember to wipe.
- **The agent copies the files.** File names, errors and stray output would pass through a model, next to secrets.
- **rsync.** The macOS version is openrsync, which reports itself as rsync 2.6.9, and Linux has 3.x. Their options differ, and neither replaces a git repo safely in place or leaves the old copy unlocked until the new one is checked. loom needs Python at both ends anyway.
- **herdr.** Its machine support hasn't been tried on a second computer yet, and a Move shouldn't wait for that.
- **Encrypt the Carried secrets.** SSH already encrypts them on the way. On arrival, the key would have to be typed or stored beside them. The rest of the folder, `.env` included, is as readable as it was on the old computer.
- **Delete the old copy automatically.** If something was missed, the old copy is the only place it still exists.
- **Fingerprints only, with no snapshot.** A Rejoin could say that a file changed, but not what it said before, and git could delete the commits it needs.
- **Let an agent unlock.** It would unlock to get past a refusal, and the user would find out later that two copies had diverged.
- **Leave the old copy unlocked.** Two copies that both accept work is how a project ends up needing a merge.
- **A `--force` that copies while Sessions run.** It would copy half-written files, and the Session's later work would stay behind on a Locked copy.
