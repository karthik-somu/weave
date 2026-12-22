# Proposal: hygiene checks, Decisions in Areas, and recording decisions (v0.22–v0.24)

Status: v0.22 (ADR-0027) and v0.23 (ADR-0028) are built, each with a "Built differently" section in its ADR; v0.24 is proposed, not built (ADR-0029, ADR-0030). Every decision here was settled in grilling sessions on 2026-12-21 and 2026-12-22 (moving existing files, Areas for new and growing projects). Items marked *unconfirmed* are checked before the code that depends on them is written.

## The problem

weave models code. In a repo whose product is decisions, it showed the whole repo as one "Planning and decisions" Component, and showed the tracker's tickets only as plan items. The same fact, copied into a ticket, a summary, a roadmap and a handoff, soon differed between them, and replaced decisions weren't marked.

The cause, every time: one fact copied into several files by hand, then edited in only some of them.

The principle: **every item has one home, and everything else cites it by id.** The same structure serves code, business and study repos in one hub.

## v0.22: hygiene checks (ADR-0027)

Free STALE-style lines in `loom pattern`. They describe and never fix.

| Check | How |
|---|---|
| Ticket number used twice | per effort, the issue numbers in each local and remote branch's tree (`git ls-tree -r --name-only <ref> -- <tracker>`), plus two files with one number in one tree |
| Map gap | issue numbers in `issues/` vs numbers named in `map.md` (`#NN`, `NN-slug`, or a link to the file); missing or named twice |
| Unknown status | `external.bucket(status) == "other"`, after `[hygiene] statuses` adds extra words |
| Stale claim | in-progress bucket, and no commit touching the ticket file or its branch for `[hygiene] claim_days` (default 7) |
| Dead path | backticked paths in tracker files, `map.md` and `docs/agents/*.md` that resolve neither from the repo root nor, in a hub, from the child's folder |

- Output: `hygiene: <check> · <file>[:<line>] · <what>`, after the External plans lines. `--json` adds a `hygiene` list.
- Dashboard: a count beside each External plan, and the lines in its detail panel.
- `loom unravel glance`: the count only.
- Config:

  ```toml
  [hygiene]
  claim_days = 7
  statuses = []          # extra Status words that are fine in this repo
  off = []               # checks to skip, by name
  ```

- **Built differently:** see that section of ADR-0027. The names for `off` are `duplicate-number`, `map-gap`, `unknown-status`, `stale-claim` and `dead-path`.
- *Unconfirmed:* how map files in the trial name tickets. The parser takes the three forms above and treats anything else as "not named", so a false gap is possible. The fixture covers each form.

## v0.23: Areas and Decisions (ADR-0028)

### The layout

```text
repo/
├── README.md (or BLUEPRINT.md)  L0  person's narrative + <!-- weave:start areas --> generated map
├── DECISIONS.md                     decisions that span Areas (the root is an Area too)
├── CHANGELOG.md                     generated, newest first
└── pricing/                         an Area
    ├── INDEX.md                 L1  generated: files, subfolders, Current decisions
    ├── README.md                L2  the output, written by a person, with Tagged mentions
    ├── DECISIONS.md             L3  full entries, only ever added to
    ├── tickets/                     finished Tickets (v0.24)
    └── research/ …                  evidence
```

### `INDEX.md`

```markdown
---
code: PRC
kind: product
summary: Prices and payment terms for every offer.
generated: weave
---
# Pricing

## Contents
| File | Summary | By | Status |
|---|---|---|---|
| README.md | The price sheet. | human | |
| DECISIONS.md | 9 decisions, 7 accepted. | human | |
| research/benchmarks.md | Competitor rates, Nov 2026. | human | |

## Current decisions
- PRC-07 New rates replace the launch rate
- PRC-09 Introductory and list prices
```

- `code`, `kind` and `summary` are written once on creation and then kept. Contents and Current decisions are regenerated.
- A file's summary is its `summary:` frontmatter, or else its title and first sentence, else "no summary".
- "By" is `loom` for a file with `<!-- weave:generated -->` or `generated: weave`, else `human`.
- A subfolder that is itself an Area is listed by code and summary, not by file.

### `DECISIONS.md` entries

```markdown
## PRC-07 New rates replace the launch rate
- Status: accepted
- Decided in: `.scratch/<effort>/issues/20-set-prices.md` round 2
- Evidence: `research/benchmarks.md`
- Supersedes: PRC-03
- Date: 2026-12-04

A repair is billed by size: US$60/h small, US$80/h medium, US$95/h large.
```

