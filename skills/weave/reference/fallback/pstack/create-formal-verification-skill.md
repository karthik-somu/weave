# Formal verification (fallback)

Check a design exhaustively with a model checker, for behaviour that tests sample but can't cover: concurrency, retries, state machines and parsers.

1. Name the property in one sentence: something that must never happen (safety) or must eventually happen (liveness).
2. Write the smallest model of the design that can break it: its states, the actions that change them, and what runs at the same time. Leave out everything else.
3. State the property in the model's language. Check the model with a tool that is installed (TLA+ with `tlc` or `apalache-mc`, or the checker the repo already uses). If none is installed, say so and stop; don't hand-wave a proof.
4. Make the model fail first: break the design on purpose and confirm the checker finds a counterexample. A check that can't fail proves nothing.
5. Keep the model and the exact check command beside the tests, inside Owns. Report the command, the result, the bounds checked (how many processes, how deep), and what the model leaves out.
