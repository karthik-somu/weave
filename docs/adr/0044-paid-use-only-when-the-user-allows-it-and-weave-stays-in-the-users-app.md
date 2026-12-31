# Nothing is spent beyond the subscription unless the user allows it, and weave works in the app the user started from

**Status:** accepted, built in v0.32 (decided in a grilling session on 2026-12-28). Details are in `docs/proposals/v0-32.md`. This amends ADR-0043, which kept unattended work out of T3 Code and Orca, and ADR-0039, whose rule against paid use covered only Unattended runs and had no exception.

A stray API key, or credits switched on in an account, can turn subscription work into paid work, in any app. T3 Code and Orca also start Sessions with full access unless their settings say otherwise, so v0.31 ran unattended work outside them. People then couldn't see it in the app they work in.

**So the guards sit below the apps: in Claude Code's own settings and in a check weave makes before each Session. With them in place, unattended work runs in the app the user started from.**

## Decisions

- **Paid use is 0 for every Harness by default.** The user can allow it for one Harness on one computer, with a command or by asking the agent they are working with. No agent does it by itself, and an Unattended run can't. The subscription still goes first.
- **An Unattended run spends only with its own yes and an amount.** weave adds up what its Sessions cost and stops there. Where it can't measure the cost, the run doesn't use paid use.
- **Two tiers of limits:** weave's amount and one the user sets with the provider, which weave asks for. Only the provider's holds in every app.
- **A lock in the user's own Claude Code settings,** on each computer: it blanks what makes Claude Code bill an account, and turns full access off. weave shows the change first, never forces it, and takes it off with one command. No administrator password.
- **A check before each Session,** attended or not, for paid credits, for keys and for a project that puts a key back.
- **A Harness that weave can't check is never used unattended.** Today that is Cursor and Grok Build.
- **weave stays in the app the user started from,** on their other computers too. Where it isn't open, the work goes on in the background. A run started from Claude Code by itself shows in Claude Code's own background sessions.
- **Agents work in Auto.** Unattended work in T3 Code or Orca needs the lock, and T3's default permission set to Auto by the user. An app that fails its test on a system gets none there.
- **weave never answers a permission question.** It Parks the Ticket.

## Found while building

- **Paid use in a run is for Claude Code on the main computer only.** It is the one Harness whose Sessions report their cost and take a limit of their own. Each paid Session gets an equal share of what is left, at least $0.50.
- **T3 Code can't give Codex a second folder.** Codex keeps a worktree's own Git folder read-only unless it is named, so its builds run in the background beside T3 Code. Its reviews commit nothing and show there.
- **The subscription goes first where weave opens the Session's terminal, and in a run.** Elsewhere Claude Code itself takes a key before the subscription, and nothing below it can change that once paid use is allowed.
- **An agent you talk to may allow paid use on your word.** A worker is refused by its folder and its environment. One that leaves its folder on purpose could get round that; only a terminal check would stop it, and that would take away asking the agent.
- **Antigravity's Auto is a sandbox,** not a judge of each command as Claude Code's is. It is the nearest it has, and it held in the tests.
- **A thread in T3 Code can't be ended from outside.** When one runs over its time, its Ticket is Parked and says so.

## Considered options

- **Computer-wide settings.** A project can't undo them, but they need an administrator password on every computer. The user didn't want that.
- **Only asking the user to clear their keys.** A key can come back through a project or another tool.
- **No paid use for anyone.** Simple and safe, but it shuts out people who only have an API key.
- **An amount for all use, attended too.** It would promise more than weave can measure, since the apps start Sessions of their own.
- **Codex's `forced_login_method`.** When it was tried with a stray key, Codex deleted its stored sign-in.
- **Let the user pick an app for each computer.** One more thing to set up, when where they started already says it.
