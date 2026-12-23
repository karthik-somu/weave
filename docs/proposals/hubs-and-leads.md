# Proposal: shared context, hubs and leads (v0.26–v0.27)

Status: agreed. `SHARED.md` and `SPECIALTY.md` were built in v0.26 (ADR-0034); Separate records (ADR-0035) were built in v0.27, part 1, and Leads (ADR-0036) in part 2. The user confirmed the plan on 2026-12-23. Research: `docs/research/home-repo.md`.

## What the user asked for (2026-12-23)

1. **Field instructions per folder:** a short file with a field's instructions, skills, preferred model and review checklist, added to the Tickets there.
2. **A lead is a Session,** started when a piece of work needs sub-tasks, or is complex enough to need tracking over several Sessions. It manages the Sessions under it and tracks the work in weave's existing records.
3. **A program repo needs no lead by default.** It keeps the structure weave already gives it: the map, indexes and handovers.
4. **Shared context reaches every worker** through one short Hub file named in every brief. A repo's own rules win over it. Leads also write common context there, and keep the Hub informed through its task files.
5. **Tasks are split** between Hub tasks and tasks of an Area or Child repo, so work can go on inside a Child repo without the Hub's coordinator.
6. **The user mainly talks to the coordinator,** like a CEO, but can also talk to a lead and see what every Session is doing.

## Facts found in the code (2026-12-23)

- In a Child repo, loom already finds the Hub's records (`workspace.enclosing_hub`), so `/weave-run` can be started there. It then acts on every repo's Tickets, because nothing limits it to one repo.
- loom's writes take a file lock, and a Ticket has one Claim. Nothing else divides the work between two Orchestrators running at once.
- A brief for a Child repo names that repo's rules and not the Hub's (`repo_lines`).

- With its own `.orchestrator/`, a Child repo already uses that instead of the Hub's (`Loom.__init__`). `loom adopt` moves records the other way, from a Child repo into the Hub.
- Hub handling is spread over eight scripts (about 87 lines in `loom.py` mention it).

## Settled in round 4 (2026-12-23)

1. **The Hub is the overall task manager.** A lead runs the Tickets under its own department, Area or repo. It is resumable, not always running.
2. **A lead is started only when needed:** several Tickets, likely to outlast one Session. The plan shows the choice and its estimated cost. Smaller work goes straight to a worker.
3. **Specialty and Lead are separate.** A Specialty is a folder's instructions file and applies with or without a lead. A Lead is a Session.
4. **Each Child repo holds its own task record.** The Hub has its own tasks plus the path to each Child repo's, and reads them when the user asks. This replaces the Hub-only rule of ADR-0011.
5. **Leads add to the shared context file through loom,** which records who wrote each entry. The user's own section is never touched, the file has a size limit, and Decisions still need the user's acceptance.
6. **A change the user gives a lead** is recorded in that repo's own record. The coordinator sees it there.

## Settled in round 5 (2026-12-23)

1. **One record per git repo.** An Area that is only a folder keeps its tasks in the record of the repo that contains it, marked with the Area. An Area's lead sees only that Area's tasks. Tasks of a sub-folder's repo never sit in the Hub.
2. **Work across repos:** the Hub task lists one part per repo, with its path and the order. Each part is an ordinary Feature in its own repo. A part that must wait shows as waiting, and can't be started from the Hub or from its repo until the earlier part is done.
3. **Status is never copied.** The Hub stores the path, and loom reads the status when asked or when the dashboard opens.
4. **A Hub task is done** when every part is finished in its repo and any check the user set across the repos passes. The user closes it.
5. **One managing Session per repo or Area at a time.** A second one is told who has it, and can look but not start work. If the first has stopped, the second can take over.
6. **Records are committed in each repo** by default. For a public or shared repo, loom asks first and can keep them out of git.
7. **Existing Hubs** are moved by one command that shows its plan and runs only on a yes. Until then they work as they do now.

## Settled in round 6 (2026-12-23)

1. **A lead starts as its own visible Session** in a running Host such as herdr, so the user can open it and talk to it. With no Host running, the Coordinator gives the user the command to start it.
2. **The user approves every plan,** once per Feature. A yes given to a lead is confirmed with the Coordinator or in the user's own terminal (decided after round 6, on 2026-12-23). A lead never approves its own plan.
3. **One shared limit for the whole Hub:** 3 worker Tickets at once, plus at most 2 leads. Both can be changed in the Hub only.
4. **Settings:** the Hub's apply by default, and a Child repo can override any except the shared limits. Cloned alone, it uses its own and weave's defaults.
5. **Maps:** each repo has its own detailed Weave map. The Hub's is an overview, with one box per repo or Area and the links between them.
6. **`SHARED.md`,** at the top of the Hub, at most 100 lines. It holds common facts and the paths of Hub-level material: branding, research, facts and figures, general preferences. When it is full, the Coordinator suggests cuts and the user approves them. A Child repo cloned alone works without it.
7. **`SPECIALTY.md`,** in the department's folder, at most 60 lines: how the field works, skills, preferred Tier, what reviewers check. weave drafts it and the user approves it. A program repo doesn't need one: its `AGENTS.md` covers this.
8. **Names:** Orchestrator stays the general role. The Coordinator runs the Hub, and a Lead runs one repo or Area.

