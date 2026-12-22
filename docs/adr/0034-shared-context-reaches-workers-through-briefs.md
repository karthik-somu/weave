# Shared context and Specialties reach workers through loom's briefs, not through a Harness's own files

**Status:** accepted, to be built in v0.26 (decided in a grilling session on 2026-12-23). Details are in `docs/proposals/hubs-and-leads.md`, and evidence is in `docs/research/home-repo.md`. This extends ADR-0014 (Context files).

A worker in a Child repo is told that repo's rules and nothing about the Hub's. Whether it sees the Hub's `CLAUDE.md` or `AGENTS.md` depends on the Harness: by their docs, Claude Code looks in the folders above, while Codex starts at the repo's root. A worker on another Machine has no Hub folder above it at all. There is also nowhere to say how a field such as marketing works.

**So loom names two short files in every brief they apply to, and every Harness on every Machine gets the same context.**

## Decisions

**1. `SHARED.md`,** at the top of the Hub, holds common facts and the paths of Hub material: branding, research, facts and figures, general preferences. At most 100 lines, because every worker reads it.

**2. `SPECIALTY.md`,** in a department's folder (a Child repo or an Area), says how that field works, which skills to use, the preferred Tier and what a Reviewer checks. At most 60 lines. The nearest one applies. weave drafts it and the user approves it. A program repo doesn't need one, because its `AGENTS.md` covers this.

**3. Which rule wins?** A repo's own rules win over `SHARED.md`.

**4. Who writes `SHARED.md`?** The user writes their own section, and loom never touches it. Orchestrators add short facts through loom, which records who wrote each one. When the file is full, weave suggests cuts and the user approves them. Decisions still need the user's acceptance (ADR-0029).

**5. Who changes the material it points to?** The user and the Hub's Orchestrator. Anyone else suggests a change, which takes effect when the user approves it.

**6. On another Machine,** a worker gets copies of the two files and of the Hub files its Ticket names, as it does for other files in its brief (ADR-0023).

## Off switch

None. Without the files, briefs are as before.

## Considered options

- **Rely on each Harness to load the Hub's files.** It differs by Harness and fails on another Machine.
- **Copy the shared text into every Child repo.** The copies would drift apart.
- **Let agents edit `SHARED.md` directly.** Two could write at once, and ADR-0003 allows changes only through loom.
- **No size limit.** Every line is paid for in every Session.
