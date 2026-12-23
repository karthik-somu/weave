# A Coordinator runs the Hub, and Leads run larger work in one repo or Area

**Status:** accepted, built in v0.27, part 2 (decided in a grilling session on 2026-12-23). Details are in `docs/proposals/hubs-and-leads.md`. It needs ADR-0035 first, and builds on ADR-0001 and ADR-0034.

One Orchestrator plans, dispatches and checks everything under a Hub. A large piece of work in one department fills its context, and the user can't talk to anyone closer to that work.

**So the Hub's Orchestrator is the Coordinator, and it can start a Lead: an Orchestrator for one repo or Area. The user mainly talks to the Coordinator.**

## Decisions

**1. When is a Lead started?** When a task needs several Tickets and is likely to outlast one Session. The plan shows the choice and its estimated cost. Smaller work goes straight to a worker, and a program repo has no Lead by default.

**2. What does a Lead do?** It splits the work into Tickets, dispatches and checks them, and keeps track in that repo's record. It runs only Tickets under its own repo or Area.

**3. Is it always running?** No. Like every Orchestrator it is a chain of resumable Sessions (ADR-0001).

**4. How does it start?** As its own visible Session in a running Host, so the user can open it and talk to it. With no Host running, the Coordinator gives the user the command.

**5. Who approves its plan?** The user, once per Feature. A yes given to a Lead is confirmed with the Coordinator or in the user's own terminal (the user, 2026-12-23). A Lead never approves its own plan. A Ticket added to a Feature after its approval needs a new yes (the user, 2026-12-23; v0.27.1), and so does a change to an approved Ticket's title, Owns or acceptance criteria (the user, 2026-12-23; v0.27.2).

**6. What if the user changes the work with a Lead?** The Lead records the change in its repo's record, where the Coordinator reads it.

**7. How many run at once?** At most 2 Leads and 3 worker Tickets across the whole Hub. Both can be changed, in the Hub only.

**8. What does the user see?** The dashboard shows the Coordinator, its Leads and their workers as a tree.

## Off switch

One Hub setting turns Leads off, and the Coordinator then runs all the work itself. Leads are on by default, because the user approves each one with its cost.

## Considered options

- **A standing agent per department.** It pays for an extra Session on every handoff, even for small work.
- **A Lead as a hidden sub-agent.** The user couldn't easily talk to it, and it depends on each Harness allowing sub-agents inside sub-agents.
- **Specialties only, with no Leads.** It covers how a field works, but not work too large for one Orchestrator's context.
- **"Orchestrator" for all three.** The user talks to two kinds and needs to tell them apart.

## Built differently (2026-12-23)

What the decisions left open, and how it was settled. More detail is in "Built differently (v0.27, part 2)" in `docs/proposals/hubs-and-leads.md`.

- **A yes the user gives to a Lead is confirmed outside it.** loom can't see who typed the yes, so it takes no approval from a Lead's Session. The Lead shows the plan, and the user approves it with the Coordinator or with a command in a terminal of their own.
- **Where a Lead works, no setting skips the approval:** not `autonomy = "autonomous"` or `[gates]`, in the repo or the Hub, until the Coordinator closes the Lead.
- **An approval covers the Tickets there were at that moment, as they were** (v0.27.1, v0.27.2). One added or changed later waits, and the rest go on. loom can't tell who wrote a Ticket file, so this holds for every Ticket added or changed where a Lead works. Only the title, Owns and criteria count, not notes, State or ticked boxes. Work that had started before the Lead goes on without a new yes.
- **"Several Tickets, likely to outlast one Session"** is at least 3 Tickets, and an estimate above one Session's window. Below that loom starts a Lead only with `--anyway`.
- **The settings are `[leads] max` and `[leads] enabled`,** read from the Hub's config only.
- **These are checks against mistakes, not a security boundary.** An agent runs as the user and can write any file. loom recognises a Lead by its session id and its program, so changed variables or folders don't hide it.
