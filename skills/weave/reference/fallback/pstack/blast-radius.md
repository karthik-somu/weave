# Blast radius (fallback)

Find what this change could break outside the diff, and prove it is safe by running code, not by argument.

1. Read the diff and what now behaves differently, including what the diff doesn't spell out.
2. Find the one fact the change is safe because of (for example "this only drops entries nothing reads").
3. Look past where grep stops: the library source at its pinned version, when the code runs, wire formats, config and flags, callers a few hops away.
4. Prove that fact with a small script or test that calls the real code. Keep it in a scratch folder outside the worktree, run it, and keep the output.
5. Report what the change does; the safety fact, marked proven (with the output) or unproven; each real risk with `file:line`, likelihood and cost; what you checked and cleared; and the cheapest test that would catch a real break.
