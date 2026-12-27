# An unattended run goes on past the user's reviews, provisionally

**Status:** accepted (decided in a grilling session on 2026-12-26), built in v0.29. Details are in `docs/proposals/unattended-runs.md`. This amends ADR-0020 (sign-offs) and ADR-0029 (Decisions) for Unattended runs only.

A high-risk Ticket, a sign-off or a proposed Decision holds up its Ticket until the user answers, and every Ticket behind it. In one real plan, two high-risk Tickets held up 9 of 13. Most of these answers don't need to come first, because the work can go on without reaching `main`.

**So in an Unattended run, a Ticket that passed every check and an independent review is merged into its Feature branch as Provisional. The work behind it goes on, and the user's review comes later.**

## Decisions

- **The user chooses it.** `supervised` stays the default, with the stops it has today. When a plan of at least two Tickets is approved on a subscription, `/weave` offers an Unattended run.
- **Stops are cleared first.** Planning lists every point where the run could need the user, and settles them in one round.
- **Nothing is accepted for the user.** Decisions stay `proposed`. A Feature isn't ready, and nothing in it that waits for the user reaches `main`, while a review is unanswered (ADR-0040).
- **Effects outside the repo always wait:** deploying, sending messages, spending money, changing live data.
- **Questions:** a choice that is easy to undo and inside the criteria takes a logged default. Any other is Parked, and other work goes on.
- **After a third failed review,** one more try on the strongest model, then Parked.
- **A rejected Ticket is fixed forward.** A fix Ticket goes first, and what was built on it is checked again. If the whole approach is rejected, the Feature branch is built again without it.

## Consequences

Rejecting a Provisional Ticket can cost the work built on it. The run does work that rests on nothing Provisional first, so what is lost is mostly usage that would have lapsed.

## Considered options

- **Keep every stop.** Safe, but the run ends within a few Tickets.
- **Set the Ticket aside and do only unrelated work.** Risky Tickets tend to be foundations, so little is unrelated.
- **Skip the user's review.** Checks and a second model don't replace it.
- **A separate branch for Provisional work.** Every later Ticket would have to be merged twice. The Feature branch is already apart from `main`.
