# Weave only displays plans it didn't create

**Status:** accepted (2026-11-27)

Many repos are already planned before weave arrives. Some use Matt Pocock's local tracker (`.scratch/<effort>/map.md` and `issues/`); others keep their own progress docs, such as handovers, session tables and roadmaps. Weave reads these as External plans and shows them on the dashboard. It never edits them, and `loom warp` leaves an existing tracker where it is.

Taking over is a one-way link. When `/weave` takes over External Tickets, it creates weave Tickets that carry a `**Source:**` line pointing at the original. The original file is left untouched, and the human closes it with the tool that owns it.

Options considered:
- **Import into `.orchestrator/`.** One place for everything, but the grill and wayfinder sessions that keep editing the originals would diverge from the copies at once.
- **Two-way sync.** Weave would have to understand and write every format it reads, and a sync bug would damage someone else's records.

Keeping plans read-only means a repo still works with Matt's skills alone after weave is removed. The cost is that the dashboard shows two kinds of Ticket: weave's own, with its 10 states, and External Tickets, with their source's status.

_Extended by ADR-0027 and ADR-0028 (2026-12-21): `loom pattern` flags drift in External plans (ticket numbers used twice, map gaps, stale tags) and still never edits them._