## Settled in round 7 (2026-12-23)

1. **Shared material in the Hub** (branding, figures, research) is changed by the user and the Coordinator. A lead can suggest a change, which takes effect when the user approves it. Leads can still add short facts to `SHARED.md` through loom. A worker on another computer gets copies of only the files its Ticket names.
2. **Pause:** from the Hub it pauses everything under it, and from a Child repo only that repo. **Move** always takes the whole Hub; from a Child repo, loom says to run it from the Hub.
3. **Off switch:** one Hub setting turns leads off, and the Coordinator then runs all the work itself. Leads are on by default, because the user approves each one with its cost.

## Release order (confirmed 2026-12-23)

The user asked for the least work for the most result.

| Release | What | Why here |
|---|---|---|
| v0.26 | Windows workers, `SHARED.md` and `SPECIALTY.md`, the file name fix | useful at once, and nothing in it is redone later |
| v0.27 | first PR: a record and map per repo, the Hub's pointers, moving existing Hubs. Second PR: leads, their limits, the dashboard tree | leads need the separate records |
| v0.28 | Rejoin (built) | built once, on the final records; it can't be used until there is a second Mac or Linux computer |

What the order rests on, counted in `loom.py` on 2026-12-23: 61 of 387 functions handle hubs, 39 handle workers, and 6 handle both. Rejoin joins event logs, renumbers Tickets and swaps Hubs, so building it before v0.27 would mean changing its Hub part again. v0.27's first PR also has to keep `/weave-move` and its Split record working with several records, since Rejoin reads that record.

## More facts (2026-12-23)

- `[run] concurrency` (3 Tickets at once) is one limit for the whole Hub today, and Child repos use the Hub's settings. Separate records would give each repo its own limit unless one is shared.
- Claude Code's docs say a sub-agent can start its own sub-agents, but its pages disagree on the default depth. No depth rule was found in Codex's docs. Neither was tried.
- `docs/DESIGN.md` requires an off switch for a release that adds token cost, which leads do.

## Decisions this touched

- **ADR-0001:** the Orchestrator is a chain of resumable Sessions, never an always-on process.
- **ADR-0003:** state changes only through loom.
- **ADR-0004 and ADR-0011:** Tickets and events live only in the Hub, never in a Child repo.
- **GLOSSARY.md** lists "coordinator" and "lead agent" as words to avoid for the Orchestrator. Round 6 settled the new terms.

## Built differently (v0.26)

- **`loom ply "<fact>"`** adds a fact: one line of at most 300 characters, with who wrote it and when, between two markers. Everything outside them is the user's and stays byte for byte as it was. `loom ply` alone says how full the file is.
- **Cuts are made by hand.** When the file is full loom refuses and says to suggest cuts; it has no command to remove a line.
- **A file over its limit is still named in briefs,** with a note to the Orchestrator, so a long file never hides facts.
- **`SPECIALTY.md` works in a single repo too,** for its Areas. `SHARED.md` is for a Hub only.
- **Hub files a Ticket names** go to another computer only if the Hub's git tracks them, up to 3 MB in all, and only when one of the two files applies, so briefs without them are unchanged.

## Built differently (v0.27, part 1)