- The heading is `## <CODE>-<NN> <title>`. Numbers are two digits, growing to three after 99.
- Required fields: Status, Date, and the statement. Others are optional.
- Parsed fields are read in either `Key: v` or `**Key:** v` form, as `external.fields` reads tickets.
- With the ADR-folder layout, each file is one entry: `adr/0007-<slug>.md`. The id is `<CODE>-0007`, and the same fields are read from the top of the file.

### Checks (free, in `pattern`, `draft` and `mend`)

| Check | Line |
|---|---|
| Tagged mention of a superseded or retired id | `decisions: stale tag · <file>:<line> · PRC-03 → PRC-07` |
| Tag that resolves to nothing | `decisions: unknown id · <file>:<line> · PRC-12` |
| Id used twice (in one tree, or this branch vs the base) | `decisions: id clash · PRC-08 · <branch>` |
| Two Areas with one code | `decisions: code clash · PRC · pricing/, pricing-old/` |
| `Supersedes` or `Superseded by` pointing at nothing, or not mutual | `decisions: broken link · PRC-07` |
| Accepted entry with an accepted successor | `decisions: still accepted · PRC-03` |
| Area with both `DECISIONS.md` and an ADR folder | `decisions: two layouts · pricing/` |
| Path inside an Area that leaves the Area (other than by id) | `decisions: not self-contained · <file>:<line>` |
| `INDEX.md` older than its folder | `STALE: index · pricing/` (fixed by `mend`) |
| Tracker map line carrying a superseded tag (read-only) | `decisions: stale tag · .scratch/<effort>/map.md:<line> · …` |

- A tag is `\b[A-Z][A-Z0-9]{1,5}-\d{2,4}\b` whose code belongs to an Area in this repo or hub. Anything else that looks like a tag is ignored, so `ISO-9001` and `UTF-8` don't match.
- `loom bind` refuses a merge that would bring in a clashing id. It prints the ids, and which ones to renumber on the branch.

### Map, Lenses and impact

- An Area is a Component of Type `area` (ADR-0020), drawn as its own shape. Its path is the folder.
- Edges between Areas come from Tagged mentions in one Area of another Area's ids. Each edge's label is the ids, and its evidence is file and line, like a Cited link.
- Code files that carry tags give edges from their Component to the Area.
- `loom unravel impact PRC-07` lists the Area, every file that cites it with line numbers, the Components those files belong to, and the entries that supersede it or that it supersedes. This works across repos in a hub.
- The Changes together Lens works unchanged. Documents edited in one commit already count.

### Generated regions and files

- `loom mend` and `loom draft` regenerate:
  - each `INDEX.md`'s Contents and Current decisions
  - the root's `<!-- weave:start areas -->` region, if a person placed the markers
  - `CHANGELOG.md`, which is loom's own file
- loom writes into a person's file only between `<!-- weave:start <name> -->` and `<!-- weave:end <name> -->`. The names are `areas`, `changelog` and `decisions` (the Current decisions list for one Area, placeable in any file).
- `draft` proposes new Areas and their codes. It prints them and writes them only on `loom draft --areas --approve`.

### Weave's own repo

`docs/adr/` becomes an Area. It gets an `INDEX.md` with `code: ADR` and the ADR-folder layout, so ADR-0028 is `ADR-0028`. The ADRs get `Status:` lines where they lack them, which is the only edit to them.

## v0.24: recording and adoption (ADR-0029)

### The block and `loom weft`

````markdown
```decisions
- new PRC: New rates replace the launch rate
  decided_in: .scratch/<effort>/issues/20-set-prices.md round 2
  evidence: pricing/research/benchmarks.md
  supersedes: PRC-03
- open OPS: Who signs off a changed procedure
```
````

- Actions: `new`, `supersede <id>` (new entry plus the pointer), `retire <id>`, `open` (recorded as `proposed` with no statement yet, and listed in Still open).
- `loom weft <file|->` reads every ` ```decisions ` block in a file (a Session's note, a ticket, a grill transcript saved to disk) or on stdin. It then:
  1. issues ids (the Area's highest number on this branch and the base, plus one)
  2. appends the entries as `proposed`
  3. sets `Superseded by` on the replaced entries
  4. regenerates the Area's `INDEX.md` and `CHANGELOG.md`
  5. prints the ids, so the Session can tag its prose with them
- `loom weft --accept <id>…` sets accepted entries and the replaced entries' `superseded` status, then regenerates.
- Re-reading a block that was already recorded does nothing: each item's statement and Area are compared with existing entries.
- The weave skills, the Implementer brief and `/weave`'s grill step end with: "List decisions made, replaced or left open in a ` ```decisions ` block." Matt's skills aren't changed.

