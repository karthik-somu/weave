# Lenses are drawn by a vendored renderer in the browser, never by a model or a public service

**Status:** accepted (2026-12-12)

The Weave map gains Lenses (Dependencies, Changes together, Impact) for readers who are not programmers, a Code zoom-in inside each Component, and a critical path on the Graph. Every link, count and highlight in them is computed by loom in stdlib Python (imports, Outside services from manifests, hosts and environment variable names, files that change together from `git log`, `graphlib` for work order). loom writes the graphs as Graphviz DOT into `state.js`, and the dashboard draws them with a vendored copy of `@viz-js/viz` (Graphviz compiled to WebAssembly, MIT wrapper), recorded with its licence in `THIRD_PARTY.md`. The page works the same online and offline. Nothing about a private repo leaves the machine. Rendering costs no model tokens, either per render or as standing tool definitions.

Words are the only part a model supplies (amended by ADR-0017: a model may also propose links code can't find, kept only while the lines they cite still show them): verb labels on Edges and plain names for Outside services, written once by an optional `fast`-tier pass and stored in the Weave map's tables, where the user can edit them. Only Edges whose evidence changed are queued again.

One visual language holds across every Lens: shape is what a thing is (Component, data store, Outside service; dashed when planned or only possible), line style is what a link is (solid for uses, dotted for changes together), and colour is state only. On the Graph, dashed lines still wait and dotted lines are done. Every Lens shows a legend.

## Considered options

- **OpenUI, or a model writing Mermaid or D2.** Output changes from run to run, and every render spends tokens that grow with the repo.
- **Public no-login endpoints (kroki.io, mermaid.ink) or diagram MCP servers.** kroki.io logs diagram URLs for up to 30 days, and mermaid.ink publishes no policy. An MCP server's tool definitions sit in every session's context. A user may point weave at their own `KROKI_URL`, but weave never defaults to a public service.
- **D2 via `uvx`.** A strong whole tool, local and deterministic, but it gives a second drawing path that has to match an offline fallback. It stays an option if Graphviz proves limiting.
- **Extending the hand-drawn SVG in `tapestry.py`.** No dependency, but we would be rebuilding automatic layout ourselves.
- **Mermaid's C4 syntax.** It has no legends and no automatic layout.

## Consequences

The licence of the Graphviz build inside the WebAssembly bundle (EPL) is checked before the vendored file is committed. Agents are told never to open the vendored folder.

## Amendment (v0.18, ADR-0020 Stage C): Graphviz clusters also draw the Deployment picture

The Deployment picture nests Nodes inside one another and is not a Lens, so ADR-0020 left its renderer open until a spike. On 2026-12-15 a sample prod picture was drawn from the same scene two ways:

- **Graphviz clusters**, with the vendored `@viz-js/viz` 3.32.0 already in the dashboard: one `subgraph cluster_…` per Node that holds something, a plain node per empty Node, Outside services at `rank=sink`.
- **D2** 0.3.0 (`@terrastruct/d2` on npm, its WebAssembly build run under Node), with the ELK and dagre layouts.

Both nest correctly, three levels deep, and both keep the Outside services outside the environment. D2 with ELK draws neater right-angled arrows; with dagre its nested container labels collide with their frames. Graphviz is more compact, and because it is the renderer the Lenses already use, the picture picks up the same CSS (dark mode, the Type shapes, the selection outline) and the same click wiring with no new code. D2 would add a second drawing path and a 5.4 MB browser bundle (about 4 MB gzipped, against 0.5 MB for Graphviz) that runs in a module Web Worker. It also brings MPL-2.0 plus a long third-party notice (Apache-2.0, EPL-2.0, BSD, OFL fonts embedded in every SVG). Its offline behaviour from a `file://` page was not checked.

**So Graphviz draws the Deployment picture too.** The two are about equal on what decides it (readability and nesting), and ADR-0020 says to prefer the renderer we already ship in that case. loom stays stdlib-only: `picture.py` writes one DOT per environment into `state.js`, and the page draws it with the same vendored file, with the network off. Nothing new is vendored, so `THIRD_PARTY.md` is unchanged. D2 stays the option to revisit if nested pictures outgrow Graphviz's cluster layout.
