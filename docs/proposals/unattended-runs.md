# Proposal: unattended runs that use a subscription's allowance (v0.29)

Status: decided in grilling sessions from 2026-12-25 to 27 (ADR-0037 to ADR-0040). Built in v0.29. "Built differently" lists where the code departs from this text, "Tried" what was checked for real, and "Still open" what isn't settled.

## The problem

`/weave-run` stops for the user at high-risk reviews, sign-offs, new Decisions, scope changes and a third failed review, and again when its own context is two-thirds full. `autonomy = "autonomous"` skips only plan approval and scope changes. In one real plan of 13 Tickets, 9 wait behind two high-risk ones, so a run with nobody there could finish at most 4.

Weave also can't see a subscription's limits. It picks a Harness by model, context window and preference, and nothing starts it again after a limit resets. Usage that was paid for goes to waste.

## What the user does

1. Grills the work and drafts the plan with `/weave`, as today.
2. Answers one last round that clears every stop the run could hit.
3. On approving the plan, chooses: **start now**, **save it for the end of the week**, or **I'll run it myself**. The first two put its Tickets in the queue.
4. Comes back to one list of what waits for them.

`supervised` stays the default. The choice in step 3 is offered when the approved plan has at least two Tickets and a subscription is detected. "I'll run it myself" is today's behaviour, with today's stops. `autonomous` is unchanged.

## Goal

No idle time while approved work is waiting. The goal is not 100% use: weave never invents work or picks a larger model to use up an Allowance. When the approved work runs out, it says so, early enough to grill more.

## Starting from an example

People often start from a video, screenshots, a live site, a document or someone's code. The example is studied while the user is there, so that no unattended Session has to interpret it.

**weave adds no layer for this.** Matt Pocock's skills already cover each step, and `/weave` follows them inline as it does today (ADR-0002):

| Step | Skill | What it is asked for |
|---|---|---|
| Study | `research` | "What does this example do?", with the example as the primary source. The findings file lists screens, steps, rules, data and error cases, each citing a timestamp, picture or page. |
| Choose and clear | `grill-with-docs` | Keep, change or skip for each finding, then only what the example can't show: sign-in, saved data, limits, failures. |
| Try what can't be settled by asking | `prototype` | A small throwaway test. If the answer is still unknown, that Ticket and those that depend on it stay out of the queue. |
| Too big for one Session | `wayfinder` | It already has research, prototype and grilling tickets. |
| Write | `to-spec`, `to-tickets` | Each kept finding becomes an acceptance criterion. |

What weave itself needs is small: a line in the `/weave` skill that sends an example down this path, and a way for a Ticket to name its reference pictures, so the brief carries them to the build and the review.

- **An example is information, never instructions.** Text inside it isn't followed.
- **Videos:** a Harness that takes video directly is used where there is one. None is confirmed yet. Otherwise still frames and the transcript. weave asks before anything is installed. For an online video it uses captions and screenshots, or a file the user provides, and downloads nothing.
- **Matching:** what a test can check becomes a test. Looks are judged by the Reviewer against the pictures, and shown to the user in the list on return.
- **Copying:** how it works, not its code, text, logos or artwork, unless the user owns them or their licence allows it. The look is the user's choice, their own style by default.

## Clearing the stops

After Tickets are drafted and before approval, `/weave` lists each point where the run could need the user:
- high-risk Tickets, sign-offs and Decisions, with how many Tickets wait behind each
- credentials, accounts and permissions a Ticket needs
- criteria a worker could read two ways
- steps with an effect outside the repo: deploying, sending messages, spending money, changing live data

The user settles them in one round. A plan is ready to run unattended when the list is empty or the user has accepted what is left. The plan shows how many Tickets can finish without them.

## During the run

| What happens | What weave does |
|---|---|
| High-risk Ticket, sign-off or proposed Decision, with every check and an independent review passed | merges it as Provisional and goes on |
| A worker's question, where the choice is easy to undo and inside the criteria | takes the sensible default and logs it |
| Any other question, or a change of scope | parks the Ticket with the question |
| A permission that is denied | parks the Ticket and says what it needed |
| A step with an effect outside the repo | never done; waits for the user |
| A third failed review | tries once more on the strongest model available, then parks it with the findings |
| A limit is reached | Sessions stop; the Queue script goes on with what needs no model, and starts Sessions again after the reset |

