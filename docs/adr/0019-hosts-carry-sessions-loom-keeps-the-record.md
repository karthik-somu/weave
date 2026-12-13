# Hosts carry Sessions; workers write one note; loom keeps the record and the gates

**Status:** accepted, built in v0.15 (decided in a grilling session on 2026-12-13). Details are in `docs/proposals/host-transport.md`. This amends ADR-0018: it keeps its routing and worktrees, and replaces its rule that a worker reports by running loom.

Under ADR-0018 every worker followed loom's protocol. It claimed its Ticket, beat a heartbeat, fetched skills with `fibre`, checkpointed with `knot` and handed over with `splice`, each time with an exact five-variable command prefix. That costs tokens in every Session, and weak models get it wrong: in the v0.13 trial a free OpenCode model mistyped its model name in 3 of its loom commands. Meanwhile each Host already knows how to start, show and wake Sessions: T3 `delegate_task`, Orca orchestration workers, herdr-core's parent and child terminals, and the Hermes kanban board.

**So Hosts do transport, supervision and wake-up, and loom stays the only record and keeps every gate.**

- **Gates and Host signals.** The gates are Claims, machine checks, the can-fail check, an independent Reviewer on another Harness, rework rounds and integration order. A Host's "done" only means "go and look". It is never "verified", and no Host board is the record, because one Feature spans several Hosts.
- **Claims.** loom writes the Claim when it dispatches (`shuttle`). There are no heartbeats.
- **What the worker does.** It runs no loom commands, and the brief carries no command prefix. It builds, commits on its branch, and writes one **note file** in the worktree's `.weave/` folder, kept out of git through `.git/info/exclude`:
  - `handover.md` for Implementers and Test authors. Its first line is `IN PROGRESS: <status>`, rewritten at each milestone, and finally `DONE` or `NOT DONE`.
  - `review.md` for Reviewers, ending `VERDICT: pass|fail`.
  - `proof.md` for Provers, ending `PROOF: pass|fail`.
- **Checkpoints.** A `NOT DONE` note written at about two-thirds of the context window is the Checkpoint.
- **Skills.** loom resolves the skills a brief needs when it writes the brief, and names their files. Fetching still follows ADR-0002.
- **Collecting.** `loom collect` reads a note and writes the Handover (the note plus git facts), the Checkpoint, the verdict or the Proof. `loom wait` and `loom rethread` run the same step. Then loom moves state and ticks the criteria the note gives evidence for. Only loom edits Tickets.
  - A Session that ended with no final note is recorded as `NOT DONE` and the Ticket is paused.
  - So is a `DONE` note with uncommitted work or no commits, with the reason in plain words.
- **Wake-up.** Inside a Host, the Orchestrator uses that Host's own wait, then runs `loom collect`. Elsewhere `loom wait` watches the note files and polls each Host read-only, at no token cost. A Session is gone when its Host or exit marker says so, or after `[run] session_timeout` (default 240 minutes) with no change to its note.
- **Hosts.**
  - **Worktrees:** loom still makes every worktree and passes it to every Host.
  - **Orca:** used through `orchestration worker-start --spec-file --worktree path:` when the Orchestrator runs inside Orca, since Orca now takes both. Otherwise loom uses `agent launch`.
  - **Hermes kanban:** a Host for the Hermes Harness alone.
  - **herdr:** `bind` closes a Ticket's herdr terminals.
- **Unravel.** It shows each Session's status from its worktree and never records it (ADR-0008).

There is no off switch. Every gate is unchanged and token cost goes down, so `DESIGN.md`'s rule does not ask for one. The old verbs (`pick`, `knot`, `splice` and a Reviewer's `inspect --review`) still work, so a v0.13 brief already in flight finishes.

## Considered options

- **Keep the loom protocol in every worker.** This is the cost and the failure the trials showed.
- **A separately installed "report" skill for workers.** Each Harness loads skills differently, and some load every skill's description into every Session. It must be installed on every worker machine, and an installed copy can fall behind the loom that reads its notes. The rules live in the role file each worker already reads, and a test checks them against `collect`'s parser.
- **A shared `report.md` the brief names.** This costs one more file read per Session for the same lines.
- **Rules generated into each brief.** This makes briefs longer to paste, and role files would no longer stand alone.
- **Status in commit messages only.** It shows nothing between commits, and Reviewers commit nothing.
- **Each Host's own report channel** (`hc send`, Orca `worker_done`, `kanban_complete`, T3's last message). It differs on every Host, native and manual routes have none, and the record would move onto Host boards. These signals are used for wake-up only.
- **A forced structured reply** (T3 `--output-schema`, the final ACP message). It shows no progress, and terminals and manual pasting can't capture it.
- **loom as an MCP server.** It needs setup in every Harness and Host, its tool schemas cost context on every turn, and it leans towards a running service (ADR-0001).
- **The worker edits its Ticket.** That breaks ADR-0003, races with loom's writes, and fails in sandboxes that can't write outside the worktree.
- **Adopting worktrees a Host makes.** Every Host loom uses now accepts an existing folder, so this is not needed.