### Acceptance and verification

- `STATUS.md`: "Decisions waiting for you: N proposed (`loom weft --accept …`)".
- Dashboard: a Decisions tab, one row per Area with accepted, proposed, superseded, stale-tag and broken-reference counts. Each row opens its entries. It's read-only (ADR-0006).
- A ticket in a `product` or `study` Area is verified when:
  - the decisions checks pass on its branch
  - each Decision it proposed is accepted, or explicitly left `proposed` with a note in its Handover

  A `feature` Area's tickets are verified as before, plus the same checks.

### Filing finished Tickets

- When `bind` integrates the last Ticket of a Feature, loom moves each Ticket file to `<area>/tickets/<feature>-<NN>-<slug>.md`, where the Area is the Ticket's Owns. A Ticket whose Owns spans several Areas goes to the root Area.
- loom records a `filed` event, and `STATE.json` reads filed Tickets from their new path.
- *Unconfirmed:* whether the Feature's spec and handovers should move as well, or only the Tickets. They stay in `.orchestrator/features/<slug>/` until that's decided.

### Migration

`/weave migrate decisions` is an ordinary objective. Planning shows, before anything is approved:

1. **Proposed Areas** from `loom draft --areas`: top-level folders with no code files, and the `##` headings of the root summary document. Each has a proposed code and kind.
2. **The move list**, free: each file outside an Area, with the Area it would move to and why. The reason is what already cites it: a summary section that links it, tickets that name it, or Area tags inside it. A file cited by several Areas stays in the root Area. A model places only the files nothing cites, and those lines are marked `(model)`. The person can edit the list file by file.
3. **The cost estimate** per Area for extraction.

After approval the Feature has these Tickets, in this order:

| Ticket | Repo | Does | Blocked by |
|---|---|---|---|
| Move | the decisions repo | `git mv` each file on the list; rewrite link targets in files weave may edit (never the prose); leave a stub at the old path of each file an External plan cites | none |
| Link fix | each other child repo with links to moved paths | rewrite those links; a path used as a reference to a Decision becomes its tag | Move |
| Extract `<CODE>` | the decisions repo, one per Area | move that section's body into the Area's `README.md`; extract its decisions into a ` ```decisions ` block; tag restated values | Move |

- `loom weft` records extracted decisions as `proposed`. The person accepts them Area by Area.
- The root summary keeps a short narrative and gets the `areas` markers.
- loom finds the links to fix for free: `git diff --name-status -M` on the Move branch for old → new paths, then a search of every repo in the hub for the old paths.
- A **Move stub** is one line, ``Moved to `<new path>`.``, and nothing else. The dead-path check (ADR-0027) follows it and counts the link as resolved. A stub nothing links to any more is listed by `pattern` as safe to delete.
- An Area may link to files in the root Area. When an Area moves to another hub, `loom draft` lists those links as dependencies.

## New and growing projects (ADR-0030)

### A new project

- `/weave` on a new project, or the first Feature in a repo with no code, proposes Areas (code, kind, one-line summary) in the plan.
- On approval, loom creates for each Area:
  - `INDEX.md` (generated)
  - an empty `DECISIONS.md`
  - a `README.md` with the kind's three headings: `product` What it is · Who it's for · Terms; `study` Question · Method · Findings; `feature` Purpose · Scope · Status
- And at the root: `README.md` with the `areas` markers, `DECISIONS.md`, `CHANGELOG.md`, and this routing block in `AGENTS.md` (inside weave's existing `<!-- weave:start -->` block):

  ```markdown
  ### Areas
  Read the root README's map of Areas first, then one Area's INDEX.md, then only the files your task names.
  Cite a Decision by its id (PRC-07). Restate one only with its id beside it. Never copy one untagged.
  ```

- New code projects keep ADR-0015's Component folders and `AGENTS.md`. Their decisions go to a root ADR Area.
- `loom warp --repo <name>=<folder>` on a child with no code proposes `kind = "decisions"` and creates the root layout above on a yes.

### Offers as a project grows

`/weave`'s grounding step counts, for free:

| Signal | Default | Offer |
|---|---|---|
| no Areas, and the objective adds a product, study or feature with decisions | n/a | Area for this Feature |
| summary doc lines or `##` sections | 300 lines, 8 sections | Area for this Feature; migrate the rest |
| target folder files with no `INDEX.md` | 15 | Area for this Feature |
| Area's accepted Decisions or README lines | 40, 400 | split into sub-Areas |

