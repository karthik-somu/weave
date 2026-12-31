# A project has one Live copy, and its other copies are for testing

**Status:** accepted (decided in a grilling session on 2026-12-31), built in v0.33. Details are in `docs/proposals/v0-33.md`. This amends ADR-0031, where a Move locks the old copy and only the user copies, and ADR-0032, where two copies can be joined once per Move.

A Move is made for going on elsewhere: it copies everything and locks the copy it leaves. People also want to keep working where they are and use another computer only for tests. And whoever switches between computers needs a safe way back, with nothing lost.

**So a project has one Live copy, which alone approves, queues, merges and pushes. All others are Test copies. A Move is now two steps: make a copy, then make it the live one.**

## Decisions

- **Switching brings everything together first.** What can't be joined, such as a second version of a database, goes into a dated folder in the new Live copy. "Safe to delete" is said only after every file has been checked. No code is pushed. A small hidden mark on GitHub says which copy is live; for a public repo weave asks first.
- **The Live copy belongs on the computer the user mainly works on.** weave reminds them. When it is out of reach, only the user can make another copy live, and the old one becomes a Test copy as soon as the two connect.
- **Every copy holds a note that says which kind it is.** A script writes it, git ignores it, and it is never copied along. A line in weave's block in `AGENTS.md` sends every Session to it. loom's own refusals don't depend on anyone reading it.
- **Agents never work in a Test copy that holds secrets.** In the Live copy, the agent's own app has to block the secret files, and weave runs what needs them from outside the agent. They may make copies without secrets by themselves. Secret files go over by script, from a list that the user approved, and agents only start approved test commands there, through weave.
- **A Test copy can read from GitHub but not push.** Without its link to GitHub, weave there couldn't see merged pull requests or newer code.
- **A Change can be lent to a Test copy,** which then plans, approves and builds that one and nothing else. The Live copy leaves it alone meanwhile, and only the Live copy merges it. This is an exception to one Change at a time in a repo (ADR-0045), only for Changes that share no file.
- **Copies aren't kept in step in the background.** weave shows how old each is and offers a refresh when the user pauses or a run ends.
- **There are no Locked copies any more.** Those from earlier Moves become Test copies when the new weave first runs in them.

## How it was built

- **One way to join.** A switch, `--bring` and the old Rejoin use the same code. A switch builds the joined copy beside the project, delivers it as a Test copy, and only then changes the kinds: first the old Live copy, then the new one. A break before that leaves the old one live.
- **The Split record is the base for everything:** what changed in a Test copy, and what a joining compares with. Each copy, refresh and switch writes a new one.
- **A lent Change comes back by itself, not by a joining of the whole copies,** so the Live copy needn't pause. Its branch, Tickets and history are fetched and tried in a worktree together with the work here, and only then taken over. Only the Live copy reaches out.
- **Every computer has a Session limit** (`loom limits`), set from its processors and memory, since lending puts several builds beside each other. It counts all projects there and a Helper's jobs, and full test runs take turns.
- **The push block is an address git can't use.** It stops `git push` to the remote's name from a terminal and from apps that use git. It doesn't stop a push to an address typed by hand, or `gh pr merge`.

## Considered options

- **An extra kind beside today's Move.** Smaller to build, but it leaves two rules for the copy that isn't in use, and a Locked copy can't run a test.
- **Two copies that both accept work.** ADR-0032 shows what joining them costs. One Live copy avoids most of it.
- **Copy through GitHub.** It leaves out uncommitted work and private files, or publishes them.
- **Trust the note alone.** A model can skip a file, so the commands refuse as well.
