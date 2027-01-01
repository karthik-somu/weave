# Features that last, and their Changes

- **Feature**: something the product does, for as long as it does it. It has a page, `.orchestrator/features/<slug>/feature.md`.
- **Change**: one addition or edit to a Feature, with one branch and one pull request. `auth` is the first one, on `weave/auth`; `auth.2` the second, on `weave/auth.2`.
- **Ticket**: one piece of a Change. Numbers go on within the Feature, so `auth/07` is only ever one Ticket.

`weave status features` lists the Features, and `weave status features <slug>` shows a page with the next Ticket number, the Change it goes in and the name of its spec.

## Plan a Change

1. Start from the page: what the Feature does now, not its first spec.
2. **Small** (one Ticket, nothing to settle): no spec. **Larger**: a spec at `.orchestrator/features/<slug>/change-<N>.md`.
3. Write a section `## What it does now` in that spec, or in the Ticket when there is no spec: what the whole Feature does once this is merged, in a few plain sentences or bullets. weave puts it on the page after the merge. Without it, the page gets the acceptance criteria.
4. Leave `**Change:**` out. weave puts new Tickets in the Change that is still open, or else in the next one. To plan two Changes at once, write the number yourself.
5. `weave review plan <slug>`, then the user's yes. A yes to one Change is no yes to the next.

Something the user wants later, not now → `weave status features <slug> --idea "<text>"`.

## What only the user decides

Ask, and run the command on their yes:

- **The Components a Feature uses.** weave suggests them from the Tickets: `weave status features <slug> --components "A, B"`.
- **Features that belong together**, from before v0.32. `weave status features` prints `ask: do … belong together?`. Yes: `--join`. No: `--apart`, and it isn't asked again. Tickets and branches keep their names. Never join on your own.
- **A rejected Change**: `weave status features <change> --reject "<why>"`. Closing its pull request without merging counts as the same. What rests on it stops, and `weave status` asks what to do.

## Unmerged Changes

One Change at a time is built in a repo. One that touches the same Feature or files as an unmerged Change starts from that one's branch. Merge them in order: `weave status features <slug>` lists them, and the pull request says which comes first. After each merge, `weave recover` brings the later one up to date and prints the push it needs. weave sees a merge in git or on GitHub; for one it can't see, run `weave status features <change> --merged` on the user's word.
