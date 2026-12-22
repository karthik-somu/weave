# Workspace mode: one hub repo holds all weave state for its child repos

**Status:** accepted (2026-12-10)

**Amended by ADR-0026 (2026-12-20):** a project's repos live in one parent folder, the hub, and weave recommends that layout with a printed plan (`loom workspace plan`) that runs only on a yes.

**Amended by ADR-0028 (2026-12-21):** child repos still never hold `.orchestrator/`, but Area files (`INDEX.md`, `DECISIONS.md`) are project content, and loom writes them in child repos.

**Amended by ADR-0035 (2026-12-23), from v0.27:** each Child repo keeps its own record, and the Hub points to it. This replaces decision 5 and the rule that children hold no weave files. A Hub made before v0.27 follows this ADR until it is moved with `loom workspace records`.

Until v0.9, weave was single-repo: `loom warp` put `.orchestrator/`, a weave block in `CLAUDE.md` or `AGENTS.md`, and `docs/agents/` files in the repo it ran in, and every git command ran at that repo's root. A business that runs as a hub folder over several separate GitHub repos (for example a plan repo and an infra repo) had to warp each child on its own. That spread weave files across every child, gave each child its own map and status, and couldn't show a Feature that touches two repos.

In **workspace mode**, a **Hub** (a git repo) declares its **Child repos** in `.orchestrator/config.toml`:

```toml
[workspace]
repos = { "northwind-plan" = "northwind-plan", "northwind-infra" = "northwind-infra" }   # name = folder inside the hub

[workspace.northwind-infra]   # optional; `loom warp` fills these in
base = "main"
suite = ["docker compose -f stacks/edge/compose.yml config -q"]
```

All weave state then lives in the hub's `.orchestrator/`, and the children stay free of weave files. Without a `[workspace]` table, loom behaves exactly as before.

## Decisions

These are the questions we asked about the design, with the answer we chose for each.

**1. How are paths named across repos?** As one hub-relative namespace: a child's file is its own path prefixed with the child's folder (`northwind-infra/stacks/edge/compose.yml`). Weave map Component paths, Ticket `Owns`, PROGRESS sources and guide cites all use these paths. A child's folder must sit inside the hub, so a prefixed path is also a real path on disk, and every reader (`outline`, `unravel`, `validate`) works unchanged. loom translates to the child's own relative path only when it runs git in that child. File listing is the hub's own `git ls-files` (child folders and worktree folders left out) followed by each child's, prefixed.

**2. What does a stamp's commit look like when there are several repos?** It becomes a token with one commit per repo: `hub@1a2b3c4+northwind-plan@5d6e7f8+northwind-infra@9a0b1c2`. A single-repo stamp is still a bare commit. Drift, `mend`, `unravel stale` and the PROGRESS check read each part against its own repo. A repo that's missing from the token (a child added later) counts as entirely new, so the map shows as stale until it's redrawn. This amends ADR-0006: the Weave map, and the dashboard built from it, now cover every child, and a stamp can name several commits.

**3. Which repo does a Ticket change?** A Ticket's required `**Repo:**` field names exactly one child, or `hub` for the hub's own files. Every `Owns` glob must sit under that repo's folder, and `loom thread` rejects a Ticket whose Owns spans two repos. One Ticket, one repo, one worktree, one branch keeps verification, merging and the can-fail check exactly as they are for a single repo. A Feature may span repos. Each repo it touches gets its own feature branch `weave/<slug>` inside that repo, created from that repo's base branch.

**4. Where does the work happen?** In the child. A Ticket's worktree is `<child>/../<child>.weave/<feature>-<NN>`, or the child's own `worktree_dir`. Verify, the can-fail check and Proofs run there. `loom bind` merges into the child's feature branch, in the child's integration worktree, and runs the child's `suite`. When every Ticket is integrated, loom offers one PR per child, targeting that child's own `origin` and base branch. Per-child settings (`base`, `worktree_dir`, `suite`, `test_globs`) live in `[workspace.<name>]`. Every other setting is the hub's.

**5. Where does state live, and how does an Implementer in a child find it?** In the hub only. This amends ADR-0004: the Ticket files and `events.jsonl` are still the only canonical state, but in workspace mode they sit in the hub, never beside the code they describe. Briefs give the loom prefix with `WEAVE_ROOT=<hub>`. loom also finds the hub on its own: when the repo it runs in has no `.orchestrator/`, it looks for an enclosing hub that declares that repo. Briefs also tell the Implementer that the child's own `CLAUDE.md` or `AGENTS.md` rules apply, since weave adds nothing to them.

**6. What does `loom warp` touch?** Only the hub. It checks that each child is a git repo with a commit, writes the per-child defaults it can detect (base branch, suite), and gitignores worktree folders that fall inside the hub. It never writes to a child.

**7. How does a repo that was warped on its own join a hub?** `loom adopt <child>` copies the child's `.orchestrator/` into the hub. It prefixes Owns, Component paths, PROGRESS sources and guide cites with the child's folder, adds `**Repo:**` to each Ticket, appends the child's events, and clears copied stamps so the next `loom draft` re-checks them. Feature branches and worktrees stay where they are. A single-repo worktree already defaults to `../<repo>.weave`, which is also the child's default. `loom adopt <child> --clean` also removes the child's weave files. Those removals are ordinary working-tree changes for the child's own branch-and-PR flow, and loom never commits in a child.

## Considered options

- **Git submodules or a monorepo.** Either would give one `git ls-files`, but they change how the children are cloned, deployed and reviewed. Some children deploy from their own branch → PR → tag flow, and weave shouldn't impose a repo layout.
- **Warp each child and aggregate in the hub.** The hub would only read the children's `.orchestrator/` folders. That keeps every Ticket local to its code, but it is exactly the weave clutter in every child we want to remove, and a Feature can't span repos.
- **Child-relative Owns plus a Repo field.** These globs are shorter to write, but `Owns` would no longer line up with the map's paths, and the "spans two repos" check would be impossible. Hub-relative paths cost one folder name per glob.
- **A structure-agnostic registry.** It would allow children anywhere on disk, nested children and hubs of hubs, with stored paths like `infra:stacks/x` resolved through a name-to-location table. It's more flexible, but every reader would need a resolver instead of opening `<hub>/<path>`, and the stored path format would change, so existing hubs would need a migration. Every layout we have fits inside one hub folder, and moving a child into the hub costs minutes. Revisit this only for children outside the hub (sibling checkouts), and only when a real project's repos can't be moved in. Nested children and hubs of hubs stay out.
- **One stamp per repo in separate attributes.** It's equivalent to a single token, but every stamp parser (map, PROGRESS, guides, Flows) would need a new attribute. A single token fits the existing `commit=` everywhere.

## Consequences

- Single-repo mode is unchanged. Every check above applies only when `[workspace]` is present.
- A child must be a folder inside the hub (not reached through a symlink).
- Cross-repo dependencies are ordinary `Blocked by` lines. loom orders the Tickets, but git can't see a change in one repo from inside another, so a Ticket that needs another repo's code names that in its Test contract.
- Hub-level Tickets (`**Repo:** hub`) work exactly like single-repo Tickets in the hub.
