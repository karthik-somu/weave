# A Feature lasts, and each round of work on it is a Change

**Status:** accepted, built in v0.32 (decided in a grilling session on 2026-12-31). Details are in `docs/proposals/v0-32.md`. This amends ADR-0015, which called Features temporary, and ADR-0038, which let a second build start in a repo when its files don't overlap. ADR-0047 adds an exception for v0.33: a Change can be lent to a Test copy and built there meanwhile, when the two share no file.

Until now a Feature was one round of planned work. Adding to something already built made a new Feature that had nothing to do with the first, so nothing said what the product does now or how it came to be.

**So a Feature is something the product does, for as long as it does it. Each addition or edit is a Change, with its own Tickets, branch and pull request.**

## Decisions

- **Tickets track work, Features track the product.** Each Feature has one page: what it does now, its past Changes, ideas for later, its Components.
- **New work finds its Feature through the Weave map,** by the Components it touches, and weave asks. Work that fits none goes to the standing Feature Upkeep.
- **One Change at a time in a repo.** Its Tickets may still run side by side when their files don't overlap.
- **An unmerged Change doesn't stop the next one.** When they share files or a Feature, the next starts from the earlier one's branch, and the pull requests are merged in order.
- **A Change is named by its Feature and number.** `auth` is the first, `auth.2` the second. A Ticket without a `**Change:**` line is in the first, so older projects need no migration.
- **A yes is for one Change,** not for the Feature's later ones.
- **Joining moves nothing.** The Feature's page lists what was joined to it; Tickets and branches keep their names.
- **Existing Features stay,** each as a Feature with one Change. weave joins related ones only on a yes.

## Considered options

- **Keep one Feature for each round of work, with links between them.** The links would have to be followed to learn what the product does now.
- **Use Components as the features.** Components are parts of the code. One Feature often uses several, and one Component serves several.
- **Changes side by side when their files don't overlap.** Faster, but work can conflict without sharing a file. The user preferred no conflicts.
- **Wait for the user's merge before the next Change.** Never a conflict, but a run overnight would stop after its first pull request.
