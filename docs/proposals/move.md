# Proposal: move work in progress to another app or computer (v0.25)

Status: built in v0.25 (ADR-0031), not yet tried on two real computers. The user agreed the scope and both rounds of review points on 2026-12-22; "Review" at the end lists them. "Built differently" lists what the code settled.

## The problem

The repo holds weave's state, so opening the project in another Harness already works. Two things don't come along:

1. What only the chat holds: open questions, choices, the next step.
2. On a second computer, everything a `git clone` misses: uncommitted edits, Ticket worktrees, unpushed branches, stashes, `.env`, Docker data, and the records `.orchestrator/.gitignore` covers.

## What the user does

### Another app on the same computer

1. Type `/weave-move`, and name the app if they like.
2. Read the Move note and say yes, change it, or skip it.
3. Open the same folder in the other app and type `/weave-run`.

Nothing is copied, paused or locked. loom lists the running Sessions the new app can't control: this Harness's own sub-agents, which end when the app closes, and ACP Sessions.

### A second computer

1. Type `/weave-move mini`, where `mini` is anything `ssh` accepts. The agent shows the plan and helps choose the options.
2. Wait for running Sessions, or close them. Close editors, dev servers and other agent chats that use the folder too.
3. Approve the Move note.
4. Run the one command the agent gives, in their own terminal.
5. On the new computer, put the Carried secrets back with the command loom prints (only if option C was used).
6. Open the project there and type `/weave-run`.
7. Don't use the old folder any more. Once the new one works, delete the old copy with the steps loom prints.

## The options

| | Copies | Suggested when | What the user is told |
|---|---|---|---|
| **A** (standard) | The project folder and its Ticket worktrees, ignored files included | always | This includes `.env` files. Rebuildable folders are skipped and need reinstalling. |
| **B** adds | Docker volumes of the project's Compose stacks | one of its stacks has a volume | Stop the stacks first; loom prints the command. A database's files may not open on a different processor type, and the plan says when the two differ. |
| **C** adds | Files outside the folder that the user picks, by name | a sign that the project uses one (below) | These are often keys to whole accounts, not only this project. Signing in again on the new computer is safer where that's possible. |

B and C can be used together.

**Signs for C**, found without opening any of the outside files:
- compose bind mounts and `env_file:` paths outside the project
- a tracked file that names a home path (`~/.aws`, `$HOME/.kube/config`)
- a known tool in the repo whose settings file exists here, such as a Terraform `aws` provider with `~/.aws`

The user can add any path under their home folder with `--also`. A path elsewhere, such as `/etc`, is only named, for the user to copy. For `~/.ssh`, loom recommends making a new key on the new computer instead.

## Commands

`loom` below stands for the full `python3 …/loom.py`, which is how loom prints every command the user has to run.

| Command | Run by | Does |
|---|---|---|
| `loom spool` | agent | The same-computer plan: the Sessions the new app can't control. In a Locked copy: where the project went, and the steps for deleting this one. |
| `loom spool --to mini[:FOLDER]` | agent | The plan for a second computer, from free checks. Changes nothing on either computer. |
| `loom spool --note -` | agent | Saves the Move note the user approved. |
| `loom spool --to … [--volumes] [--also PATH]… [--set-aside \| --in-place] --go` | **user, in a terminal** | Pauses, copies, checks, then locks this copy. |
| `loom spool --unpack` | **user, in a terminal** | On the new computer: puts Carried secrets back. |
| `loom spool --unlock` | **user, in a terminal** | Unlocks the old copy. If the new one has moved on, it says so and asks again. |

- `FOLDER` is the project folder itself. Left out, it is the same path under the other computer's home folder.
- `--go`, `--unpack` and `--unlock` refuse unless both input and output are a terminal. An agent with a terminal of its own could still run them. The output rule below covers that case.

### The skill

`skills/weave-move/SKILL.md` (`disable-model-invocation: true`, plus `agents/openai.yaml`):

1. Run `loom spool`, with `--to` if the user named a computer. Pass on its lines.
2. For a second computer: run `loom tie --reason "moving to <computer>"` and ask the checkpoint question it prints, as `/weave-pause` does. Go through the options loom suggested.
3. Draft the Move note from the chat, show it, and save it on a yes.
4. Give the user the command loom printed, in its own code block, and stop. Never run it.

## The Move note

