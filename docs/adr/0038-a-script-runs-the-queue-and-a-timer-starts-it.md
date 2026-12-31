# A script runs the queue, and a timer starts it

**Status:** accepted (decided in grilling sessions on 2026-12-26 and 27), built in v0.29. Details are in `docs/proposals/unattended-runs.md`. This builds on ADR-0001, which left room for scheduled waking, and amends ADR-0025 (test data) for Unattended runs. ADR-0045 amends it for v0.32: one Change at a time in a repo.

In a trial weekend, one chat ran a queue of builds in several repos. Its context was condensed four times while the rules kept growing. It drifted from the user's rule of one build and one review Session per task, two Sessions ran the same test stack at once, and left-over test data filled the disk. It also made about 11% of all model requests. And a chat can't run when its subscription is used up, which is when something has to wake the work.

**So in an Unattended run weave's Queue script does the Orchestrator's loop without a model. The computer's own scheduler starts it every 10 minutes. It reads the record, does what can be done, and ends.**

## Decisions

- **The Queue script decides everything that a rule can decide:** which Ticket is next, starting Sessions, running checks and suites, starting reviews, merging, and waiting for a reset. Models build, review, and make a single judgement the Queue script asks for.
- **Not a daemon.** Each start reads the repo and the limits, and keeps nothing in memory (ADR-0001).
- **Rules live in settings, not in a chat.** Only the user approves a change. Each rule is shown as enforced by the Queue script, or only told to the Sessions.
- **Only approved Tickets are queued.** Other plans become Tickets through `/weave` first.
- **A new Session for each build and each review,** closed afterwards, never reused or left waiting.
- **One build at a time in a repo, three in all by default.** A second in the same repo starts only if its files, test stack and shared services don't overlap.
- **The Queue script runs the suites,** one at a time per test stack. It deletes only test data it created in this run, and starts nothing new when disk space is low.
- **Installed on the user's yes, and it removes itself** when the work or the agreed time ends. It respects a pause, which only the user ends.
- **One project at a time on a computer,** since the limits belong to the account. A Hub with its repos is one project.
- **It can wait for the end of the week.** loom works out the latest start from the usage left and from how much of the week one short window uses, which it measures.

## Consequences

The computer must be awake, with a laptop's lid open. An ordinary `/weave-run` without a queue still works as before.

## Considered options

- **A timer that starts a fresh `/weave-run`.** This was the first version of this decision (2026-12-26). Every fresh Session has to read and keep the rules again, and pays for it.
- **A hook.** It runs only inside a live Session. Claude Code's hook for a failed turn can't continue it, and each Harness has its own hooks.
- **Each app's own scheduler.** They differ, and one that needs a model fails when the limit is reached.
- **A script the user leaves running.** It ends with its terminal or a restart.
- **An existing skill.** Matt Pocock's `software-factory` (in progress when read on 2026-12-27) is a vocabulary for designing such a system on remote infrastructure. It holds no code to run. Its advice agrees with this design: runs that keep nothing in memory, a cap on retries, and automated checks and review as brakes. weave uses his skills for the planning and the work inside each Session.