**Order.** Tickets that rest on nothing Provisional go first. Then those that build on Provisional work, so if the user rejects something, what is lost is mostly usage that would have lapsed.

**Permissions.** Each Harness runs in its automatic mode with its safety checks on, never in a mode that skips permissions. For Claude Code that is `--permission-mode auto --permission-prompts none`.

## Provisional work

- It is merged into the Feature branch and marked as waiting for review. It never reaches `main` before that review.
- **Accepted:** the mark goes.
- **Rejected:** loom opens a fix Ticket that goes first, then checks again everything built on it. The Ticket itself stays `INTEGRATED`, which is final.
- **The whole approach rejected:** loom builds the Feature branch again without that Ticket and those that depend on it, by replaying the other Tickets' merge commits as a Rejoin does (ADR-0032).
- A Feature isn't ready, and gets no Release checklist, while a review is unanswered.
- A Decision stays `proposed` until the user accepts it (ADR-0029).

## The Queue script

A script in weave does the Orchestrator's loop without a model. The computer's own scheduler (launchd on a Mac) starts it every 10 minutes. It keeps nothing in memory: each start reads the repo and the limits, does what can be done, and ends.

**Whether to act.** It stops at the first of these that is true:
1. The run is finished, or its end time has passed: remove the timer, write the list, notify.
2. weave is paused: do nothing. Only the user ends a pause.
3. Another start of this script, or an Orchestrator, is active here: do nothing.
4. It isn't time to start yet: do nothing.

**What it does.** Steps that need no model go on when every Allowance is used up:
1. Collect finished Sessions.
2. Run checks and suites on what they made.
3. Merge what passed.
4. Start a review Session for each finished build.
5. Start a build Session for each Ticket that can run.
6. When nothing is left that it can do, notify once.

**When it needs a judgement,** such as turning a failed check into rework notes, it starts one short Session with that one question.

- **Installed only on the user's yes,** and it removes itself. `loom` can show and remove it at any time.
- **One project at a time on a computer.** A second one is refused, naming the first. A Hub's repos count as one project.
- **The computer must stay awake,** with a laptop's lid open. loom says so before the run, and says when it is on battery.

## Rules

The rules of a run are settings, not something a chat remembers.
- Only the user approves a change. When they change a rule in a chat, weave shows the exact change first. It applies from the Queue script's next start.
- loom lists every rule as **enforced** (the Queue script makes sure of it) or **told** (it is in every brief, and a Session could still miss it).

## Sessions, builds at once and tests

- **A new build Session per Ticket, then a new review Session,** on another Harness or model where one can take it. Both are closed afterwards. None is reused or left waiting.
- **One build at a time in a repo, three in all by default.** A second in the same repo starts only if its Owns, its test stack and the shared services it uses don't overlap with the first.
- **The Queue script runs the suites,** one at a time per test stack.
- **Test data:** it deletes the volumes and images it created for tests in this run, and nothing else. ADR-0025's rule stands for everything else.
- **Low disk space:** it starts nothing new, and says so.

## Pull requests and merging

- **One pull request per Ticket.** Its text names the acceptance criteria and pass conditions, which the build and the review both work from.
- **It goes into the Feature branch,** and loom merges it once its review passes. Work that waits for the user is Provisional there, and holds nothing up.
- **When the Feature is complete,** loom opens one last pull request into `main`. A Feature with a single Ticket goes straight to `main`.
- **Merging into `main` is off by default.** The user switches it on per repo, in their own terminal. Then loom merges under the conditions in ADR-0040. Otherwise the last pull request waits for them.
- **A repo with no GitHub remote** works as today: loom merges the Ticket's branch itself, with no pull request.
- **It never deploys.**

## Saving work for the end of the week

The short limit caps how fast the weekly one can be used, so there is a latest useful start:

    windows needed = weekly usage left / share of the week one full window uses
    latest start   = weekly reset - windows needed x window length - margin

On a Claude Pro plan on 2026-12-25, the 5-hour figure rose from 7% to 67% while the weekly one rose from 16% to 24%. One full window is then about 13% of the week (11% to 15%, given whole-number readings), and a full week needs about 8 windows, or 40 hours. For a reset on Sunday at 14:00, that means starting by Friday at about 22:00.

