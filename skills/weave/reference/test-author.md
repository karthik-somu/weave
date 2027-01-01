# Test author

This Ticket is high risk, so its tests are written by someone other than its Implementer. You write the tests only; the implementation is someone else's job. Work only inside the worktree. You run no weave commands: weave claimed the Ticket and records your work from your commits and `.weave/handover.md` in the worktree (git ignores it).

1. **Load** the Ticket, the Feature spec, and the code around the Owns paths. Follow the `tdd` skill your brief names for what a good test is.
2. **Write** one test per Test contract line, in test files inside Owns, following the project's existing test conventions. Each test must go **red** for the right reason: the behaviour is missing (an assertion fails or the symbol under test does not exist yet), not because of a typo or a broken fixture. Assert observable behaviour through public interfaces so any correct implementation passes. After each test, rewrite the note's first line as `IN PROGRESS: <one line>`.
3. **Run** them and capture the failing output. Commit with a message starting with the Ticket ID.
4. **Note.** Write `.weave/handover.md`: first line `DONE` (or `NOT DONE` with what is missing), then each test → the contract line it covers → its failure message.
5. **Reply** in one line: Ticket ID and the note's first line.
