# Windows workers get their commits through herdr's connection, and Windows Tickets are checked there

**Status:** accepted, to be built in v0.26 (decided in a grilling session on 2026-12-23). Details and test results are in `docs/proposals/windows-workers.md`. This extends ADR-0023 (Machines).

ADR-0023 assumes that a worker has a Unix shell, a home folder starting with `/`, and SSH that git can use without a password. The user's second computer is a Windows 11 PC. herdr runs on it natively and connects to it, but git over SSH is refused without a password there, and `sh` isn't on its PATH.

**So a Windows worker needs only herdr, Git for Windows and a Harness. Everything loom sends or fetches goes through herdr's own connection.**

## Decisions

**1. How is the PC reached?** Natively through herdr, without WSL.

**2. What must be installed?** Git for Windows, for git and the Unix tools it includes, and at least one Harness. loom checks and says what is missing. It never installs anything.

**3. How do commits travel?** git packs them, and `hc exec` carries the pack, in parts when it is large. No SSH key is needed. Mac and Linux workers keep git over SSH.

**4. Which Tickets go there?** Only chosen ones: a Ticket that names the PC, one that needs Windows, or one that matches the user's placement rule. The default for other workers (ADR-0023) doesn't apply, because a Mac project's setup or tests can fail on Windows for reasons that have nothing to do with the Ticket.

**5. Where is a Ticket checked?** One that needs Windows is checked on the PC. loom starts the commands itself, never the agent that did the work. Every other Ticket is checked on the main machine, as before.

## Out of scope

- computer use on Windows
- `/weave-move` to Windows, which needs loom itself to run there (ADR-0031 still refuses it)

## Off switch

None. With no Windows worker in `config.toml`, nothing changes.

## Considered options

- **WSL.** It would look like a Linux worker, but it's another system to install and keep signed in, and work that needs Windows would still run outside it.
- **A PowerShell version of every worker step.** A second copy of each step to keep in line with the first.
- **git over SSH with a key.** It reuses today's code, but the user has to set up a key, and herdr's connection already carries data both ways.
- **Ordinary work by default, as on other workers.** Failures would often be about Windows and not about the work.
