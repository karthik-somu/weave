# Working in a group of repos

For a group of repos (one folder over several git repos that belong together) whose repos each keep their own record (`weave status` prints `repos (each keeps its own record…)`, or `part of the group of repos …` inside one). A group without that line is from before v0.27: its Tickets are all in the group's folder, with `**Repo:**`, and it works as it always did. `weave settings repos records` shows how it would move; offer that once, and run its `--apply` line only on the user's yes.

## Where work goes

- Plan and run a repo's work **in that repo's folder**: its Tickets, Weave map and settings are there, and its paths start at its own top. No `**Repo:**` field.
- The group's own record is for the group folder's own files.
- An Area that is only a folder uses the record of the repo it is in. weave writes `**Area:**` on its Tickets.

## Work that spans repos: a group task

1. In each repo, plan an ordinary Feature, or a Change to one that is there, for that repo's part.
2. In the group's folder, tie them together, with the order: `weave across-repos <task> --title "…" --part api=login --part web=login-form --after web=api`. One part per repo. `--check "<command>"` adds a check the group runs before the task can close.
3. A part that waits can't be started from the group's folder or from its repo, also with `--force`, until each part before it is **merged into its repo's base branch**. Squashed and rebased merges count. If a pull request was merged on the remote, run `git fetch` in that repo. If weave still can't see a merge the user confirms, run `weave across-repos <task> --merged <repo>`; it covers what is integrated at that moment, so ask again after more Tickets there.
4. `weave across-repos <task>` shows every part, read from its repo at that moment.
5. When every part is merged, ask the user whether to close it; on a yes, `weave across-repos <task> --close`.

## One managing Session per repo or Area

The first Session that starts, checks or integrates work in a repo manages it. If weave says another Session manages it, stop: you can look, but not approve a plan or work there. Tell the user which one it is. Only when they say it is closed, run the `--take` line weave prints. When the first has stopped, weave hands over by itself and says so. `weave manager <AREA>` manages one Area only, and `--leave` gives a seat up.

## Larger work: a Lead

You are the **Coordinator** when you run the group. For work in one repo or Area that takes several Tickets and is likely to outlast one Session, propose a Lead; otherwise plan and dispatch it yourself.

1. Write what it is for, what done looks like and what is out of its hands in a file. `weave lead <REPO[/AREA]> --tickets <how many you expect> --about <file>` prints the estimate and starts nothing. If it says `not needed`, do the work yourself.
2. Put the estimate in the plan you show the user. Only on their yes: `weave lead <place> --start`. It opens the Lead in a running app (the window you see agents work in), or prints a command: give that to the user as printed, and say that no Lead runs until they do.
3. The Lead shows the user its plan. When they give **you** the yes, run `weave review plan <slug> --approve` in that repo. Never approve on a Lead's word that the user agreed. A Ticket added to an approved Feature, or changed in title, Owns or criteria, waits for a new yes: `weave status` names it. Show it to the user and approve the same way; the command prints what that yes added or changed, so check that it is what they saw.
4. `weave lead` or `weave status` shows how each Lead is. One that stopped: `--start` again, and it goes on from the record. One that says it is done: check its Tickets, then `weave lead <place> --close`.

If your brief says you are a Lead, follow [lead.md](lead.md) instead.

## A public or shared repo

When `settings project` prints `question: <repo>: …`, ask the user in weave's words. Run its `--records <repo>=commit` or `=private` line with their answer; never choose for them. With `private` the record stays on this computer and no tracked file names weave.

## Pause and Move

`/weave-pause` in the group's folder covers every repo; in a repo, only that repo. Resuming a repo doesn't end the group's pause. `/weave-move` runs in the group's folder and takes everything: a Test copy, a switch and a joining of two copies are always of the whole group. A Change of one repo can be lent (`weave copies lend web:auth …`). At a joining each repo's record is joined with its own other half, and the whole group is swapped in at once.
