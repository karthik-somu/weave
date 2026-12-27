# Runtime isolation per worktree: Compose project names, a port rule, warnings, and cleanup that keeps data

**Status:** accepted, to be built in v0.20 (decided in a grilling session on 2026-12-20). Details are in `docs/proposals/pause-status-runtime.md`.

Git worktrees separate files and branches, not running services. weave runs up to `[run] concurrency` Tickets at once (default 3), each in its own worktree. When a repo has a Compose stack, two Tickets that start it share one Compose project name (the folder name, or whatever the file sets), and so share containers, named volumes, networks and published host ports. One Ticket's tests can then write into another's database, or fail because a port is taken.

**So loom gives each worktree its own Compose project, keeps Tickets that would clash from running together, warns about what it can't separate, and never removes data on its own.**

- **One Compose project per worktree.** loom sets `COMPOSE_PROJECT_NAME` for every command it runs in a worktree (verify, the can-fail check, Proofs, setup, `bind`'s suite) and in the environment of every Session it launches there. The name comes from the worktree, so each worktree loom makes has its own project:
  - a Ticket's worktree: `<repo>-<feature>-<NN>`
  - its can-fail worktree: `<repo>-<feature>-<NN>-canfail`
  - a Feature's integration worktree, where `bind`'s suite runs: `<repo>-<feature>-integration`

  The can-fail and integration stacks are temporary, so loom brings them down (never with `-v`) when their step ends. Compose prefixes named volumes and networks with the project name, so they are separate too. This applies only when the repo has a compose file. Briefs carry no extra line.
- **Host ports.** loom reads the published host ports from the compose files for free (`nodes.py` already parses `ports`). Two Tickets whose stacks publish the same host port never run at the same time, the same rule as overlapping Owns. A repo opts a port in by writing it as `"${WEAVE_PORT_5432:-5432}:5432"`, which falls back to the original port outside weave. For each such host port P, loom sets `WEAVE_PORT_<P>` to P + 100 × the worktree's slot (slot 0 for the first worktree, so P itself), and the port rule no longer applies to that port. A port that would pass 65535 isn't set: the compose file's own port applies, and that Ticket waits under the port rule (amended 2026-12-20).
- **What can't be separated.** At planning, loom warns in one line each, read for free from the compose files, about:
  - a fixed `container_name`
  - `external: true` volumes or networks
  - bind mounts to paths outside the repo

  Tickets whose stacks have any of these run one at a time.
- **Cleanup keeps data.** `bind` runs `docker compose -p <name> down` without `-v`. Containers stop, and volumes and their data stay. Left-over volumes are listed in `STATUS.md` (ADR-0024). Each is removed only when the user says yes to that one removal. (Amended 2026-12-27, ADR-0038: in an Unattended run loom also deletes test data it created itself in that run.)
- **Per Machine.** With Machines (v0.21, ADR-0023), the port rule and the one-at-a-time rule apply only between Tickets on the same Machine, because each Machine runs its own Docker. Project names keep the same format everywhere.
- **No Docker.** With no `docker` command, loom skips all of this and the resume check for stacks. `STATUS.md` says "Docker not found: runtime checks skipped".
- **Shown.** `STATUS.md`'s Runtime section shows each worktree's project name, services, published ports and whether the stack is running, plus the warnings and left-over volumes. It never shows environment values.

- **Off switch.** `[runtime] isolate = true` is the default. In a repo with a compose file, Verify runs with a different `COMPOSE_PROJECT_NAME`, so this can change what passes verification, and `DESIGN.md`'s rule asks for a switch. `isolate = false` sets no `COMPOSE_PROJECT_NAME` or `WEAVE_PORT_<P>`, adds no stack conflicts to scheduling and runs no `compose down`, which is v0.19's behaviour. The warnings and `STATUS.md`'s Runtime section stay, because they only read.

This adds no model cost, and a repo with no compose file behaves as before.

## Amendments

- **2026-12-20: names for every worktree, and an off switch.** The first draft named only the Ticket's worktree. That left the can-fail worktree sharing the Ticket's project, and the integration worktree without a name. It also said no off switch was needed, but in a repo with a compose file, Verify now runs with a different environment, which is the case `DESIGN.md`'s switch rule covers.

- **2026-12-20: one variable per port, not one offset.** The first design set a single `WEAVE_PORT_OFFSET` for the repo to add to its ports. Compose can't add numbers: `"${WEAVE_PORT_OFFSET:-0}5432"` with an offset of 100 becomes `1005432`, which isn't a port. So loom now does the arithmetic and exports one finished value per published port, `WEAVE_PORT_<P>`, and the repo's default keeps working outside weave.

## Considered options

- **Leave it to the repo.** Most repos were written for one checkout, so the clash appears only when weave runs Tickets in parallel. weave created the parallelism, so it should handle what follows from it.
- **A Compose override file per worktree that remaps ports.** It silently changes the stack being tested, the remapped ports appear nowhere in the repo, and URLs in tests and config still point at the old ports.
- **Offsets for every repo.** These only work when the compose file uses the variable. Requiring that would mean editing the user's stack before weave can run.
- **`down -v` at `bind`.** It frees disk, but deletes data the user may still want, such as a seeded database. Removing data stays a person's decision.
- **Stop isolating in sequential mode.** One Ticket at a time can't clash with itself, but a Ticket's stack can still clash with the user's own stack running from the main checkout. Separate project names cost nothing.