- **File:** `.orchestrator/move-note.md`, gitignored. Headings: Open questions, Choices not recorded yet, Next step. At most 40 lines; loom refuses a longer one.
- **What goes in:** only what weave hasn't recorded. A choice that belongs in a Ticket, a spec or an ADR is written there first, and the note names it. No secrets. loom passes the note through `redact.py` as a safety net.
- **Read once:** the next `loom rethread --resume` prints it, then renames it to `move-note.read.md`, so it isn't lost if that Session dies. The next Move replaces that file.
- **Never overwritten unread:** if a note is waiting that no `/weave-run` has read, `--note` refuses and prints it, so the agent can carry over what still holds. `--note - --replace` then saves the new one.
- **Cost:** a few hundred tokens to write and the same to read, only when there is one.

## The plan (`--to`)

Free, and nothing is written on either computer. It uses `ssh -o BatchMode=yes`, so it can't hang on a password prompt. If that can't sign in, loom says so and leaves the far-side checks to `--go`, where the user can type a password.

**On this computer:**
- running Sessions: which can be messaged and which can't
- repos, worktrees, uncommitted files, stashes, total size, and what is skipped, with sizes
- Compose stacks with volumes, and whether they are running
- signs for option C
- work a paused Ticket's Session left on another Machine (v0.21), which a Move can't bring

**On the other computer:**
- its system: Mac to Mac is the supported case. If either one runs Linux, the plan warns "untried" and goes on. Anything else stops the Move.
- `python3` 3.11+, `git`, and the same weave version as here. A command over SSH doesn't read the shell profile, so loom also looks where Homebrew and others install them, and never takes a Mac's own Python 3.9. If one is missing or differs, the Move stops and says what to install or update. loom installs nothing.
- free disk space, and whether the folder can be written (macOS can block SSH from Documents, Desktop and Downloads)
- whether the project folder or its worktree folder exists there, and what it has that this copy lacks: commits, uncommitted files, and other files, by name
- a git user name and email

**Stops the Move, with the reason and the fix:**
- the folder is itself a git worktree (run it from the main checkout)
- this is a Locked copy: the newer work is on the other computer, so moving from here would replace it with older work
- a git operation is under way (`index.lock`, an unfinished rebase or merge)
- a repo borrows objects from outside the folder (`objects/info/alternates`)
- `worktree_dir` is an absolute path, or a folder that holds the project itself
- a file loom can't read
- the project uses Git LFS and the other computer lacks `git-lfs`
- option B with a different folder name, because Compose names volumes after the folder
- from Linux to a Mac, two file names that differ only in upper and lower case

**Listed, and not copied:**
- worktrees the user made outside both folders, with their uncommitted file counts (their commits do travel, in the repo)
- links that point outside the project
- sockets and other special files

## The copy (`--go`)

Each step finishes before the next starts. Until step 6 nothing in the other computer's project folder changes, and until step 8 the old copy isn't locked.

1. **Check again**, with the user's own sign-in. One SSH connection is shared, so they sign in once. loom never turns off SSH's host key check.
2. **Pause** if weave isn't paused, and collect the notes of Sessions that have ended. Stop if any Session is running, and name it. Then say "Close any editor, dev server or agent chat that uses this folder. loom can't see them" and wait for Enter, once.
3. **List** every file: path, kind, permissions, size, time and SHA-256.
4. **Send** into `<folder>.incoming-<id>` beside the destination, readable only by the user. The receiver is loom's own Python, sent over the same connection, so nothing is installed. Running the command again after a break sends only what is missing.
5. **Check** every file there against the list. Then list this copy again and send whatever changed meanwhile. If it is still changing after two rounds, stop and name the files. Then add the `move` event here, write the Split record and the Split snapshot (below), and send and check those too. They are the last things written before the copies part.
6. **Put in place:** set the existing folder aside or update it (below), then rename the incoming folders into position.
7. **Repair and check git:** `git worktree repair` with every worktree's new path, before any other git command. Then, per repo: `git fsck --connectivity-only`, the same branches and stashes, and the same `git status` in every checkout as on this computer. If anything differs, undo step 6 and stop.
8. **Lock** this copy, print what to do next on the other computer, and remind the user not to use this folder: the lock stops loom, not an editor or an agent chat.

If the connection drops between steps 7 and 8, the new copy already carries this Move's id. Running the command again sees that it was checked, and only locks. If the connection drops during steps 6 or 7, loom puts the other folder back; when it can't, running the command again does that first.