- **"Done" for a part means merged into its repo's base branch** (the user, 2026-12-23), not only integrated on `weave/<feature>`. loom sees ordinary, squashed and rebased merges, here or on the fetched remote branch. When it can't, `loom braid <task> --merged <repo>` records the user's word, which covers only the Tickets integrated by then.
- **The switch is `[workspace] records = "own"`** in the Hub's config. `warp --repo` writes it when it first makes a Hub, and `loom workspace records --apply` when it moves one. Without it a Hub works as in v0.26, so nothing changes for a Hub until the user moves it.
- **Names:** `loom braid` for Hub tasks (files in `.orchestrator/tasks/`), `loom seat` for the managing Session, `loom workspace records` for the move, `--records NAME=commit|private` for the answer about a public or shared repo.
- **A repo loom can't check counts as shared.** It asks `gh` whether the repo is public or has other collaborators. With no `gh`, or no answer, it asks the user. A repo with no remote is committed without a question.
- **A private record** is kept out of git through the repo's own `.git/info/exclude`, and no tracked file there mentions weave.
- **The managing Session is recognised** by the Harness's session id, else by the process that started loom. A Harness that gives neither can't be told apart from another, so it isn't kept out. Reading is always allowed. Approving a plan needs the seat to be free or one's own, but doesn't take it, so one Session can plan and another run.
- **A child cloned without its Hub** can't know that one of its Features is a part that waits. It works alone, as decided.
- **The Hub's dashboard** is refreshed when a repo under it changes. What it read from other repos goes only in the gitignored `state.js`, never in `STATE.json` or `STATUS.md`.
- **Moving a Hub** gives a Feature that spans repos one Feature per repo and a Hub task that ties them. New records are built beside the old ones and swapped in, and the old ones stay in `.orchestrator/before-records/`, ignored by git. It refuses while a Session runs, and loom refuses other work there until a move that broke off is run again. Secrets that came with an earlier `/weave-move` must be put back first, and they and the Split record are moved, never copied. A Feature's journey stays in the one repo its spec names. If that repo has no part in the Feature, or none is named, its commands are noted in the Hub task.
- **`loom migrate`** (Decisions into Areas) runs in the repo it is about, not in the Hub.
- **The Split record** of a Move also holds each record's event count, and each repo's snapshot holds its plan files even when they are kept out of git, so Rejoin can compare every record.

## Built differently (v0.27, part 2)

- **One command, `loom lead <REPO[/AREA]>`.** `--tickets N --about FILE` plans one and prints its estimate; `--start` and `--close` are the Coordinator's; `--join`, `--note`, `--leave` and `--done` are the Lead's own. Leads need a Hub whose repos keep their own records.
- **The estimate** is 40k tokens for each Session to begin, plus 15k for each Ticket it plans, dispatches, checks and integrates. The Lead's extra cost is the first part. Both numbers are guesses to correct with use.
- **What a Lead is for** is in the Hub's `leads/<place>.md`, committed. What its last Session held is in `lead-note.md` in its own repo's record. A new Session goes on from these and the Tickets.
- **A slot is held** from the moment a Host starts the Session until that Session stops: it leaves, its program ends, its Host says it is gone, it never begins within 15 minutes, or nothing is heard for `run.session_timeout`. With no Host, no slot is taken until the Lead's first command, which checks the limit again.
- **Only Hosts the user can open and talk in start a Lead:** T3 Code, Orca and herdr. Hermes kanban and ACP don't.
- **Approval** is accepted from the Session that manages the Hub, or from the user at a terminal, where loom asks. A new Coordinator first runs `loom rethread` in the Hub.
- **Added Tickets (v0.27.1).** Each approval records its Tickets' ids, and loom checks them when a Ticket is dispatched, picked, inspected or bound, not the State written in its file. Leaving, rejoining, being replaced or adding a Ticket before joining changes nothing. When the Coordinator closes the Lead, loom records what still waits, and it goes on waiting unless the repo's own settings ask for no approval. An approval from before v0.27.1 names no Tickets, so it covers those planned with an older loom, by the version loom stamps on each; one with no stamp waits. A yes ends with its Ticket: a new one that takes the number of a finished, cancelled or deleted Ticket waits.
- **Changed Tickets (v0.27.2).** Each approval also records a short mark of each Ticket's title, Owns and criteria, and so do a dispatch and a pick. Where a Lead works, a Ticket that no longer matches waits at the same four commands, and loom says which part changed. A worker already running goes on, but its work isn't inspected or bound until the yes. Putting the old text back needs none. For a yes from before v0.27.2, the text counts as it is when a Lead is next started.
- **Telling Sessions apart.** A Session started from another one's shell inherits its session id. loom looks at which agent is nearest above the command, and herdr starts a Lead without those variables. On Windows, or for a Harness that runs several Sessions in one program and gives no session id, loom can't always tell; then it refuses to make that Session a Lead, or goes by the id alone.
- **A Lead that lost its place can only look.** After `--leave`, `--done`, `--close` or a timeout it does no work there until `--join` lets it back in, which checks the limit, switch and pause again. When its repo or Area is gone, its record can still be shown and closed.
- **An Area Lead** can't pause its repo, since a pause covers all of it, and can't change another Area's Decisions or the repo's Areas, Weave map and settings. A repo and one of its Areas can't both have a Lead.
- **Turned off while a Lead works,** it can finish what runs but starts no more Tickets.