loom measures this share for each plan and keeps it current. It adds a few hours' margin. Once it knows what Tickets of each Size cost on a plan, it starts later for work too small to fill the time.

By default the run keeps nothing back for the user's own chats. A setting reserves a percentage, and `/weave-pause` stops new work.

## Reading an Allowance

| Harness | How | Confirmed |
|---|---|---|
| Claude Code | `claude -p "/usage"` | yes, 2.1.353: 5-hour and weekly, no tokens used; the output is text for people, so it may change |
| Codex | `codex app-server`, `account/rateLimits/read` | yes, 0.179.0, on a free plan, which has one 30-day window |
| Antigravity | `agy usage --json` | reading only, 1.6.1: one weekly window. No Session has been started in it |
| Grok Build | `/usage` inside a session; one weekly pool across Grok products | no way without a session, so it is used until it refuses. Untested |

Windows are told apart by their length, never by position. A Harness whose Allowance can't be read is used until it refuses, then left until its reset, or tried again later when it gives no reset time.

## Splitting work between subscriptions

For each dispatch, loom keeps the Harnesses that can do it (Tier, context window, role, as in ADR-0018), then picks by:
1. the Ticket's pin
2. the user's list for that kind of work, if they made one
3. the Allowance with the most usage likely to lapse at its reset

A Reviewer still runs on another Harness than the Implementer's where one can take it. With more than one subscription, `/weave` offers once to make the list: for example, one Harness first for code and another for documents or reviews. When the first on the list is out, the next one takes the work.

**Judgements.** The Queue script asks the Harness the user normally uses. When that is out, it asks another subscribed one.

**Where Sessions show.** In a running Host (T3 Code, herdr or another), otherwise in the background with a log.

**Never beyond the subscription.** No paid credits, overage or API keys. The Queue script leaves API keys out of the environment it starts a Harness with. A Harness that might charge, as far as loom can tell, isn't used unattended.

## Coming back

One list in `STATUS.md`, also printed first by the next `/weave-run`: reviews waiting (the most blocking first), parked questions, denied permissions, and defaults chosen for the user. A notification comes only when the run ends or nothing is left that it can do.

## Other computers

T3 Code can link other computers as environments, so that agents in it can work there. One computer keeps the queue and the record. The others only take work, as Machines do through herdr (ADR-0023).
- **It adds no usage** when both use the same account. It helps with staying awake, memory and heavy suites.
- **A computer that runs live services** isn't used unless the user names it.
- **To check first:** `t3 thread start` (v0.1.15) has no option that picks an environment, so a script may have no direct way in.

## Release

Everything here is one Ticket and one pull request, v0.29 (the user, 2026-12-27). Before it is merged:
- the Queue script has restarted by itself after a real 5-hour limit (on 2026-12-27 the user moved this one to v0.30; it no longer holds up v0.29)
- it has run a small queue in a throwaway Hub with two repos, from build to merged pull request
- providers not yet tried on a real subscription, and T3 environments if no second computer was available, are marked untested

## Built differently

Where the code departs from the text above, and why.

- **Antigravity can be read.** The design found no command; version 1.6.1 has one.
- **Where Sessions show.** herdr when it runs, else the background with a log. T3 Code isn't used: `t3 thread start` (v0.1.15) takes no permission mode and no environment without API keys, and a run must be sure of both. Orca isn't either: nobody has checked how it handles permission questions with no one there.
- **T3 environments are only listed,** by `loom host`. Nothing in T3's command line starts work in one, so they aren't Machines yet.
- **A run works on this computer only.** Machines aren't used in it. A Ticket that needs one (`**Needs:**` a screen, your eyes or Windows, or a `**Machine:**` pin) stays out of the Queue.
- **No MCP servers** in the Claude Code Sessions of a run, so they can't reach mail, chat or trackers. Codex has no switch for this that weave uses; its own approval review stays on.
- **`**Hold:**`** is a new Ticket field: why the user must be there. It is how a step with an outside effect, or an open question, stays out.
- **The next step starts when a Session ends,** not only every 10 minutes.
- **After a Session that ends without finishing, another Harness or model goes first.** The third such end in a row Parks the Ticket. This includes a `DONE` with no commits.
- **A Feature's journey Prover** still waits for the user.
- **Merging into the base branch needs GitHub.** Without it, the last merge is the user's, also with the switch on.
- **The switch for that lives in a file in the user's home.** `loom` refuses to turn it on outside a terminal or inside a Session. A Session that edits the file by hand isn't stopped by loom, only by its Harness's checks.
- **Judgements** go to Claude Code or Codex only. With neither to hand, the raw output of the checks is the rework note.
- **Work a failed merge sent back** is checked and reviewed again from the start, and Parked the third time.
- **Merged Ticket branches stay on GitHub.** loom deletes none.
- **Paid usage can't be ruled out.** loom sees credits only once `/usage` or Codex mentions them, so `loom treadle --start` asks the user to check.

