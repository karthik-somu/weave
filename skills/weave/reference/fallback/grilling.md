# Grilling (fallback)

1. Map the plan as a tree of decisions. The frontier is every decision whose prerequisites are already settled.
2. Ask the whole frontier in one round. Number the questions, give your recommended answer for each, and word them so "yes" accepts it.
3. Find facts yourself (code, docs, tools); put only decisions to the user.
4. Wait for answers, recompute the frontier, and ask the next round.

Done when the frontier is empty and the user confirms shared understanding. Build nothing before that.
