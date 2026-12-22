# Map and dashboard are rendered from static files, with no local server

**Status:** accepted (2026-11-27)

The Map is canonical in a committed `.orchestrator/MAP.md`. It holds a Component table that agents read and loom parses, plus a Mermaid diagram that loom generates from the table. The generated diagram is what you see on GitHub and in IDE previews. The live view is the gitignored `dashboard.html` shell. Loom rewrites a sibling `state.js` on every change. The page re-loads that script every 30 seconds and shows a banner instead of reloading. A `<script>` tag is used because browsers block `fetch()` on `file://` pages but allow scripts from the same folder.

Options considered:
- **A local web server.** It would allow live `fetch` and push updates, but it is a process to keep alive across Sessions, which goes against resumable sessions (ADR 0001).
- **An ASCII map in the terminal or harness widgets.** Every render would spend model context, and harness widgets tie the view to one Harness.
- **A standalone SVG.** Viewers don't reload it, so it adds nothing over the dashboard.

_Update (v0.3): the file is now `.orchestrator/weave-map.md`, so a wayfinder `map.md` keeps its own meaning._

_Update (v0.9, ADR-0011): in workspace mode a single Weave map and dashboard cover the hub and every child repo. Component paths are hub-relative (`<child folder>/<path>`), and the map's stamp names one commit per repo (`commit=hub@…+<name>@…`)._

_Update (v0.27, ADR-0035): in a Hub, each repo has its own Weave map, and the Hub's is an overview of the repos and Areas._
