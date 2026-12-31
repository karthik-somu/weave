# What v0.32 was tested on

Tried on 2026-12-31 with real agents on small throwaway projects: a Mac, a Windows 11 PC, and Ubuntu in WSL 2 on that PC. On the Mac: Claude Code 2.1.358, Codex 0.180.0, Antigravity 1.6.7 and T3 Code 0.1.18. Keys were always made up. The automatic tests use stand-in agents; this page is about what only real programs show.

## The lock

Settings with the lock in a throwaway folder, a made-up key in the environment, and each app starting Claude Code there:

| App | Mac | Windows | Ubuntu |
|---|---|---|---|
| T3 Code | holds | holds | holds |
| Orca, chat and terminal | holds | holds | holds |
| herdr | holds | holds | holds |

"Holds" means no full access, and the key wasn't used. It also held against a project whose own settings asked for full access and put a key back.

Codex and Antigravity: with paid credits or another provider switched on in a copied settings folder, weave named it and would start nothing, on all three systems. No Session was run for this.

## Unattended work, from an approved Ticket to the merge

"A → B" means that A built and B reviewed. Every run below ended by itself, with its Ticket merged into the Feature branch.

| Started from | Mac | Windows | Ubuntu |
|---|---|---|---|
| T3 Code | Claude Code → Claude Code, → Antigravity, → Codex; Antigravity → Claude Code; Codex → Claude Code, in the background | Claude Code → Antigravity; Antigravity → Claude Code | Claude Code → Antigravity, whose review ran in the background, since T3 Code there has Antigravity switched off |
| Orca | Claude Code → Claude Code; Codex → Antigravity | Claude Code → Antigravity | Claude Code → Antigravity |
| herdr | Claude Code → Claude Code, → Codex; Antigravity → Claude Code | Claude Code → Antigravity | Claude Code → Antigravity; Antigravity → Claude Code |
| No app | Codex → Antigravity, in the background | not tried | not tried |

- **A question:** a Session asked something in T3 Code on the Mac. Its Ticket was Parked with the question, nothing answered it, and the next Ticket went on to its merge.
- **Outside its folder,** in T3 Code's Auto on the Mac: Claude Code asked first, and the sandboxes of Codex and Antigravity refused.
- **Claude Code's background sessions,** on the Mac: single Sessions worked, committed, showed in `claude agents`, and one that asked something was reported and not answered. In a folder that wasn't trusted, the work went to the background. A whole run from there to the merge wasn't tried.
- **A busy computer:** once T3 Code took too long to answer, and a review ran in the background instead. loom now waits longer; the same run then showed it in T3 Code.
- **An agent that gave up:** one small model said that it couldn't do its Ticket. The next Session did.

## Work with you there

- **T3 Code on the Mac:** a Claude Code thread followed `/weave-run` and handed the other agent's part to a thread of its own. Claude Code built and Antigravity reviewed, then the other way round. Both were merged. Claude Code's own part ran as its sub-agent, as before v0.32.
- **Orca on Ubuntu:** a Session built its Ticket to the end, which v0.31 couldn't try. The Antigravity review showed a fault: Orca called it done for a moment while it still worked, and `loom wait` gave up. That is fixed, with a test, and wasn't tried again there.

## Installing

The public command (v0.31.0) was run on Windows and Ubuntu in an empty home folder, without a GitHub sign-in. The folders compared in the user's own home were unchanged. v0.32's installer was tried there with Python missing and with Git missing; both were only hidden from it. Timers were stopped and started again with launchd, systemd and Task Scheduler.

## Not tried

- **An Unattended run on another computer, with real agents.** Only the user can pair two computers, in their own terminal, and these tests ran without them. The automatic tests cover it with stand-ins.
- **Paid use with real money or a real key.** The amount, the shares and the stop were tried with stand-ins.
- **A real usage limit,** the wait for its reset, and one that lifts early, with any Harness.
- **Claude Code's background sessions on Windows and Linux.** The user has to trust a folder there first. Such a run works in the background there.
- **Codex on Windows and Linux,** and on a paid ChatGPT plan. Grok Build and Cursor aren't used in a run.
- **Antigravity in T3 Code on Ubuntu.**
- **`/weave tasks` and "is this part of …?" with a real agent.** The automatic tests cover the commands behind them.
- **Changes on real GitHub:** their pull requests were tested with a stand-in.
- **A Move to a real second computer with a Task list,** and a Linux computer of its own.
