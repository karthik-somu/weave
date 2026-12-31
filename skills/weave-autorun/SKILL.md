---
name: weave-autorun
description: An autorun works through approved work with nobody there. /weave-autorun shows it or offers to start one; now, week, add, stop.
argument-hint: "[now | week | add | stop]"
disable-model-invocation: true
---

# Weave: autorun

In an **autorun**, weave works through approved work with nobody there. `weave` below means `python3 "<this skill's base directory>/scripts/loom.py"` (`python` where there is no `python3`).

The rules are in [queue.md](../weave/reference/queue.md). Read it before you do anything below except showing or stopping a run, and do what the section named here says. Where it writes `loom`, that is the same script.

- **No word** → run `weave autorun`. A run that goes on: pass on what it prints, and when the user is back from one, follow "Coming back". No run: offer to start one, now or at the end of the week, and go on only on their yes.
- **`now`** or **`week`** → "Clear the stops, before approval" for what isn't settled, then "Attack the plan, before approval", then "Start, after approval". The user has already chosen when, so don't ask that again: `weave autorun now` or `weave autorun week`. With no approved Ticket there is nothing to run: say that `/weave` plans it first.
- **`add`** → "Add to a run that goes on": `weave autorun add <feature or Ticket>`.
- **`stop`** → run `weave autorun stop` and pass on what it prints.

A word that isn't one of these: say which four there are.
