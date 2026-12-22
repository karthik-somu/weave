# Proofs are opt-in per Ticket, chosen during planning with a cost shown up front

**Status:** accepted (2026-12-10)

A Ticket's own tests show that its code does what its Test contract says, at the Seams agreed in advance. They don't show that the behaviour reaches the user through the app's real surface, and the Implementer wrote them. A **Proof** closes that gap: a separate Prover writes tests that drive the real surface, and loom re-runs them. But a Prover is a whole extra Session, about 40–80k tokens per Ticket, and many Tickets have no behaviour a command can decide (a refactor, a doc change, styling). So a Proof is never automatic. While planning, `loom thread <slug> --proofs` lists each Ticket with an estimate, the user says yes or no to each, and a yes is written into the Ticket as a `**Proof:**` list of commands. A Ticket without that field verifies exactly as before.

Once written, a Proof costs nothing to keep. loom re-runs it after rework and on the whole Feature branch before offering a PR, and its tests join the suite at integration. The token cost is paid once, by the Tickets the user chose, and the check keeps running for free.

Considered options:
- **A Proof on every Ticket.** It's the most thorough, but it roughly doubles the token cost of every Feature, including Tickets where there's nothing outside-in to prove. Users would switch it off, and lose it where it matters.
- **The Orchestrator decides which Tickets get one.** It's cheaper than proving everything, but the cost is then a surprise, and it contradicts weave's rule that spending beyond the plan is the user's call.
- **One Feature-level end-to-end pass only.** It's cheap, but a failure can't be traced to a Ticket and arrives after everything is merged. weave keeps it as the optional **Journey**, on top of per-Ticket Proofs, not instead of them.

`[proof] enabled = false` ignores every Proof field, so a repo can switch the feature off without editing its Tickets.
