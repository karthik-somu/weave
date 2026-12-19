# A project with several repos lives in one parent folder, which is the hub; weave recommends the move and makes it only on a yes

**Status:** accepted, to be built in v0.20 (decided in a grilling session on 2026-12-20). Details are in `docs/proposals/pause-status-runtime.md`. This amends ADR-0011 (workspace mode).

ADR-0011 already requires every child repo to be a folder inside the hub, and the hub to be a git repo (`workspace.py` refuses a child that isn't a git repo in a folder inside the hub, and loom won't run outside a git repo). But weave never says so before the user hits that refusal. Many multi-repo projects start as sibling checkouts (`~/Projects/api`, `~/Projects/web`) that are tied together only by `../api` in a compose file or a `file:../shared` dependency. weave sees each as a separate project, so a Feature can't span them.

**So the parent folder holding a project's repos is the hub, and weave presents that as best practice. When it finds repos that belong together but sit apart, it recommends the layout with a printed plan, and runs the plan only on the user's yes.**

## The layout

```text
~/Projects/acme/            # the hub: a git repo holding .orchestrator/
├── .gitignore              # lists api/ and web/
├── .orchestrator/
├── api/                    # a child: its own git repo, remote and history
└── web/                    # a child
```

- The hub is a git repo, so weave's state has history and can be pushed. The child folders are gitignored in it, so the children stay independent repos with their own remotes, branches and PRs.
- If the user has no hub repo, weave asks them to make one and prints the steps:
  1. make the parent folder
  2. `git init` it
  3. add a `.gitignore` listing the child folders
  4. optionally create a remote for it on GitHub

  loom never creates a GitHub repo or pushes. Once the parent is a git repo, `loom warp --repo <name>=<folder>` sets up workspace mode as before.

## Noticing repos that belong together

loom looks for free signals when a repo is set up (`warp`) and when `/weave` grounds an objective:
- `warp --repo` naming a folder outside the hub (until now an error)
- compose `build:` or `context:` paths into `../<sibling>`
- `file:../<sibling>` or path dependencies in package manifests (`package.json`, `pyproject.toml`, `go.mod` replace lines, `Cargo.toml` path dependencies)
- an objective or plan that names a sibling repo's path

On any signal it recommends the layout. It never refuses to work in the repo as it is.

## The recommendation

The recommendation is a short printed plan:
1. the `mv` commands that put the repos into one parent folder, each repo's `../<repo>.weave` worktree folder too, so it sits beside the repo again as `<hub>/<child>.weave`, the child's default worktree folder (ADR-0011)
2. `git worktree repair <new worktree paths…>` in each moved repo, because git records worktree paths as absolute paths, and both ends moved
3. `loom adopt <child>` for a child that already used weave on its own (ADR-0011)
4. the `[workspace]` table to add to the hub's config, with `worktree_dir` pinned under `[workspace.<child>]` only where the repo had set a custom one (if that folder would resolve outside the hub, the plan says so and doesn't move it)
5. the `.gitignore` lines: each child folder, and each `<child>.weave/`

- **Before offering to run it**, loom checks that no repo has uncommitted changes and no Session is running in any of them. If either is true, it prints the plan and says why it won't run it now.
- **It warns** that Harness and IDE sessions tied to the old paths will need reopening.
- **It runs the plan only after an explicit yes.** It never moves a folder without one.

## Amendments

- **2026-12-20: existing worktrees move with their repo.** The first draft left a repo's worktrees at `../<repo>.weave` while the child's default became `<hub>/<child>.weave`. The default is relative to the repo, so moving the `.weave` folder beside it keeps the layout with nothing pinned. `--apply` refuses while any Claim is live, so no Session is in a worktree while it moves.

## Considered options

- **Children anywhere on disk, through a registry.** ADR-0011 rejected this. Every reader would need a path resolver, and stored paths would change format. Moving repos into one folder takes minutes.
- **The hub as a plain folder, not a git repo.** `.orchestrator/` would have no history and couldn't be pushed or shared, which breaks "the repo is the record".
- **loom creates the hub repo, or its GitHub remote, itself.** Making a repo, and especially making one on an account, is the user's call. Printing the steps costs nothing.
- **Move silently, or refuse until moved.** Moving breaks open editors, Harness sessions and worktrees without warning. Refusing blocks work that runs fine as it is.
- **Git submodules or a monorepo.** ADR-0011 rejected these, because they change how children are cloned, deployed and reviewed.