```toml
[areas]
doc_lines = 300
doc_sections = 8
folder_files = 15
area_decisions = 40
area_lines = 400
# declined = "2026-12-22"   # written by loom on a no, with the signal values then
```

- The free option (this Feature's folder becomes an Area) is always offered first. Migration or a split is offered second, as its own Feature, with its cost.
- A no writes `declined`, with the signal values at the time, into `config.toml`. The offer comes back only when a signal has doubled.
- In a code repo, an offer appears only when there are no decision records and the plan makes decisions (a root ADR Area), or when the objective isn't code.
- A split gives each sub-Area a new code. Entries that move keep their original ids. `areas.py` resolves an id by searching every Area's entries, not by its code alone.
- None of this blocks planning.

## Changes, by file

- **`external.py`:** the hygiene checks (`hygiene(root, cfg) -> list[dict]`).
- **New `areas.py`:**
  - finding Areas, parsing `INDEX.md` and entries in both layouts
  - tags, the checks, generating `INDEX.md`, the root map and `CHANGELOG.md`
  - `weft` parsing and writing
- **`loom.py`:**
  - `cmd_pattern`: hygiene and decisions lines
  - `cmd_bind`: the id-clash refusal, and filing Tickets (v0.24)
  - `cmd_weft` (new)
  - `draft --areas`
  - `[hygiene]` defaults
  - `LOOM_VERSION`
- **`mend.py`:** regenerating Area files and named regions.
- **`draft.py`:** the move list (`--areas`), Move stubs, the growth signals.
- **`workspace.py`:** `kind = "decisions"` and the root layout in `warp --repo`.
- **`lenses.py`, `draft.py`:** the `area` Type, edges from tags.
- **`unravel.py`:** `impact <id>`.
- **`tapestry.py`:** hygiene counts, the Decisions tab.
- **`status.py`:** the waiting-decisions line.
- **Skills:**
  - `skills/weave/SKILL.md`: the decisions block in the grill step, migration with its move list, Areas for new projects, and the growth offers in Ground
  - `skills/weave/reference/implementer.md`: the block in the Handover
- **Docs:**
  - README: commands and config
  - DESIGN: the v0.22–v0.24 lines
  - GLOSSARY: Area, Area code, Decision, Tagged mention, Decisions block, Area index, Move stub

## Done when

- **Offline unit tests pass** on a synthetic fixture that reproduces the trial's drift:
  - **v0.22:** a ticket number on two branches, a map gap and a double listing, an unknown status, a stale claim, a dead hub-doc path. Each is found once, External files are byte-for-byte unchanged, and `off` silences a check.
  - **v0.23:**
    - a superseded rate still tagged, an unknown tag, an id clash on a branch that `bind` refuses, two Areas with one code, two layouts, a non-mutual `Supersedes`
    - `INDEX.md` regenerated with the right "By" column
    - a person's file untouched outside its markers
    - an Area moved with `git mv` re-indexed, and its outside references listed
    - impact across two repos of a hub
  - **v0.24:**
    - `weft` issues ids without clashes and is idempotent
    - `--accept` sets both entries
    - a non-code ticket isn't verified while a Decision it proposed is unaccepted
    - Tickets are filed on the last `bind`
    - migration proposes Areas from headings, and a move list placed from citations, with shared files left in the root Area
    - the Move Ticket leaves stubs only for files an External plan cites, and the dead-path check follows them
    - a link-fix Ticket is planned for each other child repo that links to a moved path
    - a new project gets its Areas, root layout and routing block, and `warp --repo` proposes `kind = "decisions"` for a child with no code
    - each growth signal makes its offer, a no is recorded, and the offer returns only after a signal doubles
    - a split keeps every existing id resolvable
- **weave's own `docs/adr/`** is an Area, and `loom pattern` on this repo prints no decisions findings.
- **No switch needed for v0.22.** It only prints, and `[hygiene] off` silences any check.
- **v0.23 and v0.24 do nothing in a repo with no `INDEX.md`,** so a repo that hasn't made an Area behaves as before.
