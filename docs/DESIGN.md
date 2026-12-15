# weave — design

v1 was settled through a `grill-with-docs` session on 2026-11-25, the Weave map and live dashboard (v0.2) in a second one on 2026-11-27, and External plans and the progress digest (v0.3) in a third the same day, and many Harnesses from one repo (v0.13) and Hosts carrying Sessions (v0.15) in grilling sessions on 2026-12-13, and Component Types and the Deployment picture (v0.16–v0.18) in one on 2026-12-15. Vocabulary: [GLOSSARY.md](../GLOSSARY.md). Rationale for hard-to-reverse choices: [adr/](adr/).

## Shape

- Harness-agnostic Agent Skills (`SKILL.md` format). Built first for Claude Code; from v0.13 one repo routes work to every installed Harness (Codex, OpenCode, Antigravity, Hermes, …) natively, through a running Host, over ACP, or by a pasted brief (ADR-0018).
- No background process: every invocation rebuilds its picture from the repo, does bounded work, writes back (ADR-0001).
- Three thin skills, each `disable-model-invocation: true` (zero context until typed). Shared phase files and the `loom` script live once in the repo; skills read them on demand.
- `loom` — Python 3 stdlib-only CLI. The only thing that changes state (ADR-0003).

## Slash commands

| Command | Does |
|---|---|
| `/weave <objective>` | Plan: read or draw the Weave map and progress digest, read External plans, show the dashboard → `grill-with-docs` → `to-spec` → `to-tickets` → Test contracts → human approval. With no objective, shows the Overview (`/unravel`). |
| `/weave-run` | `loom rethread`, then act: approve plans, handle blocks, dispatch the frontier, verify (`inspect`) and integrate (`bind`). |
| `/unravel [target] [level]` | Read-only. Offer one first pass if there is no Weave map, open the dashboard, then explain the repo at the depth asked: Overview, a Component (`glance` free; `guide`, `detail`), a Flow, or `all`. Replaces `/weave-status` (ADR-0008). |

## `loom` commands

