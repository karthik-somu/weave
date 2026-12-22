# Unravel only describes, and understanding is separate from acting

**Status:** accepted (2026-11-30)

`/unravel` explains how a repo is built: its Overview, Component guides and Flows. It describes what is there, in the code's own terms. It never rates quality, flags problems or suggests changes. It writes only inside `.orchestrator/`, never edits code and never commits. When a guide falls out of date, it names the files that changed and nothing more. AI-assisted code is reported only where a commit says so explicitly, as a statement of where the code came from.

`/weave-status` did two jobs: showing the repo and its progress, and acting on them (recovering Claims, approving plans, offering a PR). It is removed. Viewing moved to `/unravel`, and acting moved to `/weave-run`, which already starts by recovering.

Options considered:
- **Keep `/weave-status` and add unravel beside it.** That leaves two commands that both show the dashboard, and a status command that can dispatch agents in a repo someone has just handed you.
- **Fold acting into `/unravel`.** One command, but a read-only tool for understanding someone else's code would then be able to change state, which is the opposite of what a reader expects.
- **Let unravel judge as well (an audit).** Other tools and skills already do that better. Mixing judgement into the explanation would make the explanation less trustworthy.

Depth is chosen on purpose, and the cheapest depth is the default. `glance` uses only facts `loom` extracts for free; `guide` and `detail` spend model tokens, and requests for a whole repo show a cost estimate first.
