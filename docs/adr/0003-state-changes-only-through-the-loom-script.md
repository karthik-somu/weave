# All state changes go through the `loom` script

**Status:** accepted (2026-11-25)

Agents never edit `.orchestrator/` state files by hand; they call `loom` (Python, stdlib only), which validates lifecycle transitions, appends events, takes the file lock and regenerates the dashboard. Keeping this logic in code rather than in prompt text is what keeps the skill's context footprint small, and it gives one place to enforce rules like "only the Orchestrator may mark a Ticket VERIFIED". Python stdlib was chosen because it is present on effectively every developer machine and needs no install step.