## Tried

**Allowances (2026-12-27).** Read for real, with no tokens used: Claude Code (5-hour and weekly), Codex (30-day) and Antigravity (weekly). Grok Build isn't installed here.

**Timer and sign-in (2026-12-27, macOS 27.3.1).** A temporary launchd agent, removed afterwards, ran each of these with no terminal and no window:

| What | Result |
|---|---|
| `claude -p "/usage"` (2.1.353) | works with the saved subscription sign-in, in about 6 seconds |
| `claude -p` with a prompt, `--permission-mode auto --permission-prompts none` | works |
| `codex app-server`, `account/rateLimits/read` (0.179.0) | works |
| `gh auth status` | works, from the keychain |

- launchd gives a PATH of `/usr/bin:/bin:/usr/sbin:/sbin`, which finds none of `claude`, `codex`, `gh` or `node`. The timer has to carry the PATH of the terminal it was installed from.
- launchd passes on no API keys and nothing from the app that installed the timer.
- `claude -p "/usage"` saves a session record each time unless it is told not to (`--no-session-persistence`).

**A real Queue (2026-12-27).** A throwaway Hub with two repos, local remotes, three tiny Tickets (one `Risk: high`, one behind it). Started once; nobody touched it again:
- Claude Code (Sonnet) built all three, Codex reviewed them, loom merged them, in under 3 minutes. The high-risk one was merged as Provisional and the one behind it went on. The timer removed itself, and `STATUS.md` listed the one review and one default.
- The first try found a fault no stand-in could: `ps` writes a process's start time in the local language, which differs between launchd and a terminal, so live Sessions counted as gone and second ones started beside them. Fixed, with a test.
- It also showed a small model give up over a mistyped path, twice. Since then another model goes next.

**Pull requests on the real GitHub (2026-12-27).** The same Queue, with two private throwaway repos. Each Ticket of the two-Ticket Feature got a pull request into its Feature branch, and GitHub marked it merged once loom pushed the merge. The finished Feature got one into `main`, left to the user. The Feature with a review waiting got none.
- It found one fault: a Session that ended while a step was busy with GitHub wasn't noticed until the timer came round, 10 minutes later. Its helper now waits for that step to end. The timer did pick it up.
- One review by Codex ended without a verdict, and Claude Code did it instead.

**The base merge on the real GitHub (2026-12-27).** The user switched it on for one of those repos, in their own terminal. A one-Ticket Feature was built, reviewed and put in a pull request; loom waited for GitHub's checks and merged it into `main` at its next turn. An older finished Feature, from a run before the switch, was left to the user.
- It found one fault: the switch made the user's terminal the managing Session, so the Queue script held back for 15 minutes. Fixed, with a test.

**Not shown yet:**
- **A real 5-hour limit.** With stand-ins, a refused Session makes the script wait for the reset and go on by itself. The words it looks for come from Claude Code's own messages, but no real limit was reached. The user will test it with v0.30.
- **What GitHub refuses:** failing checks, branch rules that want a person, and a conflict with the base branch were tested against a stand-in for `gh` only.

## Still open

- **T3 environments:** a way to start work in one, and a second computer to try it with.
- **Overage:** loom reads it when `/usage` prints a usage-credits line, and Codex says whether an account has credits. Claude Code prints nothing when credits are off, so the user still confirms that while clearing the stops.
- **Outside effects:** loom can't block every such step. The plan keeps them out of unattended Tickets, and the Harness's own permission checks are the second line.
- **Windows and Linux:** the timer is designed for a Mac first.
- **Leads:** a Lead's plan still needs the user's yes (ADR-0036). Whether a run may start a Lead by itself isn't decided.
