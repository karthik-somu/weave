# Proposal: Hosts carry Sessions, loom keeps the record (v0.15)

Status: built in v0.15 (ADR-0019). Every decision here was settled in a grilling session on 2026-12-13. "Built differently" at the end lists where the code departs from it. Facts about outside tools were checked against their installed CLIs on 2026-12-13. Items marked *unconfirmed* are checked by the trial.

## The problem

v0.13 (ADR-0018) routes Tickets across Harnesses and Hosts, but every worker still runs loom's protocol. That means about five kinds of call (`pick`, `pick --beat`, `fibre`, `knot`, `splice`), each behind a prefix of five environment variables. The protocol takes room in every brief and role file. Weak models also break it: a free OpenCode model mistyped its model name in 3 of its loom commands.

Each Host can already start, show and wake its Sessions:
- **T3:** `delegate_task`, `t3 thread show`.
- **Orca:** orchestration workers, `worker_done`, `worker-show`.
- **herdr-core:** child terminals, notes to the parent, `hc wait --children`, `hc get`.
- **Hermes:** the kanban board, `hermes kanban show`.

Host boards only know "the agent stopped", not "verified", and one Feature spans several Hosts. So none of them can be the record.

## Who does what

| | Hosts | loom |
|---|---|---|
| Start a Session in a worktree | yes (T3, Orca, herdr, Hermes kanban; ACP, native and manual as before) | makes the worktree; writes the Claim |
| Show it, let the user steer | yes | dashboard shows status |
| Wake the Orchestrator | yes, where it runs inside the Host | `loom wait` everywhere else |
| Record, state, gates | never | always |

## What a worker does

The worker reads its brief and role file and builds test-first. It commits on its branch and writes **one note file**. It runs no loom commands, and its brief has no command prefix.

| Role | Note (in the worktree) | First line | Last line |
|---|---|---|---|
| Implementer, Test author | `.weave/handover.md` | `IN PROGRESS: <one line>` while working, then `DONE` or `NOT DONE` | - |
| Reviewer | `.weave/review.md` | - | `VERDICT: pass` or `VERDICT: fail` |
| Prover | `.weave/proof.md` | - | `PROOF: pass` or `PROOF: fail` |

- **Out of git.** loom adds `.weave/` to the repo's `.git/info/exclude` when it makes a worktree. No tracked file changes, and nothing lands in the diff or the Owns check. The note lives in the worktree because sandboxed Harnesses (Codex `workspace-write`, kanban `dir:`) may not write outside it.
- **Status.** The worker rewrites the `IN PROGRESS:` line at each milestone. That is one small file write.
- **Checkpoint.** At about two-thirds of its window, or after each Test contract item if it can't tell, the worker commits, writes `NOT DONE` with Done / Now / Next / Problems, and ends. Mid-session `knot` calls are gone.
- **Skills.** loom resolves them when it writes the brief: `tdd` for Implementers and Test authors; `code-review`, plus `pstack:blast-radius` or `pstack:benchmark-checklist` when the Ticket calls for them, for Reviewers. The brief names each one's file and the note that comes with it. Fetching follows ADR-0002 (pack, network, cache, local copy, stand-in). The dispatch event records the skills, so the Verification tab still lists them.
- **Where the rules live.** The rules for writing notes are in each role file (`implementer.md`, `test-author.md`, `reviewer.md`, `prover.md`), which the worker reads anyway. A test checks that they match what `collect` parses. A separate skill was considered and rejected (ADR-0019).

## Claims

- `loom shuttle` writes the Claim (`"by": "loom"`) and moves the Ticket to IN_PROGRESS.
- **Liveness.** A loom Claim is live until either of these happens:
  - its Host or exit marker says the Session ended
  - `[run] session_timeout` minutes (default 240) pass with no change to its note, counted from dispatch or the note's last write
- `rethread` pauses a Ticket whose Claim is no longer live. A Claim made by `pick` keeps v0.13's heartbeat rule.
- **Old briefs.** `pick` by an agent named in an older brief takes over loom's own Claim, so a v0.13 brief in flight still works.

## Collecting

`loom collect <ID…>` (Orchestrator only) reads the notes. `loom wait` and `loom rethread` run the same step.

| Note | Result |
|---|---|
| `DONE`, committed, at least one commit | Handover record (the note plus git facts) → AWAITING_VERIFICATION. For a Test author: `**Tests by:**` set → READY. Criteria the note cites are ticked |
| `DONE` with uncommitted work, or no commits | Handover → PAUSED, with the reason in plain words |
| `NOT DONE` | Handover and Checkpoint → PAUSED |
| `IN PROGRESS` and the Session ended | Handover "ended without a final note" with its last status → PAUSED |
| `IN PROGRESS`, still running | nothing recorded; the status is shown |
| `review.md` with a `VERDICT` | the verdict is recorded as `inspect --review` did; VERIFIED when every check passed |
| `proof.md` with a `PROOF` line | loom runs the Proof commands and the can-fail check, as `inspect --proof --note` did |

