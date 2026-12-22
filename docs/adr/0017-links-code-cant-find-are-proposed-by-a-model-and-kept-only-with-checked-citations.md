# Links code can't find are proposed by a model and kept only with checked citations

**Status:** accepted (2026-12-12)

Imports show only some of the links between Components. A web app calling the orders service over HTTP, a worker reading a queue another Component writes to, or wiring done through settings or dependency injection leave no import line, and Swift files in one module, or Kotlin and C# files in one package, use each other without one. So the Weave map either misses those links or shows Edges rows the mapping agent wrote with no evidence, drawn exactly like links found by code.

We let a model propose these links, and let code decide which to keep. A **Cited link** is an Edges row whose Evidence column cites one line in each Component that share a literal (a route, topic, setting or type name), or one line in the From Component whose literal names the To Component (its name, an Also called word, or one of its file names). `loom draft --cite` checks every proposal: the files exist, belong to the right Components, and hold the literal on the cited line. It writes the ones that pass into the Edges table and keeps a record of the ones it turned down in `.orchestrator/cited.json`, which is derived and gitignored. Proposals come first, at no cost, from the Talks to rows of Component guides that already cite lines. A `fast`-tier reading pass is offered, with its token cost, only for Components that have no such guide and whose files changed since they were last read, and it runs only after the user says yes. `[lenses] cited_links = "off"` switches all of it off.

On every `draft` and `mend`, loom checks each Cited link again for free. When the literal has moved within the file, loom updates the line number. When the literal is gone from a cited file, loom marks the row stale, stops drawing it and leaves it out of Impact, and the Component is offered for reading again. A Cited link is drawn as a "uses" line with a hollow arrowhead, and the legend says it was found by a model reading the code. Impact puts the Component at the other end in Must check, in either direction, with the cited lines as the reason. Context files list Cited links with their citations.

This amends ADR-0012, where a model supplies only words. Drawing and checking stay deterministic: a model's proposal reaches the map only through a check that code makes, and it leaves the map when that check fails. It stays within ADR-0008, since a Cited link describes a link with its evidence and rates nothing, so `/unravel` may offer it.

## Considered options

- **Keep links to what code finds.** Readers would miss exactly the links that cross services, often the ones that matter most for Impact.
- **Trust the mapping agent's Edges rows as they are.** They carry no evidence, so they can't be checked or kept fresh, and they look as certain as an import.
- **A model reads the whole repo for links on every refresh.** That costs tokens on each refresh and gives a different answer each run. Here each Component is read once, again only when its files change, and a link stays only while its lines hold.
- **Require only that the cited line mention the target.** A call over HTTP rarely names the Component it reaches. A literal shared by a line on each side holds both ends.
- **A separate table for Cited links.** It would put a second list of edges beside the Edges table. One table with an Evidence column keeps each link in one row, which the user can also edit.
