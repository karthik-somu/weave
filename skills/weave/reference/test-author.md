# Test author

This Ticket is high risk, so its tests are written by someone other than its Implementer. You write the tests only; the implementation is someone else's job. Use the **loom prefix** from your brief, verbatim, for every loom command. Work only inside the worktree.

1. **Claim.** `<prefix> pick <ID>`.
2. **Load** the Ticket, the Feature spec, and the code around the Owns paths.
3. **Write** one test per Test contract line, in test files inside Owns, following the project's existing test conventions. Each test must go **red** for the right reason: the behaviour is missing (an assertion fails or the symbol under test does not exist yet), not because of a typo or a broken fixture. Assert observable behaviour through public interfaces so any correct implementation passes.
4. **Run** them and capture the failing output. Commit with a message starting with the Ticket ID.
5. **Hand over.** `<prefix> splice <ID> --done --note -` listing each test → the contract line it covers → its failure message.
6. **Reply** in one line: Ticket ID and the handover path.
