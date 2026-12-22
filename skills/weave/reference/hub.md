# Working in a Hub

For a Hub whose repos each keep their own record (`loom pattern` prints `repos (each keeps its own record…)`, or `part of the Hub …` inside one). A Hub without that line is from before v0.27: its Tickets are all in the Hub, with `**Repo:**`, and it works as it always did. `loom workspace records` shows how it would move; offer that once, and run its `--apply` line only on the user's yes.

## Where work goes

- Plan and run a repo's work **in that repo's folder**: its Tickets, Weave map and settings are there, and its paths start at its own top. No `**Repo:**` field.
- The Hub's own record is for the Hub's own files.
- An Area that is only a folder uses the record of the repo it is in. loom writes `**Area:**` on its Tickets.

## Work that spans repos: a Hub task

1. In each repo, plan an ordinary Feature for that repo's part.
2. In the Hub, tie them together, with the order: `loom braid <task> --title "…" --part api=login --part web=login-form --after web=api`. One part per repo. `--check "<command>"` adds a check the Hub runs before the task can close.
3. A part that waits can't be started from the Hub or from its repo, also with `--force`, until each part before it is **merged into its repo's base branch**. Squashed and rebased merges count. If a pull request was merged on the remote, run `git fetch` in that repo. If loom still can't see a merge the user confirms, run `loom braid <task> --merged <repo>`; it covers what is integrated at that moment, so ask again after more Tickets there.
4. `loom braid <task>` shows every part, read from its repo at that moment.
5. When every part is merged, ask the user whether to close it; on a yes, `loom braid <task> --close`.

## One managing Session per repo or Area

The first Session that starts, checks or integrates work in a repo manages it. If loom says another Session manages it, stop: you can look, but not approve a plan or work there. Tell the user which one it is. Only when they say it is closed, run the `--take` line loom prints. When the first has stopped, loom hands over by itself and says so. `loom seat <AREA>` manages one Area only, and `--leave` gives a seat up.

## A public or shared repo

When `warp` prints `question: <repo>: …`, ask the user in loom's words. Run its `--records <repo>=commit` or `=private` line with their answer; never choose for them. With `private` the record stays on this computer and no tracked file names weave.

## Pause and Move

`/weave-pause` in the Hub covers every repo; in a repo, only that repo. Resuming a repo doesn't end the Hub's pause. `/weave-move` runs in the Hub and takes everything.
