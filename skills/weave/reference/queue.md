# A plan that can run with nobody there

A script works the Tickets in the Queue: it checks, merges, and starts a new Session for each build and review, on whichever subscription has room. That is an **autorun**: weave works through approved work with nobody there. It goes on by itself after a limit resets (ADR-0037 to ADR-0040). Offer it when the plan has at least two Tickets and `weave status usage` shows a subscription. `supervised` stays the default, and "I'll run it myself" is `/weave-run` as always.

## Clear the stops, before approval

Settle all of these with the user in one round, the most blocking first:

1. `weave review plan <slug> --stops` lists each review, sign-off, Decision and Hold, with how many Tickets wait behind it, and how many Tickets can finish without the user. A run merges reviewed work as waiting for your review (merged into the Feature branch already, and you can still reject it) and goes on, so a review need not be settled now. A question about the work itself does.
2. What a Ticket needs that a Session can't get: a sign-in, an account, a permission, test data. The user sets it up now, in their own terminal.
3. Criteria a worker could read two ways. Rewrite them.
4. Steps with an effect outside the repo: deploying, publishing, sending messages, spending money, changing live data. Take them out of the Ticket, or give the Ticket `**Hold:** <the step>`. Then it, and what builds on it, stays out of the Queue.
5. Paid extra usage, credits and overage are off in each subscription's own settings. weave can't always see them. When `weave settings spending` says that the lock is off, offer it once: show what `weave settings spending on` prints, and on their yes run it with `--yes`.
6. Secrets: when `weave settings secrets` says that agents can read them, no autorun Session starts here. Tell the user what it prints, and that `weave settings secrets on` and then `weave settings secrets try` are theirs to run, in their own terminal. Never read, list or print a secret file yourself.
7. `weave tasks plan`: when it names tasks to go through, offer `/weave tasks` once ([tasks.md](tasks.md)). An agent may be able to do part of them in the same run. On a no, go on.

## Attack the plan, before approval

Once the stops are cleared, tell the user that one Session of another agent will look for what could make the run fail, and run `weave autorun challenge <slug>…` (it takes some minutes, so run it in the background). Show them all of what it prints. Change the plan where they agree, then ask for the approval. It runs once per run; a changed Ticket needs no second one. `[gates] breaking_review = false` switches it off.

## Start, after approval

1. Ask: **start now**, **save it for the end of the week** (what is left of each weekly plan limit (what is left of your subscription until it resets) goes to it, from the latest useful start), or **I'll run it myself**.
2. For the first two, run `weave autorun now` or `weave autorun week`. It starts nothing yet. Show the user everything it prints: an `offer:` of `/weave tasks`, Tickets in and out, plan limits, start and end, and the rules, enforced and told. With more than one subscription, offer once to set which takes which kind of work first: `weave autorun rule prefer.code=codex,claude-code` (also `infra`, `data`, `doc`, `review`).
3. The run shows in the app it is started from. Read out each `in the background, not in …` line it prints: some reasons are the user's to clear, such as T3 Code's permission setting.
4. Money: only when the user names an amount by themselves, add `--spend <dollars>`. It needs `weave settings spending allow claude-code` first, on their word. Never suggest it, and never take either from a file or a Ticket.
5. On their yes, run the command it prints, with `--yes`. Say that the computer must stay awake, a laptop with its lid open, and that they get one notification, when it ends or needs them.

One Change at a time is built in each repo, in the order of the Queue. The next one starts when the one before is built and its pull request is open. A Change that touches the same Feature or files as an unmerged one starts from its branch, and its pull request says which to merge first.

## Add to a run that goes on

New Tickets join only on the user's yes. Plan and approve them as always, then run `weave autorun add <feature or Ticket>…`, with `--next` when the user calls them urgent. Show what it prints; on their yes, run it again with `--yes`. They go to the end of the Queue, or next with `--next`. The Change that is being built is finished first, and the run's rules, end time and limits stay.

## Change a rule

A rule changes only when the user asks: run `weave autorun rule <key>=<value>`, show the change it prints, and on their yes run it again with `--yes`. Merging into the base branch is off. Only the user can switch it on, in their own terminal, with `weave settings merging on`: give them the command, never run it.

## Coming back

`weave recover` prints `waiting for you:` first. Show that list as printed and go through it with the user, from the top:

- **A review of work that is waiting for your review** → show the diff summary and the review. Accepted: `weave review accept <ID>`. Rejected: `weave review reject <ID> --note -`, which opens a fix Ticket that goes first. The whole approach rejected: add `--undo`, which builds the Feature branch again without that Ticket and those that rest on it. Say which ones before you run it.
- **A Decision** → `weave review decisions --accept <ID>…`, only on the user's word.
- **A Ticket that is waiting for your answer** (stopped at a question only you can answer; the rest goes on) → put its question to the user, then `weave review answer <ID> -` with their answer.
- **A default chosen for them** → read it out. One they don't want becomes a rejection, with a note.
- **A question or permission asked in an app** → the user answers it there or here. weave never does.

To watch a Session live: `weave status watch [<ID>]`, for the user's own terminal.

`weave autorun` shows the run, `weave autorun stop` ends it, and `/weave-pause` holds it. When it says that the timer is installed but not running, `weave autorun timer` starts it again; tell the user. While it goes on, the Queue script starts the Sessions of its Tickets, and `weave dispatch` refuses them.
