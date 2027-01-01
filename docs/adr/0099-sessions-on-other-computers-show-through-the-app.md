# Sessions on other computers show through the app's own remote feature, while weave keeps the checks and merging

**Status:** proposed

**Date:** 2027-01-02

**Decided in:** Ticket v0-34/29, and the user on 2027-01-01

This amends ADR-0043, which didn't use an app's own link between computers, and ADR-0044, which left it open how a run on another computer reaches the user's app. Built in v0.34 (`docs/proposals/v0-34.md`).

**T3 Code, Orca and herdr can each show the Sessions on the user's other computers from the main one, so weave uses that and builds no view of its own. Running the tests, checking the results and merging stay with weave's script on each computer.**

## What was chosen

- The app can be named: `weave autorun now --in t3|orca|herdr`. `weave autorun now --copy COPY` starts a run on a Test copy from the Live copy, over the connection that copies use (ADR-0091).
- Signing in, connecting the computers and the app's settings are the user's. weave says what is missing and never claims a connection it can't see (ADR-0093).
- weave keeps no copy or list of what those Sessions say.

## Why

The user watches work in the app they already use, and that app already reaches their other computers. A second view would have to be built and kept up to date for each app. ADR-0043's objection was that T3 needs a model to run a check; that still holds, and so only the showing goes through the app.

## What else was considered

- **A view of weave's own** of the Sessions on other computers. More to build, and one more place to look.
- **The app's link for the checks too.** The result would pass through a model.
- **The background only,** as a run started over ssh did before. Nobody sees the work.
