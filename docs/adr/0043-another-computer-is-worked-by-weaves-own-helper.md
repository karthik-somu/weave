# Another computer is worked by weave's own helper, and code reaches it through GitHub, a shared folder or herdr

**Status:** accepted, to be built in v0.31 (decided in a grilling session on 2026-12-28). Details are in `docs/proposals/v0-31.md`. This amends ADR-0023, which reached Machines through herdr only and rejected both GitHub and a shared drive for moving code.

People already have ways to work on several computers: T3 Code, Orca or herdr. T3 and Orca can start a Session on another computer, but no way was found for loom to run a check there through T3 without an agent in between, so the result would pass through a model.

**So weave runs on the other computer too, as a Helper. The main computer gives it one job at a time. It starts the Session with that computer's own app, runs the checks itself and sends the result back.**

## Decisions

- **The Helper has no model.** That computer's own timer starts it (ADR-0041).
- **It never chooses Tickets and never merges.** The main computer keeps the record, checks each result and merges one Ticket at a time.
- **It obeys one main computer,** paired once with a code. It runs only approved commands, and can be turned off on either computer.
- **Code travels through GitHub, a shared folder or herdr.** Jobs and results go the same way, except that a public project's never go through GitHub.
- **Nobody works inside the shared folder.** It only holds packed commits, jobs and results.
- **An app gets unattended work only once a test shows it holds a permission limit.** Until then the Helper runs Claude Code directly.

## Considered options

- **T3's or Orca's own link between computers.** Nothing to install, but each works differently, T3's sign-in ends after 30 days, and T3 needs a model to run a check.
- **A small script that an agent starts there.** Less to install, with the same problem: a model reports the result.
- **herdr only, as before.** It works, but asks people who use another app to set up herdr as well.
- **Let the other computer merge.** Two computers could then merge at once, each on checks the other hasn't seen.