**If a Move stops before step 6,** loom says why, and that:
- running the same command again carries on
- weave is still paused here, and `/weave-run` ends that
- `<folder>.incoming-<id>` on the other computer holds part of the project, secrets included, and how to delete it if the Move is given up

A Split record and snapshot left by a Move that never finished are replaced when it is run again, and removed by the next Move that finishes.

**Worktrees go with the project.** Ticket worktrees default to `../<repo>.weave`, outside a single repo's folder, so they are copied as a second folder beside it. In a hub they are already inside. The user's own worktrees inside the folder travel too, and all are repaired.

**What is skipped.** A folder is skipped only if git ignores it, it holds no tracked file, and one of these is true:
- it is `node_modules` or `__pycache__`
- it holds `pyvenv.cfg` (a virtualenv)
- it holds `CACHEDIR.TAG`, the marker that Cargo, pytest, ruff, mypy and others write in their caches

`dist/`, `build/` and anything else is copied, since loom can't tell whether it can be rebuilt. In a Ticket worktree where something was skipped, loom clears the "setup is done" marker (`wtsetup.py`), so the next dispatch runs the setup again. For the main checkouts it lists what to reinstall.

**Left behind on purpose:** `claude-settings.json` (absolute paths; `loom selvage --write` makes it again), `move.json` (each copy has its own; Split records do travel), claims and `.lock`.

**Output.** Every line, errors included, is made of file names, counts, sizes and fixed text. Errors from `ssh`, `git` and `docker` can quote a remote's address or a file's content, so loom prints the command's name and exit code, and writes the full text to a private log that it names. `ssh`'s own prompts go straight to the terminal.

### The project is already there

- **Another project's folder** (no shared root commit with this one): loom stops, and the user picks another folder name.
- **`--set-aside`** renames it, and its worktree folder, to `<folder>.before-<date>`.
- **`--in-place`** makes the folder match the incoming copy, and keeps installed dependencies:
  - each repo's `.git` is replaced whole, never mixed, because leftover branch files would bring old branch tips back
  - a file that is the same stays
  - a file that differs, or that the incoming copy doesn't have, moves to `<folder>.before-<date>`
  - a skipped folder such as `node_modules` stays
- With neither, `--go` asks. It suggests `--in-place` when the folder is the Locked copy of an earlier Move and nothing in it has changed since, and `--set-aside` otherwise.
- Either way the dated folder holds secrets, and the deletion steps include it.

### Docker volumes (B)

- **Which:** volumes labelled with the Compose project of the main checkout or of a Ticket worktree. External volumes may belong to other projects, so they are listed and not copied.
- **Stopped first:** loom refuses while a container that uses one is running, and prints the `docker compose -p <name> stop` command. It never stops a stack.
- **How:** `docker cp` in and out of a container that is created but never started, made from an empty image that loom builds on the spot. Nothing is downloaded, no database runs, and file owners are kept.
- **Arrival:** first under a spare name, compared entry by entry, then under its own name with all its labels, so Compose sees it as its own. If the name is taken there, the existing volume is first copied to `<name>-before-<date>`.

### Outside secrets (C)

- **On the way:** they are sent straight into `.orchestrator/carried/` in the new copy, so the old computer never holds a second copy. The folder is gitignored, mode 0700, files 0600. A list beside the folder (`carried.json`, names only) records where each one belongs, relative to the home folder. It is outside the folder so that loom can still read it when `loom selvage` blocks `carried/`.
- **`loom spool --unpack`** shows each name, its destination, and whether that is new, the same, or already there and different. It asks before replacing a file, and keeps the old one beside it as `<file>.before-<date>`. The user can decline any file. It deletes the copy of each file it put back, and asks before deleting the declined ones.
- **Until every file has an answer,** `shuttle` and every brief that starts a Session refuse on the new computer, and print that command. Declining counts as an answer, even if the user keeps the declined copies in `carried/`.
- **`loom selvage`** always covers `carried/`, beside `.env*`. It works for Claude Code only, and only when Claude Code is started with those settings.

## Running Sessions

- loom uses `open_sessions`, as `loom tie` does, and goes by the state its Host gives:

  | State | What `--go` does |
  |---|---|
  | `ended` | collects its note; it doesn't block |
  | `working`, `stopped` | blocks, and names it |
  | `unreachable` (on another Machine) | blocks: it may still be running there. It clears when the Machine answers or `session_timeout` passes |
  | `unknown` | asks, as below |
