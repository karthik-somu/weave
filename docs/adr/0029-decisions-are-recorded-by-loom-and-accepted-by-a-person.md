# Decisions are recorded by loom from a block and accepted only by a person

**Status:** accepted, built in v0.24 (decided in a grilling session on 2026-12-21). Amended 2026-12-22 (moving existing files). Details are in `docs/proposals/decisions-and-areas.md`. This builds on ADR-0028 and amends ADR-0004 (finished Tickets are filed into their Area).

Before this, every decision round ended with an agent editing four files by hand: the ticket, the summary document, the changelog and the handoff. That manual step is where the copies drifted. Areas (ADR-0028) give each Decision one home. This ADR says how a Decision gets there, who accepts it, and how a repo that's already full of decisions moves over.

**So a session ends with a small machine-readable block, loom writes the entries from it, and only a person moves a Decision to `accepted`.**

## Decisions

**1. How is a Decision recorded?** A grill round, a Wayfinder resolution or a weave Session ends with a fenced ` ```decisions ` block. It has one item per decision: action (`new | supersede | retire | open`), Area code, statement, `decided_in` and evidence. `loom weft` reads the block, issues ids, writes the entries, marks the replaced ones, and refreshes `INDEX.md` and `CHANGELOG.md`. Matt's skills are fetched fresh and never changed, so weave's briefs and the `/weave` skill ask for the block at the end of a session.

**2. Can a person edit `DECISIONS.md` directly?** Yes. Direct edits are allowed and checked: a missing field, an unknown status, a `Supersedes` pointing at nothing, an id used twice. `loom weft` is the normal path, because it issues ids that can't clash.

**3. Who accepts a Decision?** Only a person. `loom weft` writes new entries as `proposed`. A person accepts them with `loom weft --accept <id>…`, or by setting the status in `DECISIONS.md` by hand. The dashboard is static (ADR-0006), so its Decisions tab lists them and can't accept them. `STATUS.md` has one line counting proposed Decisions that are waiting for a person. This is the same rule as everywhere in weave: a model never accepts its own work.

**4. What does "verified" mean for a ticket with no code?** For a ticket in a `product` or `study` Area, verification has two parts:
- the free checks pass on its branch: no Tagged mention of a superseded Decision, no broken reference, `INDEX.md` current
- every Decision the ticket moves from `proposed` to `accepted` was accepted by a person

There's no new verification machinery. A code ticket is verified as before, plus the same free checks.

**5. Where do finished Tickets go?** Live Tickets stay in the hub's `.orchestrator/` while work runs, so state still has one place (ADR-0004, ADR-0011). When a Feature closes, loom files its Tickets into the Area's `tickets/` folder, so the Area carries its own history and can move to another hub. `events.jsonl` stays in the hub. Wayfinder's tickets stay where Wayfinder put them, and entries cite them in `Decided in`.

**6. How does a repo full of decisions move over?** As an ordinary weave Feature that a person asks for. loom makes the skeleton for free: Areas proposed from top-level folders and from the headings of a long summary document, empty `INDEX.md` and `DECISIONS.md` files, and proposed codes. A model extracts the decisions one Area at a time, with its cost shown up front. Every extracted Decision starts as `proposed`, so nothing a model wrote counts as decided until a person accepts it.

## Amendments

- **2026-12-22: migration moves existing files, in its own Ticket.** The first version said where decisions go, but not what happens to files that belong in an Area and sit elsewhere (decided in a grilling session on 2026-12-22):
  - **What moves.** A file cited by one Area only moves into it. A file cited by several stays in the root Area. An Area may link to root-Area files, the one exception to "outside only by id" (ADR-0028). When an Area moves to another hub, `loom draft` lists those links as dependencies to copy or replace.
  - **Who decides.** loom proposes the move list for free, from what already cites each file: summary-doc sections that link it, tickets that name it, and Area tags inside it. A model places only files that nothing cites. The person approves the list before anything moves.
  - **Order.** One move Ticket per repo comes first: `git mv` (history kept), link targets rewritten in files weave may edit (never the prose around them), and a one-line stub, "Moved to `<new path>`", left at the old path of each file an External plan cites, since those links can't be fixed (ADR-0007). The dead-path check (ADR-0027) treats a stub as resolved. A Ticket changes one repo (ADR-0011), so each other child repo that links to a moved path gets its own link-fix Ticket, blocked by the move Ticket, which turns path references to Decisions into tags. Extraction Tickets, one per Area, come last and work from the final paths.

- **2026-12-26 (ADR-0037): in an Unattended run, a Ticket goes on before its Decisions are accepted.** It is merged as Provisional, and its Decisions stay `proposed`. Only a person accepts them, as before.

## Amendments to earlier ADRs

- **ADR-0004:** Ticket files and `events.jsonl` are still the only canonical state while work runs. A closed Feature's Ticket files move to their Area's `tickets/` folder and are read from there.

## Considered options

- **Agents edit the files by hand, and the checks catch mistakes.** That's today's drift with a smoke alarm. Recording is one step only if loom does it.
- **Only `loom weft` may write entries.** A person couldn't fix a typo without a tool.
- **An agent accepts Decisions.** The Decisions are the product in these repos, so accepting one is the user's call.
- **All Tickets live in Area folders from the start.** Ticket state would change inside child repos, on feature branches, in several places at once, which ADR-0004 and ADR-0011 exist to prevent.
- **Tickets never move, and `INDEX.md` links to them.** An Area moved to another hub would lose its history.
- **A one-shot model pass over the whole repo.** One huge review, and a mistake in one Area holds up the rest.
- **Each extraction Ticket moves its own files.** Moves and extraction would be reviewed together, and Tickets would rewrite overlapping links.
- **Copy shared files into each Area.** That brings back the copies this design removes.
- **No migration support.** Old decisions would stay as prose that no check can see, which is where the drift is.

## Built differently (2026-12-22)

- **The same Decision is recognised by its Area and title**, not its statement, so correcting a statement and reading the block again doesn't make a second entry.
- **A Session can write a mark (`PRC-NEW1`) in its prose**, and loom puts the id there. Workers run no loom, so they can't learn the id before they finish.
- **A Ticket's block is recorded on its own branch when loom collects the note**, in a commit by loom. loom's commits don't count as out of scope. Ids on every `weave/` branch count as taken, so parallel Tickets don't clash.
- **Retiring an accepted Decision waits for a yes**: the entry gets a `Retire:` line and stays accepted until `--accept`.
- **`loom weft --leave <id>`** is the person saying a Decision may stay proposed. A worker can say it too, with `left_proposed:` in the block.
- **An entry marked `accepted` by hand on a Ticket's branch still needs `--accept`**, since loom can't tell who wrote it. In the main checkout a hand edit is taken as the person's.
- **Tickets are copied into their Area on the Feature branch**, and the originals in `.orchestrator/` go once that branch has reached the checkout (`loom rethread`). A Feature that is never merged loses nothing. A Ticket with no Area to go to stays where it is.
- **Migration is `loom migrate`**, not part of `loom draft`. loom does the moving itself, in the Move Ticket's worktree, so it costs almost no tokens. A root Area is proposed too, for shared files and Decisions that cross Areas, with an Extract Ticket of its own.
- **Extract Tickets run one after another**, because each edits the root README.
