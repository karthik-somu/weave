# Windows workers get their commits through herdr's connection, and Windows Tickets are checked there

**Status:** accepted (decided in a grilling session on 2026-12-23), built in v0.26, not yet tried with an agent on a real PC. Details and test results are in `docs/proposals/windows-workers.md`. This extends ADR-0023 (Machines). Amended by ADR-0043 (2026-12-28): where a PC has weave's Helper, a Ticket that needs Windows is reviewed there too.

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
- `/weave-move` to Windows, which needs loom itself to run there. ADR-0041 added it in v0.30

## Off switch

None. With no Windows worker in `config.toml`, nothing changes.

## Considered options

- **WSL.** It would look like a Linux worker, but it's another system to install and keep signed in, and work that needs Windows would still run outside it.
- **A PowerShell version of every worker step.** A second copy of each step to keep in line with the first.
- **git over SSH with a key.** It reuses today's code, but the user has to set up a key, and herdr's connection already carries data both ways.
- **Ordinary work by default, as on other workers.** Failures would often be about Windows and not about the work.

## Built differently (2026-12-23)

What the decisions left open, and how it was settled. More detail is in "Built differently" in `docs/proposals/windows-workers.md`.

- **A rule for `"workers"` means Macs and Linux only** (the user, 2026-12-23). A rule sends work to a PC only when it names it. A Ticket that needs Windows goes only to a PC once one is set up, whatever the rule says, or waits.
- **`**Needs:** windows` sends Implementers, Test authors and Provers there.** A Reviewer only reads, so it runs as for any Ticket.
- **At `bind`,** the repo's `[verify] suite` still runs on the main machine. With no suite, the Ticket's own Verify commands run again on the PC, on the merged commit.
- **If no Windows worker is set up,** a Ticket that needs Windows is checked on the main machine, as before v0.26. If one is set up but not connected, loom says so and records nothing.
