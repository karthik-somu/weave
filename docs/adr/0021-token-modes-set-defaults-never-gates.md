# A token mode sets defaults for the optional passes, never the gates

**Status:** accepted, to be built in v0.19 (decided in a grilling session on 2026-12-18). Details are in `docs/proposals/token-modes-and-welcome.md`.

weave keeps token use low by default. `/unravel` starts at `glance`, which is free. The cited-links pass, the Terraform/Helm/Kubernetes pass, Proofs and formal verification are each offered with an estimate, and run only after a yes. Some people would rather spend tokens for more detail and not answer the same offer on every objective. Today they have to find and set each feature's key separately.

**So a repo has one token mode, `low` or `high`, chosen once on its first run. The mode sets the defaults of the optional passes. The gates are the same in both modes.**

- **Asked once.** On a repo's first run, `loom warp` asks "low (default), or high to spend more tokens for more detail?" and writes `token_mode = "low"` or `"high"` at the top of `config.toml`, beside `autonomy` (named on 2026-12-19: the name says what the choice costs, and the question and every line that shows the mode say what high buys). `loom warp --token-mode high` (or editing the line) changes it later.
- **Repos that already use weave** get `low` on their next `/weave` without being asked. loom prints one line: "Token mode: low. `loom warp --token-mode high` spends more tokens for more detail."
- **Workspace mode.** A hub's mode covers its child repos (ADR-0011). Child repos aren't asked.
- **Low** is exactly today's behaviour.
- **High** changes these defaults:

| | Low (today) | High |
|---|---|---|
| Weave map detail (`[map] detail`, decided 2026-12-19) | `standard` | `full` (no limit, 2–3× the mapping tokens) |
| `/unravel` with no level | `glance` (free) | `guide` |
| Cited-links pass while mapping | offered with an estimate | runs, with the estimate shown |
| Terraform/Helm/Kubernetes pass | offered | runs when the objective is about where things run |
| Proofs at planning | offered with costs | proposed on every Size M Ticket; you can still drop them |
| Screenshots per computer-use Ticket (ADR-0023) | 3 | 10 |
| `unravel.confirm_above` | as set | 5× as set |

- **Estimates and limits stay.** In high mode a pass that runs without a yes still prints what it costs. Anything above `confirm_above`, such as `/unravel all detail`, still asks first.
- **Gates never change:** the independent Reviewer on another Harness, the can-fail check, Test authors for high-risk Tickets (ADR-0009), Claims, rework limits and `bind`.
- **Per-feature keys win.** Every row of the table has its own key in `config.toml`. A key the user sets by hand wins over the mode, in both directions. The existing switches keep working: `[lenses] cited_links`, `[lenses] deployment`, `[proof] enabled` and `[proof] formal`.
- **Shown.** The planning summary from `/weave` and the dashboard header say "Token mode: low" or "high".

This meets `DESIGN.md`'s off-switch rule: `low` is the previous behaviour, and every default high mode changes can be set back by hand.

## Considered options

- **No mode, only per-feature keys.** This is what we have now. It is flexible, but a newcomer has to read the whole config reference to get "more detail".
- **A mode that also relaxes gates** (for example, no Reviewer in low mode). A cheap mode that lets broken work through costs more later than the tokens it saves. Gates are about correctness, not detail.
- **High mode with no cost limit.** One `/unravel all detail` on a large repo can cost a lot. Raising the limit keeps the convenience and still catches the expensive case.
- **`detail` as high mode's `/unravel` default.** `detail` on `all` is the most expensive thing `/unravel` does. `guide` gives most of the value, and `detail` is one word away.
- **Asking existing repos too.** They already chose today's behaviour by using it. One printed line tells them about the switch without stopping them.
