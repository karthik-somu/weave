# Turning tasks into Tickets: `/weave tasks`

The Task list (`weave tasks`) holds everything still to do, each with an owner: the user, an agent, or both. This goes once through the user's and the shared tasks, to find what an agent could do. A task ends as Tickets, or stays as it was with the reason. Nothing else.

1. **List.** `weave tasks plan` (the Task list's `--plan`). In a group of repos, run it in the group's folder and in each repo that `weave tasks` shows tasks for. Nothing to go through → say so and stop. A task it lists as left before comes up again only if the user asks.
2. **Ground.** Step 1 of `../SKILL.md`, for the Components these tasks touch.
3. **Grill once, over all of them.** Fibre `grilling`. For each task, find out: what done means, which part an agent could do, which part only the user can (a sign-in, a payment, an account, a call, a judgement), and what waits for that part. Look up what the repo can answer, and ask only what it can't. Suggest your own answer with each question.
4. **Settle each task**, one of two ways: `--tickets` links it, `--keep` leaves it.
   - **An agent can do all or part of it** → plan that part as Tickets, by steps 4 to 6 of `../SKILL.md`. Tasks that belong together may share a Feature. Then link them, before the approval:
     - all of it: `weave tasks T1 --tickets pay/01 pay/02`
     - part of it: `weave tasks T1 --tickets pay/01 pay/02 --yours "Open the account with the payment service" --behind pay/02`. `--yours` is the user's part, as small as it can be. `--behind` names only the Tickets that can't start without it; the others go ahead. Leave `--behind` out and all of them wait; give it no Ticket and none does.
   - **It stays as it is** (nothing for an agent, not clear yet, or the user wants it so) → `weave tasks keep T2 "<the reason, in the user's words>"`.
5. **Check.** `weave tasks plan` names no task to go through any more. A task without an outcome is not done.
6. **Approve and close.** Steps 7 and 8 of `../SKILL.md`. In the approval table, say which task each Ticket is for, and list what stays with the user. Their yes also hands these tasks over; without it, the tasks stay theirs and the Tickets don't start.

In a group of repos, a task on the group's list names a repo's Ticket as `infra:pay/01`. A repo's own list names only its own.

**What you never do:** close or drop a task (`weave tasks done`, `weave tasks drop`), change whether git has the list (`weave tasks in-git`), or say that a Feature is merged (`weave tasks merged`). weave takes these only from the user, in a terminal of their own: give them the command it prints. When the user asks you to note something for later, `weave tasks add "<text>" --asked`; for an idea of your own, leave `--asked` out, and the list shows that an agent added it.
