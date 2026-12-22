# Ticket files and the event log are canonical; STATE.json is a derived index

**Status:** accepted (2026-11-25)

The draft spec made `STATE.json` the canonical machine state. We instead treat each Ticket file (current state, in Matt Pocock's local-tracker format rooted at `.orchestrator/features/<slug>/issues/`) plus the append-only `events.jsonl` (history) as the only sources of truth, and have `loom` rebuild `STATE.json` and the dashboard from them; both are gitignored. This avoids storing the same fact twice, lets Matt's `to-tickets`/`wayfinder`/`implement` read and write tickets unmodified, and means a corrupted or conflicting index is fixed by regenerating it rather than by repair.

_Update (v0.9, ADR-0011): in workspace mode the Ticket files and `events.jsonl` live only in the hub's `.orchestrator/`, never in the child repos whose code they describe. They remain the only canonical state._

_Update (v0.24, ADR-0029): when a Feature closes, its Ticket files are filed into their Area's `tickets/` folder and read from there. While work runs they stay where this ADR puts them._

_Update (v0.27, ADR-0035): each repo's Ticket files and `events.jsonl` live in that repo, also under a Hub. The Hub holds its own and the paths to the others._
