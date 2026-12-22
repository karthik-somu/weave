# Free hygiene checks on trackers and hub docs

**Status:** accepted, built in v0.22 (decided in a grilling session on 2026-12-21). Details are in `docs/proposals/decisions-and-areas.md`. This extends ADR-0007: weave still never edits an External plan. It only says where one has drifted.

A business repo run with Wayfinder showed drift that loom can already see from the files it reads, with no model:
- two branches each took the next ticket number, so one number names two tickets and `main` skips one
- tickets missing from their map, and a ticket listed twice
- free-text `Status:` lines that fit no known state
- tickets claimed for weeks with no commits
- hub docs in `docs/agents/` that point to paths that don't exist

None of these needs a new record type. They show up in every weave repo that has a tracker, code or not.

**So `loom pattern` gets free hygiene checks, printed as STALE-style lines. They describe and never fix, and External plans stay read-only.**

## The checks

- **Ticket number used twice.** The same number in one effort on two branches, or two files in one effort with the same number. Branches are read with `git ls-tree`, never checked out.
- **Map gaps.** A ticket in `issues/` that the effort's `map.md` never names, or names twice.
- **Unknown status.** A `Status:` whose first word falls in no bucket that `external.bucket()` knows (open, in progress, done). Extra words are allowed in config: `[hygiene] statuses = [...]`.
- **Stale claim.** A ticket in the in-progress bucket whose file and branch have no commit for `[hygiene] claim_days` days (default 7).
- **Dead paths.** A backticked path in a tracker file, a `map.md` or a `docs/agents/*.md` hub doc that doesn't exist in the repo, or in the hub with its child prefix (ADR-0011).

Each finding is one line: `hygiene: <check> · <file>[:<line>] · <what>`. The dashboard shows the count beside the External plan. `loom unravel glance` prints the count, never the list.

## Built differently (2026-12-22)

Read literally, some of these checks would have flagged healthy trackers. As built:

- **Map gaps.** Wayfinder's own format leaves open tickets off the map on purpose. A done ticket the map never names is a gap. An open one is a gap only when the map names another ticket that isn't done. "Twice" means two list items or table rows in one section that start with the ticket, not two mentions.
- **Ticket number used twice.** A branch that only holds a ticket's older or newer name is a rename, not a clash.
- **Dead paths.** A ticket may name a file its work will add, so in a ticket only a path git once had counts. Maps and hub docs are checked in full. Paths git ignores, and folders that weave's and Matt Pocock's docs name before they exist (`docs/adr/`, `.scratch/`), are passed over.
- **Stale claims.** A ticket file git doesn't track, or with uncommitted changes, counts from when it was last saved. A ticket's own branch is one its `Branch:` line names, or one named after the ticket's file. A ticket a weave Ticket took over is skipped, since it has its own Claim.
- **Long lists.** `loom pattern` prints at most 10 findings per check, then a count, to keep what an agent reads short. The dashboard and `--json` hold them all.

## Considered options

- **Fix what's found.** Renumbering a ticket or editing a map writes into an External plan, which ADR-0007 rules out. A person, or the tool that owns the tracker, fixes it.
- **Wait for the Decision model.** These checks need nothing from ADR-0028, and the clash check is the same code the Decision ids need later. Shipping them first helps every tracker now.
- **A model reads the tracker for problems.** Every check above is a file or git fact. A model costs tokens and differs from run to run.
- **Block `bind` on hygiene findings.** These are other people's files. Weave's own gate for clashing ids comes with ADR-0028, and covers only ids weave issues.