The note is removed once it is recorded, so the next Session starts clean. The record lives in `.orchestrator/`. Each outcome is printed as one plain sentence the Orchestrator passes on, for example: "auth/01 stopped without finishing: 2 files were changed but not committed. It will resume from its last note."

## Wake-up

- **Inside a Host**, the Orchestrator uses the Host's own wait, then runs `loom collect`:
  - T3: `delegate_task`
  - Orca: the coordinator is woken
  - herdr: `hc wait --children any`
- **Otherwise** `loom wait <IDs>` runs in the background. It watches the note files and polls read-only:
  - T3: `t3 thread show <id> --json`, which gives `thread.status` and `pendingRequestCount`
  - Orca: `orca orchestration worker-show`
  - herdr: `hc get <name> --json`, which gives `state`, `status` and `exit_code`
  - Hermes: `hermes kanban show <id> --json`, which gives `task.status`
  - ACP: the exit marker
- **On a change** it collects and prints the outcome.
- **"Stopped" is not "ended".** A Session that stopped at its prompt with no final note, for example one asking a question, wakes the Orchestrator with "stopped, waiting at its prompt". It is not paused.

## Hosts

- **Worktrees:** loom always makes the worktree and passes it on: T3 folder, Orca `path:`, `hc --cwd`, Hermes `dir:`.
- **Orca:**
  - When the Orchestrator runs inside Orca (`ORCA_TERMINAL_HANDLE` in a terminal, `ORCA_AGENT_SESSION_ID` in an agent chat), loom dispatches with `orca orchestration worker-start --spec-file <brief> --worktree path:<wt> --agent <id> [--model m] --task-title "<ID> <role>" --json`. Orca 1.4.309 accepts `--spec-file` without a Task, and `path:` as the worktree; the v0.13 note said otherwise.
  - If worker-start is refused (for example, orchestration mode is off), loom falls back to `orca agent launch`. loom never turns the experimental setting on.
- **Hermes kanban** (a Host for the Hermes Harness only):
  - Launch: `hermes kanban create "<ID> <role>" --body-file <brief> --assignee <profile> --workspace dir:<wt> [--model m] --idempotency-key weave-<agent> --json`, which returns `id`.
  - Running when `hermes gateway status` says so.
  - Profile: `[host.hermes] profile`, default `default`.
  - It replaces the failing `hermes acp` route. It is on by default only if the trial shows a kanban worker can commit; otherwise it is opt-in through `[run] hosts`. (The trial showed it can, so it is in the default list.)
- **herdr:** `loom bind` runs `hc kill <name>` then `hc rm <name>` for each terminal loom started for the Ticket.

## Unravel

`/unravel` and `loom pattern` show each running Session: its Host, Harness · model, the note's status line, and how long since it changed. Neither ever records anything (ADR-0008). Recording is done by `collect`, `wait` and `rethread`.

## Dashboard

- **Agents tab, per Session:** Host, Harness · model, live status line, time since it changed.
- **Graph:** "stopped, not yet checked" for a Ticket whose Session stopped but hasn't been collected.
- **Verification tab:** the skills each brief gave.

## Compatibility

- **Old verbs keep working.** `pick`, `pick --beat`, `knot`, `splice` and a Reviewer's or Prover's own `inspect` still work, so briefs already in flight finish.
- **No off switch.** The gates are unchanged and token cost goes down, so `DESIGN.md`'s rule doesn't require one.
- **Equivalence test.** It now pins the v0.15 brief against v0.10's: the command prefix and the `pick` line are gone, and the Harness, Skills and Report lines are new.
- **Version.** `LOOM_VERSION = "0.15.0"`.

## Changes, by file

- **`loom.py`:**
  - Claim at `shuttle`
  - `info/exclude`
  - `collect`
  - note status in the snapshot, `pattern` and `wait`
  - skills resolved in briefs
  - new briefs for every role
  - `session_timeout`
  - herdr cleanup at `bind`
  - Host references kept in the Claim
- **`harness.py`:**
  - each launch returns its Host reference
  - `session_state(route, ref)` per Host
  - Orca `worker-start` inside Orca
  - Hermes kanban Host
  - `hc kill`/`rm`
- **`acp.py`:** unchanged; its exit marker is one of the signals.
- **`reference/*.md`:** the four role files give the note rules instead of loom commands.
- **Skills:** `skills/weave-run/SKILL.md` (wait, then collect) and `skills/weave/SKILL.md`.
- **`tapestry.py`:** the status line on the Agents tab, "stopped, not yet checked" on the Graph, skills given on the Verification tab.
- **Docs:** README, DESIGN (v0.15 line), GLOSSARY (Note file, Collect), research notes (Orca, T3, herdr, Hermes kanban).

