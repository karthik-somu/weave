# Components have a Type; where they run is a Deployment picture of its own

**Status:** accepted, to be built in three stages: v0.16, v0.17 and v0.18 (decided in a grilling session on 2026-12-15). Evidence: `docs/research/deployment-diagrams.md`. This amends ADR-0012: it adds shapes and a picture that is not a Lens, and it leaves the renderer choice open until v0.18.

weave plans infra, data and document work as well as code, but the Weave map draws every Component as the same rounded box. Business plan items can't be tied to any Component, and a built Component must have code paths. The map also can't say where anything runs. A phone app that shows a calendar provider's events through our own backend looks the same as a library that calls nothing.

**So each Component has a Type, and where things run is drawn in a Deployment picture next to the map, not on it.**

## Stage A (v0.16): Types, arrows and the repo frame

- **Types.** Every Component has a Type: `code`, `infra`, `data` or `doc`. A map with no Type column reads as all `code`. `loom draft` suggests a Type from the files: the Type most files belong to wins, and a code folder that also holds a Dockerfile stays `code`. The mapper confirms the suggestion. A Type written in the table always wins, and `mend` never changes one. `validate` rejects an unknown Type and only warns when the files clearly disagree with it.
- **Shapes.** Shape shows the Type, in both renderers: code is a rounded box, infra `box3d` (Mermaid `[[ ]]`), data a cylinder (`[( )]`), doc a `note` (`[/ /]`). The Type word is also printed small under the name, and every legend gains a Type row. Colour still means state only, and dashed still means planned.
- **Arrows.** An Edge goes from the side that starts the call. Its label says what information moves ("fetches calendar events from", "sends notification payload to"). A two-way exchange is two Edges, never one double-headed arrow. The Edges table doesn't record who wrote a label, so loom never rewrites one on its own. `draft --labels` also lists generic one-verb labels (`calls`, `uses`, `reports to`, `runs on`), the mapper proposes replacements and splits, and they are written only after the user approves.
- **Repo frame.** One dotted frame surrounds each repo's Components, with Outside services outside it, so it is plain which data leaves our hands. In a hub, each child repo gets its own frame.
- **Ticket Type.** The model that drafts the Tickets writes `**Type:**` on each one: a single Type or a list. `thread` fails a Ticket with no Type line, warns when `Owns` covers a Component of a Type the line leaves out, and asks for a check line for each Type listed. The Graph draws each Ticket with its Type's shape; a Ticket with several Types gets the code shape and a note such as "+infra".
- **Checks by Type.** What a Test contract line names depends on the Type:
  - **code:** a test, with the can-fail check, as before (ADR-0009).
  - **infra:** a check command (`terraform validate` or `plan`, `docker compose config`, a smoke check), with the can-fail check only where the command can fail before the change.
  - **data:** a migration test that runs up and down on a scratch database.
  - **doc:** a Reviewer verdict against the acceptance criteria. An optional `**Sign-off:** <person>` line makes the Ticket wait for that person, even under `autonomy = "autonomous"`.

  This changes what passes verification, so it has a switch: `[verify] by_type = true` by default. Off brings back the old rule (a test for every criterion), and Type lines are still drawn.

## Stage B (v0.17): Nodes, environments and the Runs on Lens

- **Nodes.** A Node is something running: an environment, cluster, host, container, function or store. It is not a Component, which is code. An infra Component *defines* Nodes; a Component *runs on* Nodes. This lets one Component run in several places (the prod and staging clusters). Two new tables in `weave-map.md`:
  - **Deployment:** `| Node | Is | Inside | Defined by | Evidence |`. `Is` holds the Node's kind; the column isn't called Type so it can't be confused with a Component's Type.
  - **Runs on:** `| Component | Node | Evidence |`.
- **Where the rows come from.** loom reads Dockerfiles, the simple parts of compose files (services, images, ports, `depends_on`), CI deploy steps and environment variable names in stdlib Python, at no cost. Terraform, Helm and Kubernetes are read by an opt-in model pass with a token estimate, as for Cited links (ADR-0017): every row cites config lines, and loom checks them. Rows the user writes are always kept.
- **Environments.** Found from names the repo already uses: compose file names (`compose.prod.yml`), `environment:` in CI deploy jobs, Terraform workspace and `*.tfvars` names, and `.env.<name>` file *names* (never their contents). With none, there is one unnamed environment and no environment frame.
- **Runs on Lens.** Each Component gets small tags naming the Nodes it runs on, and an environment filter dims Components that aren't deployed there. No Node is drawn as a box on the map, so the Lens still keeps every Component in place.
- **Impact.** `unravel impact` follows Defined by and Runs on both ways: a change to an infra Component reaches the Nodes it defines and the Components running on them, and a code Component's Impact names where it runs. Each entry carries its evidence.
- **Freshness.** `mend` re-reads the free rows. Model rows are re-checked against their cited lines and flagged when the lines no longer show them. User rows are never touched; `draft` warns when one names a Component or Node that is gone. The dashboard shows each table's freshness.

## Stage C (v0.18): the Deployment picture

- **A tab of its own** in the same dashboard, one environment at a time, chosen with a selector (prod by default when there is one). Nodes nest inside one another, from the environment down to each container or function.
- **Split view.** The Deployment picture can sit beside the map, with one selection for both: clicking a Component lights the Nodes it runs on, and clicking a Node lights the Components that run on it.
- **Outside services** sit at the edge, outside every environment, as closed boxes. They show only what our repo cites: the endpoint or region, and how we sign in (an API key's name or an OAuth scope, never a value). Arrows to them follow the Stage A rule.
- **Renderer.** The stage starts with a spike that draws a sample Deployment picture with Graphviz clusters and with D2. Readability and nesting decide, helped by what the repo frame showed in Stage A. The result amends ADR-0012. Whichever wins must draw with the network off. (Decided in v0.18: Graphviz clusters, the renderer the Lenses already use; see ADR-0012's amendment.)

**Amended 2026-12-26 (ADR-0037):** in an Unattended run, a Ticket waiting only for a sign-off is merged as Provisional, and the sign-off comes later.

## Not decided here

Business and process work is not a Type. Its plan items stay in the map's "not tied to code" list. The sources favour a linked view of its own (ArchiMate's business layer, value streams), but the BPMN and ArchiMate specs couldn't be read this time. It gets its own grilling session later.

## Considered options

- **A separate browser window for infra.** No source discusses it, every tool studied keeps its views in one place, and two windows drift apart. A split view gives both at once.
- **Deployment as a Lens.** Nodes nest, and one Component can run in several places. Both break the rule that a Lens keeps every Component where it is.
- **One canvas with everything.** C4 and Azure's diagram guidance both advise against it, and it can't show more than one environment.
- **`business` as a Component Type.** It has no files, so it would need its own evidence rules, and the sources keep business work in a separate, linked view.
- **Runs on pointing straight at infra Components.** Simpler, but it can't say that one Component runs in two clusters. Structurizr keeps deployment nodes apart from containers for the same reason.
- **Arrows in the direction data moves.** C4 allows it, but Azure, IcePanel and data-flow diagrams draw from the caller, and mixing the two on one map breaks C4's rule that the label must match the arrow.
- **Colour for Type.** Colour already means state (ADR-0012), and Azure warns against colour as the only cue.
- **A YAML or HCL parser for infra files.** It would add a dependency to a stdlib-only loom. The free reading plus a cited model pass covers the same ground.
