# Work goes to the Allowance most likely to lapse, and never beyond a subscription

**Status:** accepted (decided in a grilling session on 2026-12-26), built in v0.29. Details are in `docs/proposals/unattended-runs.md`. This extends ADR-0018. ADR-0044 amends it for v0.32: staying within the subscription is the default, and the user can allow paid use.

ADR-0018 picks a Harness by what it can do, then by a fixed order of preference. It doesn't know that one subscription is used up while another is about to reset with most of its week unused.

**So among the Harnesses that can do a Ticket, loom picks by the Ticket's pin, then the user's list for that kind of work, then the Allowance with the most usage likely to lapse at its reset.**

## Decisions

- **Which Harnesses can do it is decided as before:** Tier, context window and role. A Reviewer still runs on another Harness where one can take it.
- **The user can rank their subscriptions for each kind of work.** `/weave` offers it once when there is more than one. When the first is out, the next takes the work.
- **Judgements move too.** When the user's usual Harness is out, the Queue script (ADR-0038) asks another subscribed one.
- **Never beyond the subscription:** no paid credits, overage or API keys. loom waits for the reset instead. A Harness that might charge isn't used unattended.
- **An Allowance that can't be read** is used until the Harness refuses. Providers that haven't been tried on a real subscription are marked untested.
- **Using it all is not a goal in itself.** loom never invents work, and never picks a larger model to use usage up.

## Considered options

- **Equal shares.** Allowances differ in size and reset at different times.
- **Use up one, then the next.** The second may reset unused in the meantime.
- **Fall back to paid usage.** A run with nobody watching could spend without a limit.
