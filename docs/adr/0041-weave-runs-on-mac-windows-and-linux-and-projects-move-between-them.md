# weave runs on Mac, Windows and Linux, and projects move between them

**Status:** accepted, built in v0.30 (decided in a grilling session on 2026-12-27). Details are in `docs/proposals/v0-30.md`. This extends ADR-0038 (the timer), and replaces ADR-0031's limit to Mac and Linux and ADR-0033's exclusion of `/weave-move`.

weave was built on a Mac. Windows was only a worker, and Linux had no timer. The user wants v0.30 to work in every environment, at a quality fit for a release.

**So a Mac, a Windows PC or a Linux computer can be the main computer, and a project can Move between any two of them.**

## Decisions

- **Windows itself, not WSL.** WSL counts as Linux.
- **Git for Windows is required on Windows.** Its `sh` runs the project's commands, so one Verify command means the same on every system.
- **Each system's own scheduler starts the Queue script:** launchd, Task Scheduler, or a systemd user timer. It runs only while the user is signed in, so weave never needs a system password.
- **A Move between different systems rebuilds what belongs to one system.** Packages are set up again by the project's setup steps. Docker data that may not work there is left out and listed. A Move within one system still copies everything.
- **Computer use only where the Harness has it.** Elsewhere the Ticket waits for a Mac or the user.

## Settled while building

- **A copy on Windows is compared as a Mac or Linux has it:** text with the line ends git keeps, links as links, and file modes from git's index. Otherwise every text file would count as changed in a Rejoin.
- **Links that git keeps** become git's small text files on Windows, as after a clone there. Other links are left out and listed, since Windows refuses them to an ordinary account.
- **Setup runs on the new computer as the Move ends,** for the project and for each Ticket's worktree. A setup step that fails is listed and doesn't undo the Move.
- **A Ticket that needs Windows** can run on the main computer when that is a PC.
- **Computer use counts as Mac only.** On Windows and Linux, neither Claude Code nor Codex documents it for the terminal (checked 2026-12-27).

## Considered options

- **Windows only through WSL.** Far less to build. But the user's project and tools would have to live inside WSL, and work that needs Windows would run outside it.
- **PowerShell or `cmd.exe` for project commands.** Nothing to install, but the same command would behave differently on each system.
- **Timers that run when nobody is signed in.** Windows can need a stored password for that.
- **Copy everything on every Move.** Packages built for one system often fail on another, and the failure looks like a fault in the project.
