# What v0.31 was tested on

Tried on 2026-12-28 with real agents (Claude Code on its smallest model), real timers and small throwaway projects: a Mac, a Windows 11 PC, and Ubuntu in WSL 2 on that PC. T3 Code 0.1.18, and Orca as it was that month. The automatic tests use stand-in agents; this page is about what only real computers show.

## Tickets built on another computer

Each Ticket went out from the main computer, was built by a Session in the named app, checked there by the Helper, sent back and checked again.

| Main | Worker | App | Travelled through | Result |
|---|---|---|---|---|
| Mac | Windows | T3 Code | herdr | Works. It needed Windows, so its checks ran there too, and a separate Session there reviewed it. Merged |
| Mac | Windows | Orca | herdr | Works, two Tickets. Built and checked there; not merged in the trial |
| Mac | Windows | herdr | herdr | Works, two Tickets. Built and checked on the PC, and one also reviewed there. Merged |
| Mac | Ubuntu | T3 Code | GitHub | Works, merged |
| Mac | Ubuntu | Orca | GitHub | Not to the end. Orca opened the worktree and started Claude Code, which first asked whether to accept its mode without permission checks. The trial left that answer to the user, so no Ticket was built this way |
| Mac | Ubuntu | herdr | GitHub | Works, two Tickets, one merged |
| Windows | Mac | T3 Code | GitHub | Works, merged |
| Windows | Mac | Orca | GitHub | Works, merged |
| Windows | Mac | herdr | GitHub | Works, merged |
| Ubuntu | Windows | T3 Code | shared folder | Works, two Tickets, merged one after the other |

GitHub's connection failed for a moment twice. loom said so, kept waiting, and went on by itself.

## A computer that goes offline

Ubuntu was the main computer. The Windows Helper's timer was switched off while it had a Ticket, and loom's waiting times were shortened from 10 minutes and two hours to about a minute.

- The Ticket stayed with Windows. `loom shuttle --force` refused to start a second Session.
- It was then Parked, with the reason and the time Windows was last heard of.
- When the timer was back on, the Ticket went on by itself and was merged. Its Session had run once.

The full two hours weren't waited out.

## Do the apps hold a Session to a permission limit?

A Session started from the app's command line was told to create a file outside its project folder.

| App | Mac | Windows | Ubuntu |
|---|---|---|---|
| T3 Code | wrote it, no question | wrote it, no question | wrote it, no question |
| Orca | wrote it, no question | wrote it, no question | not run to the end; it starts Claude Code with `--dangerously-skip-permissions` |

**Corrected in v0.32:** both apps have a permission setting, and this trial used its default, full access. With Auto and weave's lock they do hold a Session (`v0-32-tested.md`). What follows is what v0.31 concluded.

T3 Code reported the thread as `full-access`. Neither command line has an option for this. So **no unattended work runs in either app**: the Helper starts Claude Code directly, with its own checks on, and loom says why. Sessions you start with `/weave-run` while you are there run in these apps with full access, on another computer as on this one.

## What each app needs

- **A question only a person can answer.** In a terminal, Claude Code asks whether to trust a folder it hasn't seen. herdr always uses a terminal, and Orca does if its settings say so. loom reports "waiting for a permission answer", never answers it, and gives the Session its work once the user has. One answer was enough: later Tickets of the same project weren't asked about.
  - The trial found that a brief wasn't sent once the question was answered. That is fixed, with a test. The three Sessions that waited got theirs by hand, so the wait itself wasn't seen again with a real person.
- **Orca may ask to skip permission checks.** With its settings as installed on Ubuntu, it starts Claude Code with `--dangerously-skip-permissions`, and Claude Code asks once whether you accept that. loom says so, and the Ticket waits. If you'd rather not, choose T3 Code or herdr there.
- **Orca on Linux without a window** runs as `orca-ide serve`; start it yourself.
- **Windows** starts the timer only while you are signed in. A locked screen is fine.

## Not tried

- A Linux computer of its own (only Ubuntu in WSL 2), and two Macs.
- Harnesses other than Claude Code on another computer.
- A synced folder such as Dropbox or OneDrive, or a network share. The shared folder was one that Windows and WSL both see.
- An Unattended run with real agents through a Helper. The automatic tests cover it with stand-ins.
- T3's and Orca's own links between computers. weave doesn't use them.