## Done when

- **Offline tests.** The unit tests pass offline (CI: Linux inside `unshare -rn`, with fake Host CLIs; fake `orca` also as `orca-ide`).
- **Trial on a throwaway repo** in the scratchpad:
  - one Ticket through a running Host and one native
  - each worker runs no loom command
  - loom's gates still hold: machine checks, a Reviewer on another Harness, can-fail, bind

## Trial (2026-12-13)

A throwaway repo in the session scratchpad (`textkit`, one Feature with three S Tickets), with Claude Code as Home. herdr-core (`hc` 0.1.23) and the Hermes gateway (v1.0.3) were running; T3 Code and Orca were not.

| Ticket | Implementer | Route | Reviewer | Result |
|---|---|---|---|---|
| helpers/01 | Claude Code · sonnet | native sub-agent | Hermes on the kanban board (another Harness, chosen by loom) | integrated |
| helpers/02 | OpenCode · a free model | herdr; paused once, resumed | Claude Code, native | integrated |
| helpers/03 | Hermes · nemotron free | herdr first (bad model id in the trial's config), then the kanban board | Claude Code, native | integrated |

**No worker ran a loom command.** The events log has no `pick`, `knot` or `splice`. Every Handover, verdict and state change came from `collect`, which `loom wait` ran itself. These held as before:
- machine checks
- the can-fail check
- Reviewers on another Harness
- `bind` running the suite

`bind` closed every herdr terminal of a Ticket (`hc kill`, `hc rm`).

**Fixed from the trial:**
- **herdr status.** `hc get --json` gives `status` as an object (`{app, state, msg}`), not a string.
- **Already stopped.** A Session already stopped when `loom wait` starts is now reported at once. The Hermes Session that hit the bad model id showed this.
- **Untracked files.** Untracked `__pycache__/` folders made OpenCode's correct `DONE` look uncommitted. Only tracked changes and new files inside Owns count now.

**Hermes kanban.** A kanban worker ran the tests, committed and wrote its note with no approval prompt, so `"hermes"` is in the default `[run] hosts`. The kanban Reviewer's verdict note arrived while its card still said `running`: the board is not the record.

**Not covered here:**
- **Orca's orchestration workers.** Orca's worker-start path and `worker-show` reading are tested only against a fake CLI built from Orca's help. See the follow-up below.

**Follow-up the same day, with T3 Code and Orca running:**
- **T3 Code:** an OpenCode Ticket ran in a T3 thread. `thread start` returned a `threadId` (`mcp:<uuid>`), `thread show` reported `status: running`, and `loom wait` collected the note. The Reviewer was Claude Code, native. The Ticket was integrated. At `bind`, T3 again kept the project, because a thread still exists in it.
- **Orca:** an OpenCode Ticket dispatched from a Session the user ran in Orca went through `agent launch` and wrote its note, and `loom wait` collected it. loom never tried `worker-start`, because that Session had no `ORCA_TERMINAL_HANDLE`. An agent chat in Orca carries `ORCA_AGENT_SESSION_ID` instead, and loom now treats that as being inside Orca too.
- **Orca orchestration workers, retested from the agent chat (an OpenCode Session):**
  - more/03 was pinned to OpenCode and went to a native sub-agent, because native comes before Hosts. That is correct routing, and it showed an OpenCode Orchestrator works.
  - more/04 was pinned to Claude Code and went through `orchestration worker-start` (`via: worker`) as a supervised Claude Code worker in weave's worktree. It committed and wrote its note, and `loom wait` collected it.
  - `worker-show` reported `state: succeeded`, `stage: settled`, which loom reads as ended. Orca reports waiting as `waitingOnHuman`, now read as stopped.
- **ACP** is tested only with the tests' fake agent.

## Built differently

- **Re-dispatching.** A Ticket loom already dispatched is IN_PROGRESS, so `loom shuttle <ID>` refuses it, and says why: "If that Session never started, `loom shuttle <ID> --force` dispatches it again". In v0.13 the state moved only at `pick`, so re-running `shuttle` was harmless.
- **What counts as uncommitted.** A `DONE` note is refused only for changes to tracked files, and for new files inside Owns. New files elsewhere, such as `__pycache__/` and build output, never reach the diff loom checks. The trial showed v0.13's rule (any untracked file) pausing correct work. A refused `DONE` also files a Checkpoint saying why, so the resumed brief points to it.
- **A Session already stopped** when `loom wait` starts is reported at once, not only on the change.
- **`.weave/` is made by loom** at dispatch, so workers only write a file.
- **Skills the brief names** include, indented under each skill, the files of other weave skills its text names (for example `tdd` names `code-review` and `codebase-design`), so a worker never needs `loom fibre`.
- **The Prover** may still run `loom compare`, which changes nothing. A journey Prover for a whole Feature replies only, because the Orchestrator re-runs every Proof with `inspect --feature`.