- For a Session whose state is `unknown` (native sub-agents, pasted briefs), the Claim stays live for up to `session_timeout`, 4 hours by default. So a Session the user has just closed would still block the Move. For those only, `--go` asks "Is `<session>` closed?". A yes marks the Session as ended: an `IN_PROGRESS` Ticket is then collected and paused, and one waiting for a Reviewer or Prover keeps its state. It is a statement of fact by the user, and it isn't offered when a Host says the Session is still working.
- loom can't see editors, dev servers or agent chats that weave didn't start, and its lock doesn't stop them editing the old copy. So `--go` asks the user to close them (step 2), sends again what they changed during the copy (step 5), and gives the reminder in step 8. An edit made in the old folder after that stays there.

## The lock

- **File:** `.orchestrator/move.json`, gitignored. On the old copy it holds the Move's id, the date and where the project went. On the new copy it holds the same id and the date. What the project looked like is in the Split record.
- **Not an event.** `events.jsonl` gets a `move` event with the Move's id and no computer names, since that file is often pushed. It is written before the Split record, so both copies hold it. It says that a Move began; only `move.json` says that one finished.
- **While locked,** only these run: `help`, `welcome`, `pattern`, `tapestry`, `unravel glance`, `unravel impact`, `selvage`, `fibre` (which then records nothing), `compare` and `spool`. The other `unravel` actions write guides or events. Every command not named here refuses, including ones added later such as v0.24's `weft`, with "This project moved to mini on 2026-12-23. Work there, or run `loom spool --unlock`."
- **A new `git clone`** on the old computer isn't locked. loom can't know about it.
- **Unlocking** compares the new copy's branch tips, uncommitted files and event count with the Split record. If they changed, or the computer can't be reached, loom says so and asks again. It warns that both copies will then accept work, and that weave can't combine them until Rejoin (ADR-0032) is built. It removes the lock only, never the Split record. No agent is given this command to run: the refusal above names it for the user.
- **Moving back** finds the Locked copy at the destination and recognises the id. It suggests `--in-place` if that copy is unchanged, and the user still chooses. The lock goes when the new files are in place. If that copy was unlocked and worked on, the list of what it has that the incoming copy lacks shows it.

## The Split record

A later feature, Rejoin (ADR-0032), will combine two copies that both changed after a Move. It needs to know what the project looked like when the two copies parted, and that can't be worked out later, so every Move to a second computer saves it from the first release. (An app switch makes no second copy, so it has nothing to record.)

- **File:** `.orchestrator/moves/<Move id>.json`, the same in both copies. Gitignored, the folder mode 0700 and the file 0600.
- **Holds:**
  - the Move id and the date
  - every repo's branch tips
  - the text of the Ticket files, and of the other plan files weave reads (specs, the Weave map, the progress digest, Decision entries, External plans). Finished Tickets that v0.24 filed into an Area's `tickets/` count
  - the event count
  - the path, size and SHA-256 of every file copied, ignored and outside files included
- **Never holds the contents of an ignored or outside file,** with one exception: weave's own plan files in a project that ignores `.orchestrator/`. An External plan that git ignores gets a fingerprint only.
- **Never printed.** A short secret can be guessed from its hash, so no command, log, dashboard or brief shows one, and `loom selvage` covers the folder.
- **Written** at the end of step 5, into the incoming copy and beside this copy's older records. One file per Move, so a second Move never overwrites the first.
- **Kept** through unlocking, `--set-aside` and `--in-place`, and carried along by later Moves. loom deletes a record, and its snapshot, only when a later Move between the same two folders has finished, meaning checked and locked, or when a Rejoin has used it.

### The Split snapshot

The record holds fingerprints, which show that a file changed but not what it said. So each Move also keeps a private snapshot inside git, one per repo, in both copies.

- **Where:** `refs/weave/split/<Move id>/<checkout>`, one ref for the main checkout and one for each worktree. It isn't a branch, so it doesn't show in `git branch`.
- **Holds:** a commit of that checkout as it was: tracked files with their uncommitted edits, new files git doesn't ignore, and weave's own plan files even where git ignores them. Its parents are every branch tip and stash, so git can't delete those commits while the ref exists.
- **Leaves out,** by name, with only a fingerprint in the record: ignored files, `.env*` even where git doesn't ignore it, and any file `wtsetup.secret_names` calls secret-looking.
- **Made** with a temporary index file, so the user's staged changes, `git status` and branches don't change.
- **Pushing:** `git push`, `--all` and `--tags` don't send it. `git push --mirror` sends every ref, this one included. If a repo has a mirror remote (`remote.<name>.mirror`), the plan says so, and that repo gets no snapshot unless the user agrees.
- **Removed** with its record.

