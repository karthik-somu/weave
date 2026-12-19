# A safe pause, a derived status file, and free checks on resume

**Status:** accepted, to be built in v0.20 (decided in a grilling session on 2026-12-20). Details are in `docs/proposals/pause-status-runtime.md`. This extends ADR-0001 (resumable sessions, not a daemon) and ADR-0004 (Ticket files are canonical, state is derived).

People work on one project for a few days, then another, and come back weeks later. weave already keeps everything needed to resume in the repo: `/weave-run` recovers with `rethread`, and `/unravel` describes where things stand. Three things are missing:

- **A deliberate stopping point.** Nothing stops weave starting new Sessions while the user walks away. Nothing lists what is still running, and nothing records why the user stopped.
- **A status you can read.** State lives in Ticket files, `events.jsonl`, `STATE.json` and the dashboard. None of them is a page that says what's done, what's running and what comes next.
- **Checks on return.** On resume, loom doesn't say whether someone else changed a branch, a Session died, or a service the work needs is down.

**So `/weave-pause` stops new work without stopping running work, loom writes a readable status file from its state for free, and resuming starts with free checks.**

## Pausing

- **The command.** `/weave-pause ["reason"]` is a user-typed skill (`disable-model-invocation: true`) that runs `loom tie`.
- **What it records.** `loom tie` appends a `pause` event, with the reason, to `events.jsonl`. Events are committed, so another session or computer sees that the project is paused.
- **What stops.** While paused, `loom shuttle` and `/weave-run`'s dispatch step, the only ways a Session starts, refuse. `loom wait` keeps watching and collecting notes, because it never starts a Session (amended 2026-12-20). `/weave-run` appends a `resume` event and clears the pause.
- **Running Sessions are never stopped.** `loom tie` lists each one, with its Host, Harness, model and Session state, read from the Host as `loom wait` reads it. Where the Host can deliver a message (herdr `hc send`, and T3 or Orca where they can), it offers to ask each Session to commit and write a `NOT DONE` note now. Native sub-agents and ACP Sessions can't be messaged, so they are only listed. Notes are collected on resume, as always.
- **The user's own changes.** Uncommitted changes in the main checkout, or in a hub's children, belong to the user, not to a Ticket. `loom tie` lists them by repo with a file count, and never commits, stashes, resets or cleans them.

## The status file

- **Written by loom.** loom writes `.orchestrator/STATUS.md` from its state each time it rebuilds that state, with no model. It is gitignored and rebuilt, like `STATE.json` and `dashboard.html`. The committed Ticket files stay the record, so a fresh clone rebuilds the same file.
- **Sections:**
  1. Paused since `<date>`: `<reason>` (only while paused)
  2. Features: what each is for, and its progress
  3. Done: integrated Tickets, with commits or PRs
  4. Running: each Ticket's worktree, branch, Host · Harness · model, Session state and note status line
  5. Next: the ready Tickets, in dependency order
  6. Blockers and decisions: paused Tickets with their reasons, and gates waiting for the user
  7. Decisions: links to `docs/adr/`
  8. Git and worktrees: one table row per worktree (task, path, branch, uncommitted changes, Session)
  9. Runtime: per worktree, its Compose project name, services, published host ports and whether the stack is running, plus volumes left by bound Tickets and isolation warnings (ADR-0025). It never shows environment values.
  10. Safety: which gates are on, and "ACP approves every request (logged)" where `dispatch = "acp"` is set
- **Read-only beside it.** A `project-status.md` that the user or another skill wrote is an External plan's progress doc. weave never writes it (ADR-0007), and `PROGRESS.md` summarises it as before.

## Resuming

`/weave-run`, and `/unravel` at `glance`, start with checks that cost no model:
- branches and worktrees changed since the pause by anyone other than loom's own Sessions
- which Sessions are alive, stopped at a prompt, or gone
- uncommitted changes that appeared since the pause
- stacks that aren't running (`docker compose ls`)
- environment variables that the Outside services' sign-in facts name (the setting names the Deployment picture cites) and that aren't set (names only, never values)

Each finding gets one line. The user is asked only what loom can't decide.

## Amendments

- **2026-12-20: only what starts a Session refuses.** The first draft also blocked `loom wait`. But `wait` never starts a Session, so blocking it stopped no new work, and it stopped the notes being collected that this ADR says are still collected. The guard sits in `shuttle`, which every dispatch, rework included, goes through.

## Considered options

- **Pause stops Sessions.** Stopping a Session mid-edit can lose work, and the record can't tell a stopped Session from a finished one. Letting it finish and collecting the note is safe.
- **Stash or commit the user's changes at pause.** Those changes aren't weave's, and a tidy-looking repo isn't worth a surprise later.
- **A committed status file.** It would change on every loom command and fill git history with noise. It's derived from committed files, so committing it adds nothing.
- **weave writes the user's `project-status.md`.** That breaks ADR-0007, and it would race with whoever else writes that file.
- **The model writes the status.** It costs tokens every time and differs from run to run. Everything in it is already in loom's state.
- **Check credentials by value.** Reading secrets to check them is the thing weave avoids. Names are enough to say something is missing.
