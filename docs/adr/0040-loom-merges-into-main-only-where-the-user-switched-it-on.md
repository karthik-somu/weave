# loom merges into the base branch only where the user switched it on

**Status:** accepted (decided in a grilling session on 2026-12-27), built in v0.29. Tried once on the real GitHub. Details are in `docs/proposals/unattended-runs.md`.

Merging into the base branch has always been the user's. In a trial weekend, finished and reviewed pull requests waited up to about 20 hours for that, and later work piled up on top of them. Review Sessions couldn't merge either: the permission had reached them through another Session, and the Harness's safety check rightly refused it.

**So the user can switch merging on for a repo, themselves. Then the Reviewer approves and loom merges. It is off by default.**

## Decisions

- **Only the user can switch it on,** per repo, in their own terminal. A Session can't, and a yes passed on by a Session doesn't count.
- **loom merges, never a Session,** and only when all of these hold:
  - every check and suite passes with the latest base branch merged in
  - an independent Reviewer passed it, on another Harness or model where one can take it
  - there is no conflict
  - no high-risk review, sign-off or Decision in it is waiting for the user
- **It uses the user's own GitHub rights and the repo's rules.** A protected branch that wants a person's approval still gets one.
- **It covers the base branch only.** Each Ticket has its own pull request into its Feature branch, which loom merges once its review passes, as `bind` does today. The last one, from the Feature branch into the base branch, is the one this switch is about.
- **It never deploys.**

## Considered options

- **Each Ticket's pull request straight into the base branch.** One that waits for the user would hold up every Ticket behind it, as in the trial.
- **Always the user.** Safest, and still the default. It holds up a run that has nobody there.
- **The review Session merges.** It needs a standing permission in every Session, and depends on a model checking the conditions.
