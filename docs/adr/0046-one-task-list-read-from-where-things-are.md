# One Task list, read from where things are

**Status:** accepted, built in v0.32 (decided in a grilling session on 2026-12-31). Details are in `docs/proposals/v0-32.md`, section 8.

What was still to do was spread over Tickets, reviews, Decisions, questions of Parked Tickets and pull requests. A thing only the user can do had no place at all.

**So each project has one Task list. It is worked out from the records each time, and only tasks that have no other place are stored.**

## Decisions

- **Nothing is copied.** Tickets and what waits for the user are read from where they are, so the list can't disagree with them.
- **Each task has an owner:** you, agent or both. An agent may add one, marked as added by an agent.
- **Only the user closes their own tasks,** in a terminal with no agent above it. An agent's task closes when its Tickets are merged. A shared one needs both.
- **Added tasks are one file each,** so a Rejoin keeps both copies' tasks. They stay out of git unless the user chooses otherwise, and a Move takes them along.
- **Work starts from Tickets only.** `/weave tasks` turns what an agent can do into Tickets, which the user approves. Tickets behind the user's part wait for it.

## Considered options

- **A file that everyone edits.** It would soon differ from the Tickets.
- **Tickets for the user's own tasks.** Tickets have checks, branches and reviews, which a sign-in or a payment doesn't.

## Cost

Each rebuild also checks whether finished Features are merged. The answer is kept until a branch moves.
