# Decisions live in Areas, one home each, cited by id everywhere else

**Status:** accepted, built in v0.23 (decided in a grilling session on 2026-12-21). Details are in `docs/proposals/decisions-and-areas.md`. This amends ADR-0011 (Area files are project content in child repos) and ADR-0014 (per-folder files for Areas only).

Weave models code: Components are folders, links come from imports, and Context files explain code. In a repo whose product is decisions (a business plan, a policy set, a study), weave saw only plan items and one large "Planning and decisions" Component. Nothing kept a decision consistent across the ticket that made it, the summary document, the changelog and the handoffs. Copies of one fact drifted apart, and replaced decisions still looked current.

Each of these is one fact copied into several files, then edited in only some of them.

**So every Decision has exactly one home, in the folder it belongs to, and every other mention cites it by id. A cited copy is checked. The same structure serves code, business and study repos.**

## Decisions

**1. Is a Decision the same thing as an ADR?** Yes. An ADR is a Decision whose subject is architecture. The statuses are `proposed | accepted | superseded | retired`.

**2. Where does a Decision live?** In an **Area**: a folder that holds one feature, product or study topic. A folder is an Area exactly when it holds an `INDEX.md` with a `code:` field. `loom draft` proposes Areas from structure and creates them only on a yes. A code repo has no Areas until someone makes one. On the Weave map an Area is a Component of Type `area` (ADR-0020), and its edges come from cited ids.

**3. What does an Area hold?** Four layers. Each answers one question at the least cost, and each fact sits in exactly one of them:

| Layer | File | Written by | Answers |
|---|---|---|---|
| L0 | the repo root's map (`README.md`, or a name set in config such as `BLUEPRINT.md`) | a person, plus a generated map of Areas | what's in this repo |
| L1 | `INDEX.md` | loom, free | what's in this Area, and what's decided |
| L2 | `README.md` | a person | the Area's output: the price sheet, the procedure, the findings |
| L3 | `DECISIONS.md`, evidence | loom and people | why, and what each decision replaced |

A subfolder can be an Area too. A Decision belongs to the nearest Area above it. A repo that keeps one file per decision (`adr/` or `docs/adr/`) can use that folder as its Area's L3 instead of `DECISIONS.md`. An Area uses one layout, and a check flags an Area that has both.

**4. What is an entry?** A heading `## PRC-07 New rates replace the launch rate`, then `Status`, `Decided in` (ticket and round), `Evidence` (files), `Supersedes` / `Superseded by`, `Date`, and the statement. Entries are only ever added. A replaced entry stays where it is, with its status set to `superseded` and a pointer to what replaced it.

**5. How are ids issued?** As an **Area code** plus a number local to the Area: `PRC-07`. The code is declared once, in `INDEX.md`'s frontmatter, so renaming or moving the folder keeps every id. `loom pattern` flags an id used twice (two branches adding `PRC-08`), and `loom bind` refuses to merge a branch whose new ids are already on the base branch. The branch renumbers while its references are still its own. Two Areas claiming one code in one hub are flagged too.

**6. How does other text use a Decision?** It restates a value only with the id beside it: `US$5k (PRC-07)`. This is a **Tagged mention**. When `PRC-07` is superseded, `loom pattern` lists every Tagged mention of it in every file. loom never rewrites the prose around a tag, and an untagged restatement is invisible to the check.

**7. How do repos link to Decisions?** By the same tags. A Tagged mention anywhere in the hub (a code comment, a workflow's JSON, a procedure) is a citation. `loom unravel impact PRC-07` lists every file and Area that cites it, across repos. There is no `applies_to` field.

**8. Where do decisions that span Areas go?** In the repo root's own `DECISIONS.md` (or the hub's). The root is itself an Area. It holds only decisions that really span Areas, so it stays short.

**9. What's generated?** For free, between markers or in files loom made:
- each Area's `INDEX.md`: one line per file and subfolder (summary, `human` or `loom`, status) and a Current decisions list (id and one line for each accepted entry)
- the root's map of Areas: Area, code, summary, number of accepted decisions
- `CHANGELOG.md` at the root, newest first, from every entry's date and status

A file's summary comes from its `summary:` frontmatter, or else its title and first sentence. A file with neither is listed as "no summary", and a model writes one only when asked. Handoffs aren't generated into. They cite ids, and current focus comes from `STATUS.md` (ADR-0024).