`warp [--repo NAME=FOLDER]` (init; `--repo` makes a hub, ADR-0011) · `adopt <repo> [--clean]` (move a child's own weave state into its hub) · `pattern` (text status) · `tapestry` (HTML dashboard) · `collect [<ID>…]` (record workers' Notes, v0.15) · `shuttle <ID> [--no-launch]` (dispatch: print the brief, or start it in a Host / over ACP) · `pick <ID> [--beat]` (Claim + heartbeat; briefs before v0.15) · `knot <ID>` (Checkpoint; briefs before v0.15) · `splice <ID>` (Handover; briefs before v0.15) · `inspect <ID>` (Orchestrator verification + Reviewer) · `darn <ID>` (rework) · `bind <ID>` (integrate) · `rethread` (recovery + rebuild; migrates and refreshes Harness profiles; settles verdicts recorded by remote Reviewers) · `host [orca --allow]` (Harness profiles and Hosts / set Orca up after the user agreed) · `wait <ID…>` (block until a Ticket reports through loom, no tokens) · `draft [--progress]` (validate the Weave map or progress digest, redraw the diagram, print the outline a mapper reads) · `fibre <skill> | --pack DIR` (fetch an outside skill / build a Skill pack) · `thread <slug> --proofs` (Proof offers with costs) · `inspect <ID> --proof [--brief]` (Prover brief / run the Proof) · `inspect --feature <slug> [--brief]` (Feature re-run / journey Prover) · `compare` (numbers within a tolerance) · `unravel impact <C|file>` (what a change reaches) · `checklist <slug>` (Release checklist from a Feature's diff) · `pipeline [--decide …|--template]` (the CI/CD offer) · `draft --labels | --routing` (links needing words and generic labels to relabel / the routing rules alone) · `draft --nodes | --node FILE` (the opt-in Terraform, Helm and Kubernetes pass: its brief / check and keep its rows) · `selvage [--write]` (Claude Code settings that block reading `.env` files). `loom help` shows plain meanings.

## Outside skills (ADR-0002)

Fetched on use, cached by commit SHA ≤24h, followed inline. A bare name comes from `mattpocock/skills@main`. `pstack:`, `cursor-team-kit:` and `cli-for-agent:` names come from those folders of `cursor/plugins@main`. loom's routing table (`FIBRE_NAMED`, `FIBRE_NESTED`) lists every skill weave can name. A test checks that every skill named in a skill file is listed and that each has a stand-in.

- **Offline lookup.** Skill pack (`[fibre] pack`, always wins) → network (3s probe; a failure holds it off for 1h; `[fibre] offline` skips it) → cache → local install → stand-in.
- **Skill pack.** `loom fibre --pack DIR` builds it, with a `manifest.json` of source and SHA and each source's LICENSE.
- **Records.** Briefs carry `WEAVE_TICKET`, so each `fibre` call is logged against its Ticket and shown on the Verification tab.
- **Nested skills.** A pstack skill's references to other pstack skills are fibred too, except orchestration (`arena`, `swarm`, `poteto-mode`, `setup-pstack`, …). Those are refused with the line `Skipped: <skill>, weave owns orchestration`.
- **Forward compatibility.** Ticket fields and round-record keys loom doesn't know are kept and ignored, so going back a version is safe.

| Situation | Skill |
|---|---|
| Vague objective / new Feature | `grill-with-docs` |
| Bigger than one Session can plan | `wayfinder` |
| Conversation → spec | `to-spec` |
| Spec → Tickets | `to-tickets` |
| Bug report | `triage` → `diagnosing-bugs` |
| Implementer | `tdd` (+ `implement`) |
| Uncertain design | `prototype` |
| Reviewer | `code-review`; `pstack:blast-radius` (Risk medium/high); `pstack:benchmark-checklist` (a criterion states a number) |
| Prover | `pstack:create-formal-verification-skill`, only for a Ticket with `Formal: yes` while `[proof] formal = "ask"` |
| Session ending | `handoff` |
| Decision for someone else | `to-questionnaire` |

## Records

```
.orchestrator/
  config.toml                 # gates, autonomy, concurrency, harness profile, tier→model map
  features/<slug>/spec.md
  features/<slug>/issues/NN-<slug>.md   # canonical Ticket (Matt local-tracker format + extensions)
  features/<slug>/checkpoints/  handovers/  verification/   # per Feature from v0.10; rethread moves older repos
  unravel/<component>.md      # Context file: Links from code + optional guide prose (ADR-0014)
  lenses.json  features/<slug>/release-checklist.md        # derived, gitignored
  events.jsonl                # canonical append-only history
  STATE.json  dashboard.html  # derived, gitignored (ADR-0004)
```

Ticket ID `<feature>/NN`. Extension fields (bold-line style): `Owns`, `Size` (S/M/L — L must split), `Risk` (low/medium/high), `Tier`, `Verify`, `Attempts`; from v0.8 `Proof`, `Reference`, `Formal` and `Planned with` (stamped by loom). A Feature's `spec.md` may carry `Journey` and `Journey owns` (and, in a workspace, `Journey repo`). In a workspace (v0.9, ADR-0011) a Ticket also carries `Repo`. Round records gain `machine.can_fail`, `machine.proof_touched` and `proof`; a Feature re-run is `features/<slug>/verification/feature.json`.

`loom` always resolves `.orchestrator/` in the main checkout (`git rev-parse --git-common-dir`); writes take a file lock.

## Lifecycle

`PLANNED → READY → IN_PROGRESS ⇄ PAUSED → AWAITING_VERIFICATION → (REWORK → IN_PROGRESS) → VERIFIED → INTEGRATED`, plus `BLOCKED`, `CANCELLED`. Claims and Checkpoints are separate facts. A stale Claim (or, from v0.15, a Session whose Host says it ended, or that wrote nothing for `session_timeout`) is inspected and resumed, never auto-failed. Only the Orchestrator sets `VERIFIED`/`INTEGRATED`.

## Execution

Routing (ADR-0018, extending ADR-0005): loom picks a Harness profile per dispatch: it must have the Tier's model, allow the role, be under its cap, and fit (`context × ⅔ − overhead − the brief's reading ≥ room[Size]`); the Home Harness with native sub-agents wins ties, then `[run] prefer`. Reviewers, Provers and Test authors prefer a Harness other than the Implementer's, then another model, and never block. Route, in order: native sub-agents of the Home Harness (or sequential) → a running Host (T3 Code, Orca, herdr; the one you're inside first; never started by loom; always loom's worktree) → `acp` where the user set it (`acp.py`, approves every request, logs it) → manual (`Paste into:`; `dispatch = "vscode"` opens VS Code with the brief). From v0.15 (ADR-0019) loom writes the Claim (Harness, model, route) at dispatch and the brief has no command prefix: workers run no loom and write one Note in `.weave/` (excluded through `.git/info/exclude`), which `loom collect`, `wait` and `rethread` turn into records; `loom wait` also asks each Host read-only whether the Session is working, stopped at its prompt, or gone; Hermes's kanban board is a Host for the Hermes Harness, and inside Orca dispatch starts orchestration workers; session briefs and logs (`features/<slug>/sessions/`) are gitignored and removed at `bind`. Branch per Ticket `weave/<feature>-<NN>`; concurrency 3; overlapping `Owns` never run together. Every worktree loom makes is first set up from the repo's `.worktreeinclude` and `t3.json`, as committed on the base branch; a failed setup stops the command (ADR-0012). VERIFIED → merged into `weave/<feature>` → full suite → INTEGRATED. Feature → `main` is always the human's, via PR. Implementers commit and write a `NOT DONE` Note (their Checkpoint) at ~⅔ of the window their brief states.

## Verification

Orchestrator writes Test contract at planning → Implementer writes tests first (`tdd`) and records commands/results → Orchestrator re-runs commands → Reviewer (fresh context, `code-review`) checks every criterion is genuinely asserted and no test was weakened. `Risk: high` adds a separate test author before implementation. Max 2 rework cycles, then escalate.

**Can-fail check (v0.8).** After the Verify commands pass, loom brings only the Ticket's test files onto a scratch checkout of `weave/<slug>` and runs Verify again: at least one command must fail there, or the tests don't test this work. A Test contract line marked `(existing)` covers behaviour already there; when every line is, Verify must pass there instead. Free; it applies only to Tickets stamped `Planned with: loom 0.8` or later, and `[verify] can_fail = false` turns it off.

**Proof (v0.8, ADR-0010).** A second pass, chosen per Ticket while planning: `loom thread <slug> --proofs` lists each Ticket with a Prover estimate, and the user says yes or no. A yes becomes a `**Proof:**` list of commands that drive the app's real surface. Order: machine checks → Prover → `loom inspect <ID> --proof` → Reviewer → human (high risk) → VERIFIED, with no new state. The Prover is never the Implementer, works at `standard` tier on another model where possible, writes only test files inside Owns (product code changes fail the Proof), and commits on the Ticket branch, so its tests join the suite at integration. Each Proof must also fail without the work (`(existing)` lines must pass). After rework the Proof re-runs for free, and the Implementer may not change Proof files. A Proof that is itself wrong goes to the user.

- **Numeric Proofs.** A saved input, a committed reference and a stated tolerance: `python3 "$WEAVE_LOOM" compare <output> <reference> [--rtol R] [--atol A]`, exact when none is given. A non-`(existing)` line needs `**Reference:**` naming where the numbers come from.
- **Feature level.** Once every Ticket is integrated, loom re-runs every Proof on `weave/<slug>` (free) before it offers a PR. A `**Journey:**` in the spec adds one Prover that walks the whole Feature, writing only under `**Journey owns:**`.
- **Formal verification.** `[proof] formal = "ask"` (default `"off"`) offers `pstack:create-formal-verification-skill` for high-risk Tickets that mention concurrency, retries, state machines or parsers, with a cost and a warning when no TLA+ tool is installed. A yes is `**Formal:** yes`, which adds one line to the Prover's brief. With `"off"` nothing about it reaches any brief.
- **Off switch.** `[proof] enabled = false` ignores every `**Proof:**` field, so Tickets verify as in v0.7.

**Checks by Type (v0.16, ADR-0020).** Every Ticket carries `**Type:**` (one Type or a list). `loom thread` fails a Ticket with no Type line or an unknown Type, warns when Owns reaches a Component of a Type the line leaves out, and asks for a Test contract line per Type listed, tagged with its Type (an untagged line is a code test): code a test with the can-fail check; infra `infra:` with a check command in backticks (the can-fail check applies unless the line is `(existing)`); data `data:` naming a migration test that runs up and down on a scratch database; doc `doc:`, judged by the Reviewer, with no Verify needed and no can-fail check for a doc-only Ticket. `**Sign-off:** <person>` on a doc Ticket waits for that person's `loom inspect <ID> --human pass`, even under `autonomy = "autonomous"`. It applies to Tickets stamped `Planned with: loom 0.16` or later; `[verify] by_type = false` brings back the old checks, and the Graph still draws each Ticket in its Type's shape (several Types: the code shape plus "+infra").

## Human gates (`config.toml`)

Plan approval · scope change · escalation after 2 reworks · human review of `Risk: high` — all on by default; `autonomy = "autonomous"` turns off the first two. Merge to `main` is always human.

## Models

Tiers `deep` / `standard` / `fast`, mapped per Harness profile (`[harness.<name>] models`). Orchestrator `deep`, Implementer per Ticket (default `standard`), Reviewer and Prover `standard` on another Harness where one fits. Context windows come from published data with no model: a local server's loaded window → the Harness's default → models.dev → OpenRouter → weave's snapshot; unknown is asked, never guessed. loom fills and refreshes only lines it marked `# loom:`. Sizes are free room: XS 12k (Tier fast, ≤ 2 Owns paths), S 40k, M 100k.

## Weave map

`.orchestrator/weave-map.md` (named `MAP.md` in v0.2; loom renames it) is committed and canonical. It contains a Components table (name, Type, purpose, path globs, `built` or `planned`) and an Edges table (from, to, label), which agents write and `loom draft` validates. `loom draft` regenerates the Mermaid diagram from those tables, so GitHub and IDE previews show the picture without the dashboard (ADR-0006). From v0.17 (ADR-0020) it also holds a Deployment table and a Runs on table for Nodes, below the Edges.

**Types (v0.16, ADR-0020).** Each Component is `code`, `infra`, `data` or `doc`; a map with no Type column (or a blank cell) reads as `code`, so old maps don't change. `loom draft` suggests a Type for each Component with none written: the Type most of its files belong to (IaC, compose files, Dockerfiles and CI workflows → infra; migrations, SQL and schemas → data; documents only → doc), with code winning a tie, so a code folder holding a Dockerfile stays code. The mapper confirms it in the table; a written Type always wins and `mend` never sets or changes one. `validate` rejects an unknown Type and warns when none of a Component's files is of its written Type. Shape shows the Type in both renderers (Mermaid `["…"]`, `[["…"]]`, `[("…")]`, `[/"…"/]`; Graphviz rounded box, `box3d`, `cylinder`, `note`), with the Type word small under the name and a Type row in every legend; colour still means state and dashed still means planned. Each repo's Components sit in one dotted frame (a Mermaid `subgraph`, a Graphviz cluster), one per child repo in a hub, with Outside services outside. An Edge goes from the caller to the callee and its label says what information moves; a two-way exchange is two Edges, drawn as two arrows. `loom draft --labels` also lists Edges with a generic one-verb label (`calls`, `uses`, `reports to`, `runs on`) or none, for the mapper to propose words the user approves; loom never rewrites a label.

- **Planned Components.** Parts the design docs describe but no code implements yet. They may have no paths, are drawn dashed, and are exempt from the "matches no files" check.
- **Drawing.** One sub-agent draws the Weave map, together with the progress digest: `standard` tier the first time, `fast` for refreshes. It reads `loom draft --outline`, a capped summary of folders, entry points and imports between folders, so it never needs the whole repo. Procedure: `skills/weave/reference/mapper.md`.
- **When.** `/unravel` asks once on a repo with no Weave map, and creates only these two files, no other setup. `/weave` draws it during Ground without asking, since it explores the repo anyway.
- **Detail.** `map.detail`: `standard` allows at most 12 Components and a ~2k-line outline; `full` has no limit and a ~6k-line outline. The dashboard adds pan, zoom and search above 12 Components.
- **Validation.** Errors: too many Components, an edge naming an unknown Component, a path matching no files. Warnings: unmapped files, overlapping paths (the first Component in table order wins).
- **Context index (v0.10, ADR-0014).** After the Diagram, loom writes one row per Component and open Feature: its Context file, what it covers, a user-owned "Load when" note, and its state. Rows the user adds are kept as `user-added`. `loom draft` and `loom mend` create missing Context files and rewrite only their Links sections.
- **Words for links.** Links found by code with no Edges row are listed by `loom draft --labels`; one optional `fast`-tier pass adds them with verb labels, stored in the table so they're never asked for again.
- **Cited links (ADR-0017).** The Edges table's fourth column, Evidence, holds the lines that show a link imports can't: `` `web/api.ts:42` → `orders/routes.py:17` (`/orders`) `` (one line in each Component sharing a literal) or `` `web/api.ts:42` (`Orders`) `` (one line naming the target). They come from guides' Talks to rows (free, on `draft` and `mend`) and from one optional `fast`-tier pass: `loom draft --cited` lists the Components to read with a token estimate, and `loom draft --cite FILE` checks the proposals strictly and stores those that pass. A literal two lines share must be distinctive (punctuation, inner capitals or 8+ characters), since a plain word like `shop` ties unrelated lines. When several proposals cite one link, lines in code beat test files and comments, and a line on each side beats a single line; the rest are reported as not used. Backticks around `path:LINE` are optional. The estimate (about one token per 10 bytes of source, capped per Component) was calibrated on one trial. `.orchestrator/cited.json` (derived) records when each Component was last read and what was turned down. `draft` and `mend` update line numbers when the literal moved and mark a row `stale:` when it's gone; a stale link isn't drawn or used by Impact, and its Component is offered again. `[lenses] cited_links = "off"` turns it off.
- **Nodes (v0.17, ADR-0020 stage B).** A Node is something running (an environment, cluster, host, container, function or store), never a Component. `## Deployment` is `| Node | Is | Inside | Defined by | Evidence |` (`Is` is the Node's kind, named so it can't be confused with a Component's Type; `Inside` names the parent Node; `Defined by` the Component whose file defines it) and `## Runs on` is `| Component | Node | Evidence |`, so one Component can run in several places. The Evidence cell says who wrote a row. `read:` rows are loom's own, read for free and stdlib-only (`nodes.py`): Dockerfiles (FROM and the COPY sources, which name the Components a build takes in), the simple parts of compose files read line by line (services, `build`, `image`, `ports`, `depends_on`, environment variable names; an image like `postgres` makes a store), CI deploy jobs (GitHub Actions and GitLab: `gcloud run deploy`, `fly deploy`, `kubectl apply` and similar, with the job's `working-directory` naming the Component), and platform variables code reads (`K_SERVICE`, `AWS_LAMBDA_FUNCTION_NAME`, `FLY_APP_NAME` …). Environments come from names the repo already uses: compose file names (`compose.prod.yml`), `environment:` in CI deploy jobs, Terraform workspace and `*.tfvars` names, and `.env.<name>` file names, never their contents; `production` and `prod` are one environment, and a Node in an environment's compose file or deploy job is named `prod/api` and sits Inside it. With none found there is one unnamed environment and no environment Node. `cited:` rows come from the opt-in model pass over Terraform, Helm and Kubernetes files, shaped like Cited links: `loom draft --nodes` lists the files with a token estimate (config is read whole, about four bytes a token), the model proposes `Deployment | …` and `Runs on | …` lines citing `` `file:LINE` (`literal`) ``, and `loom draft --node FILE` keeps only rows whose literal is on the cited line, whose file belongs to the Defined by Component, and whose line names the Node (a Runs on row: a literal naming the Component). `.orchestrator/deploy.json` (derived) records which files were read and what was turned down. Any other row is the user's and is never changed. Freshness: `draft` and `mend` re-read the `read:` rows (new facts added, rows whose facts are gone dropped), re-check `cited:` rows (a moved literal gets its new line, a missing one marks the row `stale:`, out of the Lens and Impact, and the file offered again), and warn when a user's row names a Component or Node that is gone; an unknown `Is` or a duplicated Node is an error. A map gains the tables only when there is something to put in them. The Mermaid diagram draws no Nodes. `[lenses] deployment = "off"` turns it all off.
- **Drift.** The stamp records the commit the Weave map was drawn at. Each rebuild checks for free, with git alone, for new files no Component covers and for folders added or removed. A stale Weave map becomes a `next` item, and the refresh sends only the old Weave map plus what changed.

## External plans and the progress digest (ADR-0007)

Weave shows plans it didn't create, read-only.

- **Tracker plans.** `loom` parses Matt Pocock's local tracker for free. Each `.scratch/<effort>/` (or the folder `docs/agents/issue-tracker.md` names) with a wayfinder `map.md` or `issues/` becomes an External plan. Each `issues/NN-*.md` is an External Ticket: `Status:` is sorted by its first word into open, in progress, done or other, and `Blocked by:` / `Builds on:` become graph edges.
- **Progress digest.** `.orchestrator/PROGRESS.md` (committed) summarises free-form progress docs (handovers, session tables, roadmaps) as milestones (`done`, `in progress`, `next`, `later`, `blocked`), each citing `file:line`. The same sub-agent pass writes it. `loom draft --progress` validates and stamps it with the source files, and loom flags it stale when a stamped source changes (git only).
- **On the dashboard.** Roadmap shows a card per External plan and the progress table. Board has a read-only section with open, in progress, done and other columns. Graph shows one dependency graph per External plan.
- **Taking over.** `/weave` can take over External Tickets: the new weave Ticket carries `**Source:**` and the original is never edited.
- **Linking to Components.** On every rebuild, loom links each plan item (External Ticket or milestone) to Components. It tries commits whose subject names the item, mapped through the files they changed, then file paths in the item's text, then whole-word Component names and **Also called** terms. A bare issue number that exists in two plans links only when the commit names the plan. Links are derived, never stored, and cost no tokens. They colour the Weave map with the same priority as weave Tickets: blocked, needs attention, in progress, queued, done. The pulse is kept for a live weave agent. `pattern` prints one summary line, and `pattern --component` gives the detail.
- **Leaving trackers alone.** `loom warp` doesn't repoint an existing tracker, so a repo still works with Matt's skills alone.

## Unravel (ADR-0008)

Read-only explanation of how a repo is built, at an explicit depth. The default is the free one.

- **glance** (free). `loom unravel glance` extracts per Component: parts, largest files, declarations (Python `ast`; regex for TS/JS, Kotlin, Java, C#, Go, Rust and Swift), entry points, external dependencies, tests, and history from one `git log --numstat` pass. That includes the AI-assisted share: lines added by commits whose trailers name an AI tool, or by weave integrations. The results are cached in `.orchestrator/unravel/facts.json` (derived).
- **Component guide** (`.orchestrator/unravel/<slug>.md`, committed). A model writes the Purpose, Inside (parts and internal edges), How a call moves through it, Key types, Talks to and Tests sections, plus Key files at `detail` level, from the glance facts and a few key files. `loom unravel check` validates every `file:line` it cites, writes "Where it came from" from git, generates the parts diagram, and stamps the commit and cited files.
- **Flow** (`.orchestrator/unravel/flows/<slug>.md`). Trigger, a Steps table (# | Component | What happens | Where) and Data. loom generates the sequence diagram.
- **Staleness.** A guide or Flow is out of date when files under its Component's paths, or files it cites, change after its stamp. loom names those files.
- **Mend (v0.6, code only).** `loom mend` refreshes without a model:
  - **Weave map.** New unmapped files extend the single Component whose path sits beside them. A new top-level folder becomes a Component, named after the folder with its README's first line as purpose, within the Component limit. Anything ambiguous is listed. Planned Components with code become built. Paths that had files at the stamp and now have none are dropped. Edges are added for at least 2 imports, never removed.
  - **Progress.** Cited lines are re-found by their text, and checkboxes are followed.
  - **Guides and Flows.** Cited `file:line` references that only moved are re-anchored. A guide with a changed or vanished cited line is left untouched and out of date for a model.
  - **Restamping.** Mend restamps what it settled and lists the rest, and `/unravel` offers a `fast`-tier pass for those items only.
- **Cost.** `loom unravel estimate` is arithmetic on line counts. `all guide` and `all detail` always ask first; a single guide asks above `unravel.confirm_above`.
- **Dashboard.** Clicking a Component opens its panel: the guide, or the glance facts. The Flows tab draws sequence diagrams.
- **Briefs.** Implementer briefs list the guides of the Components a Ticket's Owns touches.
- **Install.** `install.sh --only unravel` installs just this skill. `skills/unravel/scripts` and `skills/unravel/reference` link to weave's, so it works on its own.

## Dashboard

There is no server (ADR-0006).

- **Files.** `dashboard.html` is a fixed shell, and `state.js` holds the data, which loom rewrites on every state change. Both are gitignored.
- **Updates.** The open page re-loads `state.js` every `dashboard.check_seconds` (30). A change shows a corner banner listing what moved and a count in the tab title, and clicking **Show** applies it in place. Items that need the human (blocked, a decision) are highlighted. Changes that carry nothing to read, such as heartbeats, apply silently.
- **Lenses (v0.10, ADR-0012).** With `state.js` carrying `lenses` (from `lenses.py`, cached per commit in `lenses.json`), the Map draws one Graphviz layout and switches Dependencies, Changes together and Impact by showing or dimming edges. The Runs on Lens (v0.17) adds small Node tags under each Component, placed after layout so nothing moves, an environment selector that dims the Components not deployed there, and each table's freshness (rows read by loom, cited, stale and yours, and how many `mend` would re-read); clicking a tag selects that Node and shows its evidence, ports, `depends_on` and what runs on it. Impact follows Defined by and Runs on both ways: a change to the Component defining a Node reaches the Node (Must), the Nodes inside it (Should) and the Components running on them, and a Component's own Impact names its Nodes and the Component defining each (FYI), every entry with its row's evidence. The vendored `viz-global.js` is inlined into `dashboard.html`, so `file://` works with no fetch. If it can't load, the hand-drawn Map is used.
- **Links are found for** Python (`ast`), JS/TS (dependency-cruiser when the repo has it installed, else a scan that reads `paths` and `baseUrl` from the nearest `tsconfig.json`/`jsconfig.json`, with comments, `extends` and `references`), Go (`go.mod`), Kotlin/Java/Scala (package and import lines), Rust (`mod`, `crate::`/`super::`/`self::` paths, the workspace's own crates), C# (`using` matched to `namespace`), Ruby (`require_relative`, `require` of files under `lib/`), PHP (`use` matched to `namespace`, `require`/`include` of literal paths), Dart (relative and `package:<own>/` imports) and C/C++ (`#include "..."` next to the file, then by name). Swift is not linked: files in one module need no imports. Each language's method is stored in `lenses.json` as `methods`. Outside services are found from SDK imports in those languages, setting names and addresses in any source file (not docs), and the npm, PyPI, Go, Gradle/Maven, Cargo, NuGet, Gem, Composer and pub manifests (`services.json`).
- **Tabs.** Map, Roadmap, Board, Graph, Agents and Verification. On the Map, each Component takes the colour of its most urgent Ticket state: blocked red, needs attention amber, in progress pulsing blue, all integrated green.
- **Landing tab.** The page opens on Board while work is in flight, Roadmap while a plan awaits approval, and Map otherwise.
- **Opening.** `loom tapestry --show` opens it with Python's `webbrowser` (WSL through `wslview`). It prints a link instead over SSH, in CI or with no display, and when the dashboard was already opened within `dashboard.reopen_hours` (12). It always uses the system browser, because built-in harness browsers (such as the Claude desktop pane) may not load local `file://` pages.

## Scope

- **v1:** spec phases 1–6 on Claude Code + tier-3 for any harness.
- **v0.2:** the Weave map and the live dashboard.
- **v0.3:** External plans, the progress digest, planned Components.
- **v0.4:** plan items linked to Components and coloured on the Weave map.
- **v0.5:** `/unravel` (Overview, Component guides, Flows); `/weave-status` retired.
- **v0.6:** `loom mend`, a free code-only refresh; models only for what it lists.
- **v0.7:** outside skills from `cursor/plugins` (pstack and Cursor) beside Matt's; Skill pack and offline lookup; stand-ins for every skill; skill sources on the Verification tab; Reviewer `blast-radius` / `benchmark-checklist`.
- **v0.8:** can-fail check with `(existing)`; Proof pass and Prover, offered with costs during planning; Feature-level Proof re-run and optional journey; numeric Proofs (`loom compare`); the formal-verification opt-in (`[proof] formal`); dashboard Proof marks (◇ planned, ✓ passed, ✗ failed; ✓ on a Component whose every Proof passed); off switches.
- **v0.9:** workspace mode (ADR-0011): a hub repo holds every weave record for its child repos, which keep no weave files; hub-relative paths, per-repo stamps, `**Repo:**` on Tickets, per-child branches, worktrees, suites and PRs; `loom warp --repo` and `loom adopt`.
- **v0.10:** Lenses (Dependencies, Changes together, Impact) drawn offline by a vendored Graphviz; Outside services and change coupling found by code; `loom unravel impact` and the Release checklist; critical path on the Graph; Context files with a Context index and routing rules; records per Feature; greenfield Component folders with in-place `AGENTS.md`; the Pipeline offer (ADRs 0012–0015).
- **v0.11:** worktree setup from the repo's own `.worktreeinclude` and `t3.json` (ADR-0016), for every worktree loom makes; secrets redacted from records, output and the dashboard; `run.env` to limit what commands see; `loom selvage` (Claude Code rules against reading `.env` files).
- **v0.12:** links for Rust, C#, Ruby, PHP, Dart and C/C++; TypeScript path aliases without dependency-cruiser; Outside services in every source file and in Cargo, NuGet, Gem, Composer and pub manifests; Cited links, links code can't see, proposed by a model and kept only with checked lines (ADR-0017).
- **v0.13:** many Harnesses from one repo (ADR-0018): Harness profiles with context windows from published data, routing by a fit check with Size XS, Reviewer on another Harness, Hosts (T3 Code, Orca, herdr), the ACP client, VS Code hand-over, `loom wait`, `loom host`, `rethread` migration of `[models.*]`, install into every skills folder present.
- **v0.14 (planned):** setup Ticket (`verify-<app>` skill + control CLI), feature-map links, verify-skill freshness.
- **v0.15:** Hosts carry Sessions and loom keeps the record (ADR-0019): workers run no loom and write one Note file; loom claims at dispatch, resolves the brief's skills, and collects Notes into Handovers, Checkpoints, verdicts and Proofs (`loom collect`, `wait`, `rethread`); `loom wait` asks each Host read-only whether a Session is still going; Orca orchestration workers from inside Orca; Hermes's kanban board as a Host for the Hermes Harness; `loom bind` closes the Ticket's herdr terminals (`hc kill` then `hc rm`).
- **v0.16 (ADR-0020 stage A):** Component Types (`code`, `infra`, `data`, `doc`) drawn as shapes; Edges drawn from the caller with the information in the label, generic labels relabelled after approval; a dotted frame per repo with Outside services outside; `**Type:**` on every Ticket and checks by Type (`[verify] by_type`, on by default).
- **v0.17 (ADR-0020 stage B):** Nodes in a Deployment table and a Runs on table, read for free from Dockerfiles, compose files, CI deploy jobs and platform variables; environments from names the repo already uses; the Runs on Lens with an environment filter; Impact through Defined by and Runs on; Terraform, Helm and Kubernetes through an opt-in cited model pass (`loom draft --nodes`, `--node FILE`).
- **v0.18 (planned, ADR-0020 stage C):** the Deployment picture: its own dashboard tab, one environment at a time, a split view with the Weave map sharing one selection; starts with a Graphviz-vs-D2 spike that amends ADR-0012.
- **v2:** keeping formal models current (`maintain-formal-verification-skill`), `statechart`, API/SDK execution, budget tracking, hybrid mode, scheduled waking.

## Done when

`loom` unit tests (stdlib `unittest`) pass, and an end-to-end trial on a throwaway repo plans a small Feature, dispatches 2 Tickets in parallel, sends one through rework, and resumes a deliberately killed Session. From v0.7, every skill step also works with the network blocked, using a Skill pack or the stand-ins. From v0.8, a release that adds token cost or changes what passes verification can be switched off in `config.toml` (or reverted) on a repo that used it, and the previous version still works there; a release that does neither needs no switch (v0.13: with one Harness it behaves as before; v0.15: every gate unchanged and less worker context, so no switch, and briefs already in flight still work). Where an older, simpler behaviour is worth keeping, it stays usable under its own name.

## Packaging

Private repo `karthik-somu/weave`, skill folders symlinked into `~/.claude/skills/`.
