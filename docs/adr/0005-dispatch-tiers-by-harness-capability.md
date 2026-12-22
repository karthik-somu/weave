# Dispatch adapts to Harness capability in three tiers

**Status:** accepted (2026-11-25)

Rather than per-provider adapters, `loom` holds a Harness profile (parallel sub-agents? worktrees? model choice?) and picks a dispatch tier: native parallel sub-agents in worktrees, sequential in the Orchestrator's own Session, or manual — printing a self-contained bootstrap prompt to paste into a new Session in any Harness. The manual tier is what makes every Harness usable from day one: a Session that can run a shell command and read Markdown can work a Ticket.