**10. How does loom tell its files from a person's?** loom marks every file it creates with `<!-- weave:generated -->`, or `generated: weave` in frontmatter. A file without the mark is a person's. loom writes into a person's file only between `<!-- weave:start <name> -->` and `<!-- weave:end <name> -->` markers that a person placed. The mark travels with the file, so no side list can drift.

**11. Can an Area move to another hub?** Yes. An Area is self-contained: its own links are relative, it refers outside only by id, and it never holds a hub path. Moving it is `git mv` (or a copy) followed by `loom draft`, which re-indexes, checks codes for clashes and lists ids that no longer resolve. There is no move verb.

**12. Does an Area declare its kind?** Yes: `kind: feature | product | study` in `INDEX.md`. `loom draft` proposes it, and a person confirms it. Like a token mode (ADR-0021), it sets defaults and never blocks: a study gets no code-link checks, and a non-code ticket is verified as ADR-0029 says.

## Built differently (2026-12-22)

- **The root is an Area only when it has an `INDEX.md` with a code**, like any other folder. Its index lists the top level only.
- **History isn't flagged.** A replaced id is right in a Decision entry, a changelog, or a tracker ticket that is done, and in a line that also names what replaced it. An id nobody defined is flagged everywhere.
- **An index has a `Cites` list** of the outside Decisions its Area mentions. It is how an Area moved to another hub still knows which of its ids no longer resolve: without it, `OPS-02` can't be told from `ISO-9001`.
- **"Self-contained" covers links and `Evidence:`**, not every path in backticks. An Area whose folder is itself `adr/` is left out, since its files are about the repo around them.
- **An entry with no Status, Date or statement is flagged as incomplete.** An ADR file needs only its Status, and its date is read from that line.
- **A clashing id sends the Ticket to `REWORK`**, like a merge conflict: no attempt is counted, and the note says which free number to use.
- **Edges from tags are drawn, not stored.** They are read from the files each time, so they never go stale in the Edges table.
- **An `INDEX.md` without `generated: weave` is a person's.** It still declares an Area, but loom doesn't write in it.
- **`area` is a Type for Components only**, never for a Ticket. Areas don't count towards the map's Component limit.

## Amendments to earlier ADRs

- **ADR-0011:** child repos still never hold `.orchestrator/`. Area files (`INDEX.md`, `DECISIONS.md`) are project content, useful without weave, and loom writes them in child repos.
- **ADR-0014:** a per-folder file is right where the folder is the unit, which is an Area. A code Component that isn't an Area keeps its Context file in `.orchestrator/`, as before.
- **ADR-0007:** unchanged. Weave doesn't write into trackers. Wayfinder's "Decisions so far" section stays Wayfinder's. The hygiene checks (ADR-0027) flag lines in it that carry a superseded tag, read-only.

## Considered options

- **One file per Decision everywhere.** Clean supersession, but a decisions repo has hundreds, and the per-folder ledger stays small because an Area holds tens. Repos that already keep ADR files keep them (Decision 3).
- **A Decision block inside the resolving ticket.** A second format for one fact is the drift this ADR removes. Tickets cite ids in `Decided in`.
- **A hub-wide counter, `D-0142`.** Short, but it clashes as soon as an Area moves to another hub.
- **Globally unique ids such as `D-7f3a`, or path-based ids such as `pricing#7`.** The first can't be read at a glance. The second breaks on a rename.
- **Topics as a new map concept.** A Topic is a folder of Decisions, and a Component already covers that.
- **BLUEPRINT assembled from accepted Decisions.** It would read as a list. The narrative stays human, and each section's body moves to its Area's `README.md`.
- **`INDEX.md` and the output in one file.** An agent that only wants to know what a folder holds would load the whole output.
- **An `applies_to` field.** A hand-kept list of where a Decision applies is one more copy that drifts. Tags are found.
- **Auto-rewriting stale tags.** The text around a tag is prose a person wrote.
- **Write access to adopted trackers (`loom adopt --decisions`).** It breaks ADR-0007, and with Areas weave never needs it.
- **A per-folder index in every code folder.** ADR-0014's reasoning still holds there: a Component can span folders.
- **Model-written summaries on every change.** They cost tokens each time. Frontmatter and first sentences are free.
