# Decisions and Areas

An **Area** is a folder whose `INDEX.md` declares a code (`PRC`). Each Decision has one home, an entry in its Area's `DECISIONS.md`, and is cited by id everywhere else: `US$60/h (PRC-07)`.

## Record a round

After each round of the grill, list the decisions made, replaced or left open in a block, and pass it to `weave review decisions -`:

````markdown
```decisions
- new PRC: New rates replace the launch rate
  supersedes: PRC-03
  decided_in: planning, 22 December
  evidence: pricing/research/benchmarks.md
  Each grade has its own hourly rate.
- open OPS: Who signs off a changed procedure
```
````

- Actions: `new <CODE>`, `supersede <ID>`, `retire <ID>`, `open <CODE>` (no answer yet). Every line after an item that isn't a field is its statement.
- weave prints the ids; cite those from then on. Reading a block again changes nothing.
- Every entry starts as `proposed`. Show each one to the user, and run `weave review decisions --accept <ID>…` only for the ones they said yes to. A yes to the plan is not a yes to its Decisions. `weave review decisions` alone lists what waits.

## New project

Propose Areas from the objective along with the plan: folder, code, kind (`product`, `study` or `feature`) and one line each. On the user's yes:

`weave map draw --areas .=<CODE> <folder>=<CODE>:<kind>… --approve`

This makes each Area's first files and the root's map of Areas. A project that will be code keeps its Component folders and gets one Area for its decisions instead: `docs/adr=ADR:feature`.

## Migrate

For a repo already full of decisions. Nothing moves before the user approves the list.

1. `weave migrate [<slug>] [--repo <name>]` (slug `decisions` unless the user names one) prints the Areas it proposes, where each file would go and why, and what extracting each Area would cost. To change the Areas, run it again with `--areas <folder>=<CODE>:<kind>…`.
2. Read only the files marked `?`. In the list it wrote (`moves.md`), give each a place and end its reason with `(model)`; one you can't place stays `?`.
3. Show the user the Areas, the list and the costs, and make the changes they ask for in `moves.md`. On their yes, `weave migrate <slug> --tickets` writes the Feature: Move, a Link fix per other repo, an Extract per Area.
4. Thread and approve it like any Feature. As each Extract is verified, show the user its proposed Decisions, one Area at a time, and accept the ones they approve.

## Split an Area

An ordinary Feature: each sub-Area gets a new code, and entries move with their ids unchanged. Never renumber a Decision; weave finds an id wherever its entry is.