## Deleting the old copy

`loom spool` in a Locked copy prints the steps, and the user runs them:
1. Check on the new computer that `/weave-run` works and the app starts.
2. Delete the project folder and its worktree folder.
3. Delete any `.before-<date>` folder and any `.incoming-<id>` folder.
4. Remove the Docker volumes, if B was used.

It says why: the old copy goes stale, and it still holds the project's secrets.

## What the new computer still needs

loom prints this at the end:
- install dependencies (the skipped folders, by path)
- sign in to the apps the project uses, such as `gh`, a cloud CLI or a Harness
- check `[machine.*]` in `config.toml`, if there is any: those names belong to the old computer's herdr

`/weave-run` there ends the pause and runs the usual resume checks, which already name environment variables that aren't set.

## Build order

One release, built and tested in this order:
1. the app switch, with the Move note
2. option A: the copy, the Split record, the lock, unlocking and moving back
3. option C: outside secrets
4. option B: Docker volumes. It is the most separate, so it may slip to a later release.

## Changes, by file

- **New `spool.py`:** the plan, the file list, the sender, the Split record and snapshot, the lock, volumes and unpacking.
- **New `spool_far.py`:** what runs on the other computer. One file, standard library only, sent over SSH.
- **`loom.py`:** `spool`; the lock check in `main`, as a list of what is allowed; the Carried-secrets check beside `refuse_if_paused`; the note in `rethread --resume`; `DERIVED` gains `move.json`, `move-note.md`, `move-note.read.md`, `moves/` and `carried/`; `claude_settings` covers `carried/` and `moves/`; `LOOM_VERSION = "0.25.0"`.
- **`wtsetup.py`:** clear a worktree's marker.
- **`status.py`, `tapestry.py`:** a "Moved to" line in a Locked copy.
- **New `skills/weave-move/`**, linked by `install.sh`. `/weave-run` passes on the note.
- **Docs:** README, the welcome page and a `move` help topic, DESIGN, GLOSSARY, and a pointer in ADR-0023.

## Done when

- **Offline unit tests pass**, with a fake `ssh` that runs the receiver in a second home folder, and a fake `docker`:
  - single repos and hubs arrive with the same branches, stashes, staged, unstaged and untracked files, worktrees, permissions and links
  - a different home path works, and so does an old copy at the same path
  - a break at each step leaves the old copy unlocked, and a second run finishes
  - a changed byte on arrival stops the Move
  - set-aside and in-place, including an old branch that must not come back
  - lock, unlock, the warning, and moving back
  - the Split record: the same in both copies, owner-only, no contents of ignored or outside files, still there after unlocking and after a second Move that breaks off
  - the Split snapshot: `git status`, the index and the branches unchanged by making it; uncommitted edits in it; no `.env`, ignored or secret-looking file in it; old commits still there after `git gc`; not sent by `git push --all`; a mirror remote is named
  - an ended Session doesn't block, a working or unreachable one does
  - a Locked copy refuses to be moved from, and refuses `unravel check` and any command it doesn't know
  - an unread Move note isn't overwritten
  - `--go` waits for Enter once, before it copies
  - unpack: new, same, different, declined; the block lifts once every file has an answer
  - a marker secret planted in `.env`, an outside file, a remote URL and a failing command never appears in the output, and neither does any fingerprint
  - `--go`, `--unpack` and `--unlock` refuse without a terminal
- **Trial on this Mac:** throwaway repos moved between two folders through a temporary `sshd` on localhost, and a real Docker volume.
- **Not covered by either:** two real computers, a different home folder name on a real account, macOS's folder permissions over SSH, and Mac to Linux. It is merged marked "not yet tried on two computers".
- **Trial on two computers,** after the merge: a throwaway project before any real one, together with the Machines trial (`docs/proposals/machines-trial.md`).

## Checked so far (2026-12-22, on throwaway data)

