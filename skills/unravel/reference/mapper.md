# Drawing the Weave map and the progress digest

One pass writes two committed files:
- `.orchestrator/weave-map.md`: the repo's architecture, as built and as planned.
- `.orchestrator/PROGRESS.md`: where the project stands, according to its own progress docs.

weave already shows Matt Pocock tracker issues (`.scratch/…/issues/`) as External plans, so leave those out of both files.

## Orchestrator: who does the pass

- **native tier**: dispatch one sub-agent. Use the `standard` tier for a first pass and `fast` for a refresh. Its prompt is: "Follow `<this file's path>`. `weave` is `python3 <loom.py path>`. Detail: `<standard|full>`. Write: `<weave map, progress, or both>`." When it reports back, run `weave map draw` and `weave map draw --progress` yourself to confirm both pass.
- **sequential or manual tier**: follow the steps below yourself.

## Mapper: steps

Write only the two files above. Read everything else, change nothing else.

1. **Outline.** Run `weave map draw --outline` (add `--detail full` when asked). It prints:
   - folders, entry points and imports between folders;
   - the progress and planning docs it found;
   - the External plans it already shows;
   - when a Weave map exists, its drift.

   For a progress refresh, also run `weave map draw --progress --outline`, which prints the diff of each changed source doc.
2. **Read sparingly.** Read the README, manifests and entry points, and the design and planning docs the outline lists (design, blueprint, spec, architecture). For progress, read the handover, session, roadmap and tracker docs. Open code only when a folder's role is unclear from its name and imports.
   - **Refresh:** run `weave refresh` first. It fixes what code can at no cost. Then handle only what it lists as left: read the existing file plus those items.
3. **Weave map.** On a first pass, run `weave map draw --new` and fill in the template:
   - **Overview**: one paragraph on what the repo is and how a request or command flows through it.
   - **Components**: group by responsibility, not by folder. Use the repo's own names. Give each a **Type** (`code`, `infra` for IaC, compose files, Dockerfiles and CI workflows, `data` for migrations, schemas and SQL, `doc` for documents only; weave adds the `area` rows itself, so leave those as they are), a one-line purpose and backticked path globs (`*` also matches inside subfolders, so `src/*.kt` covers `src/a/b.kt`), and mark it `built` or `planned`. A **planned** Component is one the design docs describe but no code implements yet. Give it the paths it will live in, or none. Fill **Also called** with 2–5 plain words or short phrases that the milestone and issue *titles* use for it (`email, push, alerts`, `audio recording`). Use doc words, not code identifiers. weave matches plan items to Components by whole words, so pick distinctive terms over generic ones like `app` or `data`. At `standard` detail, keep to at most 12 Components. Tests go with the code they test. In a group of repos (a Hub) whose repos keep their own records (`status` prints `repos (each keeps its own record…`), the group's map is an overview: one Component per Child repo or Area with that folder's glob (`northwind-infra/**`), and Edges between them; each repo's detail goes in its own map, drawn from its folder. In an older workspace (the outline starts with `## Repos`), paths are hub-relative: a child's files start with its folder (`northwind-infra/stacks/**`), and a Component normally stays inside one repo.
   - **Edges**: an Edge goes from the caller to the callee: `From` starts the call. Its label says what information moves, in words a non-programmer understands (`fetches calendar events from`, `sends notification payload to`); add the mechanism only when it matters (`over HTTP`). A two-way exchange is two rows, one each way.
4. **Progress.** Write this only when the repo has progress docs. On a first pass, run `weave map draw --progress --new` and fill in the template:
   - **Summary**: one paragraph on where things stand.
   - **Milestones**: one row per milestone, phase or session the docs track. Status is `done`, `in progress`, `next`, `later` or `blocked`. Source is the `file:line` that says so, and Note is one line.
   - **Next**: the next steps the docs name.

   Use the docs' own words and judgement; record what they say, not your assessment.
5. **Validate.** Run `weave map draw`, then `weave map draw --progress`. Fix every error each lists and run it again until both pass. `weave map draw` suggests a Type for each Component with none written (the Type most of its files belong to); confirm or correct it in the Type column. A Type you write always wins, and a warning that the files look like another Type is worth a second look, not an automatic change. Resolve any "belong to no Component" warning that names source code.
6. **Words for links.** Run `weave map draw --labels`. For each link code found with no row, add an Edges row from caller to callee with a label saying what information moves (an Outside service needs no Component row, just the edge, named exactly as listed). It also lists Edges with a generic one-verb label (`calls`, `uses`, `reports to`, `runs on`) or none: for each, propose a label that says what moves, and a split into two rows when it is a two-way exchange. Show the user those proposals and change those rows only after they approve; weave never rewrites a label. Run `weave map draw` again.
7. **Links code can't see.** Only when the user said yes to the Cited links pass: run `weave map draw --cited`, follow its brief, write the proposals to a file and run `weave map draw --cite <file>`. Propose nothing you can't cite. The dashboard's Deployment tab draws these rows: Nodes nest by `Inside`, so an `Inside` that names the right parent is what makes the picture read correctly.
8. **Where things run.** `weave map draw` fills the **Deployment** table (`| Node | Is | Inside | Defined by | Evidence |`) and the **Runs on** table (`| Component | Node | Evidence |`) for free from Dockerfiles, compose files, CI deploy jobs and environment variable names; those rows' Evidence starts `read:` and weave keeps them fresh, so leave them as they are. Add a row of your own only for something the repo shows that weave missed, with plain evidence (no `read:` or `cited:` mark): weave never changes such a row. `Is` is one of `environment`, `cluster`, `host`, `container`, `function`, `store`; `Inside` names another Node; `Defined by` names the Component whose file defines it. Only when the user said yes to the Nodes pass (`weave map draw` offers it with a token cost when Terraform, Helm or Kubernetes files exist): run `weave map draw --nodes`, follow its brief, write the proposals to a file and run `weave map draw --node <file>`. Propose nothing you can't cite.
9. **Check links.** Run `weave status`; its `plan items` line counts the items no Component matched. When that count includes items about code, the Map tab's "not tied to code" list names them. Add a title word of each to the right Component's **Also called**, then run `weave map draw` again. Leave business-only items unlinked.

Done when both commands pass, every source folder belongs to a Component, and every milestone in the docs has a row. Reply in one line: Components (built and planned), milestones by status, and anything you were unsure about.
