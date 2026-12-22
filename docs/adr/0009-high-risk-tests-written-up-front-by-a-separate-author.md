# High-risk Tickets have their tests written up front by a separate author

**Status:** accepted (2026-11-30)

Matt Pocock's `tdd`, which weave follows for writing tests, treats writing all tests before any code ("horizontal slicing") as an anti-pattern and asks for one test, then one implementation, in vertical slices. For `Risk: high` Tickets weave deliberately breaks that rule: a Test author who is not the Implementer writes every Test contract test first, and the Implementer then makes them pass. Separating the author is the protection that matters on high-risk work, because it stops an Implementer from marking its own homework. The usual cost of bulk tests, which is testing imagined behaviour at guessed seams, is limited because the Test contract fixes the seams at planning and the user confirms them when approving the plan.

Considered options:
- **No separate author, relying on review.** Cheaper, and it keeps vertical slices, but the only independent eyes on the tests would arrive after the code that they are meant to constrain.
- **A separate author writing in vertical slices alongside the Implementer.** It keeps both benefits, but it needs two agents to hand over after every cycle, which weave's Session model can't do cheaply.

Low and medium Tickets follow `tdd` as written.
