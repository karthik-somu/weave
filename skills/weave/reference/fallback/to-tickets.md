# To tickets (fallback)

1. Cut the spec into thin end-to-end slices, each demonstrable on its own and small enough for one Session.
2. Put any refactoring that makes a slice easier before that slice.
3. For each Ticket write `# NN: Title`, `**What to build:**`, `**Blocked by:**`, `**Status:** ready-for-agent` and `- [ ]` acceptance criteria, one file per Ticket named `NN-slug.md`.
4. Show the user the list and the blocking order, and adjust until they approve.

Done when every user story in the spec belongs to a Ticket.
