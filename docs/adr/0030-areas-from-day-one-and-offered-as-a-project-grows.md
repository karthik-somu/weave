# Areas from day one, and offered as a project grows

**Status:** accepted, built in v0.24 (decided in a grilling session on 2026-12-22). Details are in `docs/proposals/decisions-and-areas.md`. This builds on ADR-0028 and extends ADR-0015 (projects weave builds from scratch).

ADR-0029 moves a repo that's already full of decisions into Areas. That migration costs tokens, and it costs more the longer it's put off. A new project can start with Areas for free, and a small project can take them one Feature at a time, before it needs a migration.

**So `/weave` proposes Areas when it plans a new project, and offers them, for free, when an existing project is about to grow. Every offer can be declined, and none blocks planning.**

## Decisions

**1. When does a new project get Areas?** When `/weave` plans a new project, or the first Feature in a repo with no code, it proposes Areas from the objective. Each has a code and a kind (`product`, `study`, `feature`), and the user approves them with the plan, as ADR-0015 proposes Component folders for new code.

**2. Are a new code project's Components Areas?** No. A Component folder keeps its `AGENTS.md` (ADR-0015), which already does an `INDEX.md`'s job there. Code decisions go to a root ADR Area (`docs/adr/`, code `ADR`). A Component becomes a `feature` Area only if the user asks.

**3. What does a new Area start with?**
- a generated `INDEX.md`, with the code, the kind and a one-line summary taken from the plan
- an empty `DECISIONS.md`
- a `README.md` with three headings for its kind:
  - `product`: What it is · Who it's for · Terms
  - `study`: Question · Method · Findings
  - `feature`: Purpose · Scope · Status

No other folders until something needs one.

**4. What does a new repo's root get?** A root `README.md` with `<!-- weave:start areas -->` markers already placed, an empty root `DECISIONS.md`, `CHANGELOG.md`, and a routing block in `AGENTS.md` in the style of ADR-0014: read the root map first, then one Area's `INDEX.md`, then only the files the task names; cite Decisions by id and never copy one without its tag. The routing block is what turns the layers into fewer tokens read.

**5. A new decisions repo in a hub.** `loom warp --repo <name>=<folder>` proposes `kind = "decisions"` for a child with no code. On a yes, it creates that repo's root layout (Decision 4). The Areas come from the first `/weave` objective. loom never creates anything in a child without a yes.

**6. When does `/weave` offer Areas to an existing project?** In its grounding step, from free signals, when any of these holds:
- the repo has no Areas, and the objective adds a product, a study, or a feature with decisions of its own
- the Feature would add to a summary document longer than `[areas] doc_lines` (300) or with more than `[areas] doc_sections` (8) `##` sections
- the Feature's files would land in a folder with more than `[areas] folder_files` (15) files and no `INDEX.md`

**7. What is offered?**
- **First, always, the free option:** make this Feature's folder an Area. It costs three small files and no migration.
- **Second, with its cost:** split the rest of the repo into Areas, as its own migration Feature (ADR-0029) with a cost per Area. It's never folded into the current Feature.
- **A no is recorded** as `[areas] declined = "<date>"`, with the signal values at that time, the way the Pipeline offer's answer is recorded (ADR-0015). It's asked again only once a signal has doubled.

**8. Code repos.** `/weave` offers an Area in a code repo only when:
- the repo has no decision records and the Feature's plan makes decisions, which gets a root ADR Area
- or the objective isn't code (a pricing study, a runbook set)

Otherwise it says nothing.

**9. Splitting an Area that has grown.** When a Feature would add to an Area with more than `[areas] area_decisions` (40) accepted Decisions, or a `README.md` longer than `[areas] area_lines` (400), `/weave` offers sub-Areas proposed from that README's `##` headings. The split is its own small Feature. Each sub-Area gets a new code. Existing ids are never renumbered: an entry that moves to a sub-Area keeps its original code, so every tag in every repo still resolves. New entries in the sub-Area use its new code.

## Considered options

- **Areas only when someone asks.** Cheapest to build, but by the time anyone asks, the repo needs a migration that costs tokens.
- **Every code Component is also an Area.** `INDEX.md` would repeat `AGENTS.md`, and most code decisions span Components.
- **Offer the whole migration first.** It's the expensive option, put to someone who came to build a Feature. The free option for this Feature comes first.
- **Fold the split into the current Feature.** Its review would mix the Feature's work with a restructure.
- **Ask on every Feature until accepted.** That's nagging. A recorded no, asked again only when a signal doubles, is not.
- **A model judges whether a repo needs Areas.** Every signal is a free count.
- **Renumber ids when an Area splits.** Every tag in every repo would break.
- **No routing block.** Agents would read everything, and the layers would save nothing.

## Built differently (2026-12-22)

- **The offers are `loom draft --offers`.** loom counts the sizes; the skill says whether the plan makes decisions (`--objective decisions`), since loom can't tell.
- **A no also records the sizes at that moment** (`declined_at`), which is what "doubled" is measured against.
- **A new Area's files are made by `loom draft --areas <folder>=<CODE>:<kind> --approve`** on a folder that doesn't exist yet, and the root's by `.=<CODE>`. The root files are an Area too, so they have an `INDEX.md`.
- **A child repo with no code is marked with `loom warp --decisions <name>`**, after the user agrees. loom writes its root files and leaves committing them to the user.
- **A split has no command of its own.** It is an ordinary Feature: new sub-Areas, and entries moved with their ids. loom finds an id wherever its entry is.