- A copied worktree's `.git` file still points at the **original** repo. If the old copy is on the same computer, git commands in the new worktree act on the old repo. `git worktree repair <new path>` fixes both ends, with or without the old copy there. That is why step 7 repairs first. Git before 2.48 doesn't repair it while the original still exists, so loom writes both links itself first.
- `docker cp` through a never-started container from an empty imported image copies a volume and keeps owners and permissions (Docker 29.10).
- A Split snapshot made through a temporary index leaves `git status` and the index as they were, keeps a deleted branch's commit through `git gc --prune=now`, and isn't sent by `git push --all` or `--tags`. `git push --mirror` does send it.
- This Mac's rsync is openrsync, reporting 2.6.9 compatibility.

- Compose takes over a volume loom made with its labels, without a warning (Compose 5.8). One SSH connection serves a whole Move on macOS.

**Trials of the built feature (2026-12-23), with throwaway projects:**
- **Mac to Mac through a real `sshd` on localhost:** about 12,000 files and 455 MB in 13 seconds, with a worktree, a stash, uncommitted edits, `.env` and a real Docker volume whose owners and permissions arrived unchanged. Compose used the volume without a warning. `--unlock` looked at the other copy and asked.
- **Mac to a Linux container** (Debian, Python 3.11, no network): the same project arrived with the same git status, and `loom rethread --resume` ran there.
- **The user's second computer runs Windows,** which is out of scope: it has no `sh`, so loom would stop with "Moving to Windows isn't supported". That message is tested only with a fake `ssh`, because signing in there needs a password.

**Still untried:** two real computers, a password typed at `ssh`'s prompt, macOS's folder permissions over SSH, a move from Linux, and a real database's files.

## Built differently

- **Sent again more often.** The copy is compared with this one after sending, before the Split record and again just before step 6, so an edit made late stops the Move instead of staying behind.
- **Docker volumes shared by name.** Volumes on another driver or with mount options, and unnamed volumes, are named in the plan and never copied.
- **A volume in the way** must not be held by a container there, even a stopped one, because Docker can't replace it then.
- **Files outside the project are found by a few signs:** compose paths, home paths in tracked files, and AWS, Google Cloud, Azure and Kubernetes use. `--also` takes at most 2,000 files a time and no links.
- **Not carried:** Finder tags and other extended attributes. A hard link arrives as a separate file.
- **New files over 100 MB** stay out of the Split snapshot, with a fingerprint in the record.
- **`~/.weave/computer-id`,** a random name on each computer, lets a later Move know that it joins the same two folders. It is made by the first `--go`.

## Review

**Accepted by the user on 2026-12-22, first round:**
1. The build order above, in one release. Docker volumes may slip.
2. Mac to Mac is supported. Linux is allowed, with an "untried" warning.
3. Outside secrets go straight into the new copy's folder, instead of being gathered on the old computer first.
4. No Session starts on the new computer until every Carried secret has an answer. Declining is one.
5. For a Session loom can't check, the user can say it is closed. This is never offered when a Host says it is still working.
6. `--go` asks the user to close editors, dev servers and other agent chats, waits for Enter once, and ends with a reminder not to use the old folder.
7. It is merged marked "not yet tried on two computers". The trial uses a throwaway project first, together with the Machines trial.

**Second round, the same day:**
1. Only the user unlocks an old copy, in their own terminal.
2. A Locked copy refuses every command that changes project state, and still shows status, the map and the dashboard.
3. loom suggests updating in place for the Locked copy of an earlier Move, and setting aside otherwise. The user chooses.
4. Only folders that are surely rebuildable are skipped.
5. loom stops before copying if weave, Python or git is missing or too old on the other computer, and says what to install.
6. The names; plain `ssh`; output of file names, counts and sizes only; the lock after the check; the Move note never committed; no off switch; Carried secrets in one private folder; an app switch that waits for nothing; the out-of-scope list in ADR-0031.
7. A private Split snapshot in git, in both copies.

**Order, changed the same day:** the first round put move before the Decisions work (ADR-0029, ADR-0030). The user then decided that v0.24 is built and merged first, and that they will say when to build this.

**Gaps closed after the second round,** from reading the code and a test on a throwaway repo:
- An ended Session still shows in `open_sessions`, so it would have blocked a Move for good.
- `loom unravel check` writes an event, so a Locked copy can't allow all of `unravel`.
- The `move` event has to be written before the Split record, or the two histories differ from the start.
- A Move that breaks off leaves a partial copy, secrets included, on the other computer, and the project paused.
- A Move out of a Locked copy would have replaced newer work with older.
- An unread Move note could have been overwritten.
- v0.24 files finished Tickets into their Areas, so plan files are no longer all in `.orchestrator/`.
