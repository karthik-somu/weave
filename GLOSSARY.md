# weave

A harness-agnostic skill that turns high-level objectives into verified code through tickets that live in the repo. The repo, not the conversation, holds all progress.

## Language

v0.34 gave seven words a plainer one: agent, app, group of repos, autorun, waiting for your review, waiting for your answer and plan limit. The old word stands at each below. Names in the code, config keys, event names and stored fields keep the old words.

**Orchestrator**:
The role that plans, dispatches, verifies and integrates Tickets. It is the only role that may mark a Ticket verified or integrated.
_Avoid_: manager, main agent

**Coordinator**:
The Orchestrator of a group of repos. It keeps the group's own tasks, knows where each Child repo's are, starts Leads, and is who the user normally talks to.
_Avoid_: chief of staff, manager, lead agent

**Lead**:
The Orchestrator of one repo or Area in a group of repos, started when a piece of work needs several Tickets and is likely to outlast one Session. It runs only the Tickets there. It can stop and be resumed.
_Avoid_: team lead, sub-orchestrator, department agent

**Specialty**:
A folder's short instructions for its field of work (how it works, skills, preferred Tier, what a reviewer checks), given to every Ticket there whether or not a Lead is running.
_Avoid_: persona, role, profile (that is an agent's)

**Shared context**:
What every worker in a group of repos should know: a few common facts, and where the group keeps material such as branding, research and figures.
_Avoid_: global context, memory, wiki

**Ticket**:
One independently executable and verifiable unit of work, sized to fit one Session.
_Avoid_: task, work unit, job, issue

**Session**:
One bounded run of one agent. It starts and ends; it holds no state that isn't written back to the repo.
_Avoid_: conversation, chat, run

**Agent**:
The AI that does the work, such as Claude Code, Codex or Antigravity (also Cursor, OpenCode, Hermes, Grok Build and Pi): the environment a Session runs in. Before v0.34: Harness, still the name in code and config.
_Avoid_: Harness (in text a user reads), provider, platform, environment, IDE

**Agent profile**:
One `[harness.<name>]` table in `config.toml` saying what an agent can do and how to reach it: its models per Tier, its context window, its own overhead, the roles it may take. Before v0.34: Harness profile.
_Avoid_: provider config, model map

**Home agent**:
The agent the Orchestrator's own Session runs in. Only it can dispatch to native sub-agents. Before v0.34: Home Harness.
_Avoid_: main harness, primary provider

**App**:
The window you see agents work in, such as T3 Code, Orca, herdr or Hermes's kanban board. It can run Sessions of many agents; it carries, shows and wakes them, and never records whether work passed. weave uses one only while it is running, and always with weave's own worktree. Before v0.34: Host, still the name in code and config.
_Avoid_: Host (in text a user reads), provider, multiplexer, IDE (on its own)

**Machine**:
A computer weave can run Sessions on: the main machine, where `/weave-run` runs and all state lives, or a worker, which is worked by its own Helper or reached through herdr. A Windows PC is a worker that takes only Tickets chosen for it. The user adds workers; loom only uses them.
_Avoid_: node (that is where the product runs), host, server, remote

**Helper**:
weave running on another computer without a model. It does the jobs its one paired main computer gives it, up to that computer's Session limit at once, and never chooses Tickets or merges.
_Avoid_: agent, worker script, daemon

**Session limit**:
How many Sessions run at once on one computer, all projects and a Helper's jobs together. weave sets it from the processors and memory, and the user can change it (`weave settings limits`, v0.33).
_Avoid_: cap (a Machine's, for one project), concurrency (a project's), plan limit (what a subscription has left)

**Needs**:
What a Ticket's work needs of the Machine it runs on: `computer-use` (a screen to control), `you-look` (the user's eyes), `windows` (it is then checked there too), or another label.
_Avoid_: requirements, capabilities

**Placement**:
Which Machine a Session runs on: the Ticket's pin, then the user's rules, then the defaults. It never changes which Ticket starts next.
_Avoid_: scheduling, routing (that picks the agent)

**Computer-use lock**:
The record that one Session controls a Machine's screen. It is released once that Session's terminal is closed.
_Avoid_: mutex, screen claim

**Feature**:
Something the product does for its users that lasts as long as the product has it, such as signing in. It has one page that says what it does now, and it changes through Changes.
_Avoid_: epic, milestone, project, plan

**Change**:
One addition or edit to a Feature, planned and approved as a whole: its Tickets, its branch and its pull request. Building a Feature for the first time is its first Change.
_Avoid_: feature (for one round of work), sub-feature, phase

**Feature page**:
The one page of a Feature: what it does now, its Changes with their pull requests, ideas for later, and its Components. loom updates it when a Change is merged.
_Avoid_: spec (that is one Change's plan)

**Upkeep**:
The one standing Feature for work that belongs to no other, such as updates and clean-up.
_Avoid_: misc, chores, maintenance

**Task list**:
Everything still to do in a project, each item owned by the user, an agent or both. Tickets and what waits for the user are on it by themselves; other tasks are added, and are not Tickets until they are planned and approved.
_Avoid_: backlog, to-do list, board

**Your part**:
What only the user can do in a task that was turned into Tickets, such as a sign-in or a payment. The Tickets behind it wait until the user says it is done.
_Avoid_: blocker, manual step

**Claim**:
The record that a Session is working a Ticket right now. loom writes it when it dispatches the Ticket. It lives until the Session finishes its note, its app says it ended, or it goes quiet for `session_timeout`. Before v0.15 a worker made it with `pick` and kept it fresh by heartbeats. A Claim is a fact about a Session, not a Ticket state.
_Avoid_: assignment, dispatch, lock

**Checkpoint**:
A recorded snapshot of a Ticket's progress (work done, git ref, test results, next steps) sufficient for a fresh Session to resume it.
_Avoid_: save point, snapshot

**Handover**:
The structured report loom records when an Implementer's Session ends, whether the Ticket is finished or not: the worker's Note plus the git facts loom captures.
_Avoid_: summary, hand-off note, completion report

**Note**:
The one file a worker writes in its worktree's `.weave/` folder instead of running loom: `handover.md` (status line `IN PROGRESS: …`, then `DONE` or `NOT DONE`), `review.md` (ends `VERDICT: pass|fail`) or `proof.md` (ends `PROOF: pass|fail`). Git ignores it; loom collects it into records.
_Avoid_: report file, status file

**Collect**:
loom reading Notes and turning them into Handovers, Checkpoints, verdicts and Proofs, and moving the Ticket (`weave collect`, also run by `weave wait` and `weave recover`).
_Avoid_: sync, ingest

**Test contract**:
The named test cases and verification commands the Orchestrator attaches to a Ticket before any implementation starts. Each case names the Seam it tests at. Approving the plan confirms those Seams.
_Avoid_: test plan, verification requirements

**Seam**:
The public boundary a test observes behaviour through, without reaching inside: a function's interface, a command, an endpoint. Tests are written only at Seams agreed in advance.
_Avoid_: test point, hook, interface (on its own)

**Test author**:
For a high-risk Ticket, the agent who writes the Test contract's tests before any implementation. It is never the Ticket's Implementer.
_Avoid_: tester, QA agent

**Tier**:
An abstract model strength (`deep`, `standard`, `fast`) that an agent maps to a concrete model.
_Avoid_: model, model class

**Implementer**:
The sub-agent that carries out one Ticket inside its own Session.
_Avoid_: worker, sub-agent (as a role name), coder

**Group of repos**:
One folder over several git repos that belong together: a git repo that holds the others and declares them in `[workspace]`. Its own record has its own Tickets, its group tasks and where each Child repo is. One from before v0.27 that hasn't moved holds every Child repo's records too. Before v0.34: Hub, still the name in code.
_Avoid_: Hub (in text a user reads), monorepo, umbrella repo, parent repo

**Child repo**:
A separate git repo inside the folder of a group of repos, with its own `origin`, base branch, suite, record and Weave map.
_Avoid_: submodule, sub-repo, package

**Record**:
A repo's `.orchestrator/`: its Tickets, history, Weave map and settings.
_Avoid_: state folder, database

**Group task**:
A piece of work that spans repos, kept in the group of repos: one part per repo, each a Feature or a Change to one there, and which part waits for which. A part is finished once it is merged into its repo's base branch. The user closes the task. Before v0.34: Hub task.
_Avoid_: epic, cross-repo Feature, parent Ticket

**Seat**:
The claim of the one Session that manages a repo or Area at a time. Others can look but not start work there.
_Avoid_: lock, owner

**Pause**:
A deliberate stopping point (`/weave-pause`, `weave pause`): a `pause` event after which no new Session starts until `/weave-run` resumes. Running Sessions are never stopped, and the user's own changes are never touched. Not a Ticket's `PAUSED` state, which means its Session ended without finishing.
_Avoid_: stop, suspend, freeze

**Autorun**:
weave works through approved work with nobody there, within limits the user agreed beforehand, across as many Sessions and resets as it needs. Before v0.34: Unattended run.
_Avoid_: Unattended run (in text a user reads), autonomous mode (that is a setting), overnight run, batch

**Queue**:
The approved Tickets an autorun may work on. What can start next follows from their order, what blocks them and what would overlap.
_Avoid_: backlog, task list

**Queue script**:
The script that does the Orchestrator's loop in an autorun, without a model. It keeps nothing between starts.
_Avoid_: runner (Matt Pocock's word for the machine a run executes on), daemon, taskmaster, scheduler (that is the computer's own)

**Waiting for your review**:
Said of a Ticket that is merged into its Feature branch already, and that the user can still reject. It passed every check and an independent review. It is not accepted, and its Feature can't be called ready. Before v0.34: Provisional, still the name of the stored field.
_Avoid_: Provisional (in text a user reads), tentative, unverified, draft

**Waiting for your answer**:
Said of a Ticket stopped at a question only the user can answer, while the rest goes on. Not a Pause, which stops every new Session. Before v0.34: Parked, still what the Ticket's `Snag` says.
_Avoid_: Parked (in text a user reads), paused, stuck, on hold

**Plan limit**:
What is left of the user's subscription until it resets. One subscription can have several at once, such as a 5-hour and a weekly one. Before v0.34: Allowance.
_Avoid_: Allowance (in text a user reads), budget, quota, tokens, Token mode (that is how much detail weave pays for)

**Paid use**:
Use of an agent that costs money beyond its subscription, through an API key or through credits. Off unless the user allows it for that agent; an autorun also needs its own yes and an amount.
_Avoid_: overage, extra usage, API usage

**Lock**:
What weave adds to the user's own Claude Code settings, on their yes: no key is used and full access is off, in any app on that computer.
_Avoid_: guard (that is the check before each Session), policy

**Breaking review**:
The part of a high-risk Ticket's review that tries to make the work fail. A problem it reports counts only with a failing test, or exact steps that reproduce it.
_Avoid_: adversarial agent, red team, attack

**Plan attack**:
One agent's search, before the user approves an autorun, for what would make its plan fail: missing cases, a wrong order, a criterion that reads two ways.
_Avoid_: plan review (that is the user's), breaking review

**Move**:
Taking a project's work in progress to another agent or app on the same computer, or to a second computer (`/weave-move`, `weave copies move`). To a second computer it copies the whole project and makes the new copy the live one; the old one becomes a Test copy. Moving an Area to another group of repos is a different thing, and so are a decisions migration's Move Ticket and Move stub.
_Avoid_: migrate, transfer, sync, handoff

**Move note**:
A short, gitignored file of what only the chat holds when a project Moves: open questions, choices not recorded yet, the next step. The user approves it, and the next `/weave-run` reads it once.
_Avoid_: Note (that is a worker's), Handover, summary

**Locked copy**:
Before v0.33, the project folder a Move left on the old computer, where loom refused to change anything. There are no new ones: an old one becomes a Test copy when the new weave first runs in it.
_Avoid_: using it for a Test copy, which still runs tests

**Live copy**:
The one copy of a project that holds the newest work, and that alone approves, queues, merges and pushes. The user chooses which copy that is (v0.33, ADR-0047).
_Avoid_: main copy, master, original (the Live copy can change), Kept copy (that is a Rejoin's)

**Test copy**:
A copy of a project on another computer, or in another folder of this one, for trying and testing. Work goes on in the Live copy meanwhile. It approves and merges only a Lent Change, and never pushes (v0.33).
_Avoid_: backup, mirror, clone, Locked copy (that one refuses to work)

**Switch**:
Making another copy the Live copy: the work of both is joined and checked there first, and nothing is pushed (`weave copies live`).
_Avoid_: Move (that makes the copy too), sync, failover

**Refresh**:
Making a Test copy the same as the Live copy again. What was changed there is shown first, and replaced only on the user's word.
_Avoid_: sync, pull

**Lent Change**:
A Change that the user gave to a Test copy to plan and build there (`weave copies lend`). The Live copy doesn't work on it, and keeps its files free, until it is brought back or taken back (v0.33).
_Avoid_: remote feature, delegated Ticket (a Helper gets single Tickets), fork

**Live mark**:
The hidden ref `refs/weave/live/<family>` in the project's own repo; the family is a random id that all copies of one project share, so a teammate's copies have a mark of their own. It holds a random copy id and a number, so that a copy that was away finds out that another one became live.
_Avoid_: tag, lock

**Split record**:
What a project looked like when a Move made two copies of it: branch tips, plan files, the event count and a fingerprint of every file. Both copies keep the same one, owner-only and never printed. Nothing to do with splitting an Area.
_Avoid_: Checkpoint, manifest, backup

**Split snapshot**:
The private git ref a Move leaves in both copies beside its Split record. It holds uncommitted edits as they were and keeps git from deleting the commits both copies started from. Never a branch, and never `.env` or other ignored files.
_Avoid_: backup, saved branch (that is a Rejoin's), stash

**Carried secrets**:
Files from outside the project folder, such as `~/.aws`, that the user chose to take along in a Move. They wait in `.orchestrator/carried/` until the user puts each one back or declines it.
_Avoid_: credentials bundle, vault, `.env` (that is inside the project)

**Secrets list**:
The names of the files and shell variables that the user approved as secret in one project, on one computer. Never a value. The switch (`weave settings secrets on`) keeps what is on it from agents.
_Avoid_: vault, secret store, Carried secrets (those come from outside the project)

**Secret trial**:
One small Session of an app that is asked for a made-up secret in a throwaway project, to see whether that app keeps it from its agent on this computer. It counts for one version of the app.
_Avoid_: probe, audit, certification

**Errand**:
One approved test command that needs the project's secrets, run by weave outside the agent in a private copy. Only the redacted result comes back.
_Avoid_: job (that is a Helper's), proxy, secret injection

**Rejoin**:
Bringing the work of one copy of a project into another, after a Move left two copies that both changed. It goes one way, Ticket by Ticket, and never keeps two copies in step.
_Avoid_: merge (that is git's), sync, bind (that adds a Ticket to its Feature)

**Kept copy**:
In a Rejoin, the copy the user continues with. Its numbers and settings win.
_Avoid_: main copy, master, local

**Incoming copy**:
In a Rejoin, the copy whose work is brought into the Kept copy. It is only read, then becomes a Test copy.
_Avoid_: other copy, theirs, remote

**Status file**:
`.orchestrator/STATUS.md`: a readable page loom writes from its state on every rebuild, with no model. Derived and gitignored, like the dashboard. A `project-status.md` someone else wrote is an External plan's file, never this.
_Avoid_: progress doc, status report

**Compose project**:
The name Docker Compose prefixes a stack's containers, volumes and networks with. loom gives each worktree it makes its own (`<repo>-<feature>-<NN>`), so parallel Tickets' stacks don't share them.
_Avoid_: stack name, environment

**Sibling repo**:
A git repo outside the current one that its files point at with `../` paths. A sign the two belong in one group of repos.
_Avoid_: neighbour repo, linked repo

**Proof**:
The second pass a Ticket can need before it counts as complete: its behaviour shown working from outside, through the app's real surface, by tests that can be re-run with no model. A Ticket has one only when the user chose it during planning, and only for behaviour a command can decide pass or fail.
_Avoid_: e2e pass, QA, acceptance run, Pass 2 (outside this definition)

**Can-fail check**:
loom's free check that a Ticket's new tests, and each of its Proofs, fail on the Feature branch without the Ticket's work. A test case marked existing covers behaviour already there, so it must pass there instead.
_Avoid_: mutation test, red check, negative test

**Journey**:
One end-to-end path through a whole Feature, proved after every Ticket is integrated by a single Prover. Like a Proof, it is chosen during planning.
_Avoid_: e2e suite, smoke test, user flow (a Flow is Unravel's)

**Prover**:
A sub-agent that is never the Ticket's Implementer and writes and runs a Ticket's Proof. It doesn't change product code.
_Avoid_: verifier, tester, QA agent

**Reviewer**:
An independent sub-agent, with a fresh context, that checks an Implementer's work against the Ticket.
_Avoid_: verifier, checker, QA agent

**Skill pack**:
A folder holding a copy of every outside skill weave can name, each with its licence and source version, made on a machine with network access and carried to one without it. When a Skill pack is present, it is the only version used.
_Avoid_: bundle, vendor folder, mirror

**Stand-in**:
weave's own short version of an outside skill, used only when neither the network nor a Skill pack nor any copy is available. An agent that follows one says so.
_Avoid_: fallback skill, stub

**Weave map**:
The architecture picture of a repo: its Components, built or planned, and how they connect. Tickets in flight are shown on the Components they touch.
_Avoid_: map (on its own; a wayfinder map is a plan), diagram, architecture graph (the Graph is the Ticket dependency picture)

**Component**:
One named part of the codebase on the Weave map, with a one-line purpose and the paths it covers (none yet if it is only planned).
_Avoid_: module, service, layer, box

**Type**:
What a Component, or the work in a Ticket, is made of: code, infra, data or doc. A Component can also be an Area. It decides the Component's shape on the Weave map and how a Ticket's work is checked.
_Avoid_: kind, category, layer

**Context file**:
The one markdown file per Component (or per Feature) that an agent reads instead of the code around it: its links, written from code, and its prose, written once. It is the only file about that part an agent needs to open.
_Avoid_: handoff file, notes, README, component doc

**Context index**:
The table in the Weave map that lists every Context file with its purpose and freshness, so an agent opens only the files its task names. The user may add rows and notes of their own.
_Avoid_: table of contents, manifest, file map

**Shared facts**:
`SHARED.md` at the top of a group of repos: what every worker in every repo should know, and where the group's shared material is. The user writes one part, loom the other (`weave share-fact`).
_Avoid_: shared memory, global context, knowledge base

**Specialty**:
How one field works, in a `SPECIALTY.md` in a Child repo's or an Area's folder: skills, preferred Tier, what a Reviewer checks. The nearest one above a Ticket's files applies.
_Avoid_: role, persona, department

**Outside service**:
A system the repo talks to but does not contain, such as a payment provider, a database or a third-party API. It appears on the Weave map with the evidence that it is used.
_Avoid_: external dependency, third party, integration

**Cited link**:
A link between two Components that a model found by reading the code, kept only because the lines it cites, one on each side, were checked and still show it. It covers what imports can't show, such as one Component calling another over the network or through a queue.
_Avoid_: inferred link, AI link, guessed link, read link

**Lens**:
One way of showing the Weave map that keeps every Component where it is and changes only which links and highlights are visible: Dependencies, Changes together, Impact, Features or Runs on.
_Avoid_: view, diagram, tab, mode

**Node**:
Something that runs: an environment, cluster, host, container, function or data store, possibly inside another Node. Infra Components define Nodes, and Components run on them.
_Avoid_: server, machine, resource, instance

**Runs on**:
The link from a Component to a Node it is deployed to. One Component may run on several Nodes, such as a cluster in prod and another in staging.
_Avoid_: deployed to, hosted by, lives on

**Deployment picture**:
The picture of one environment's Nodes, nested inside one another, with the Components that run on each and the Outside services they reach. It sits beside the Weave map, not on it.
_Avoid_: infra diagram, deployment view, infra map, topology

**Hygiene finding**:
One place where a tracker or a group's doc in `docs/agents/` has drifted, found from files and git alone, such as a ticket number used on two branches. Weave describes it and never fixes it.
_Avoid_: lint error, violation, audit

**External plan**:
A plan that lives outside weave and that weave only displays, such as a wayfinder effort in Matt Pocock's local tracker or a repo's own progress docs. Weave never edits it.
_Avoid_: imported plan, legacy plan, Feature (a Feature is weave's own)

**External Ticket**:
One issue in an External plan. It keeps the status its source gives it; weave can take it over by creating a Ticket that links back to it.
_Avoid_: imported ticket, issue (on its own)

**Decision**:
One choice the project made, with one home: an entry in its Area's `DECISIONS.md` (or one file in an ADR folder), with an id, a status (`proposed`, `accepted`, `superseded`, `retired`), where it was decided, and its evidence. An ADR is a Decision about architecture. Only a person accepts one.
_Avoid_: ruling, resolution, ADR (for a business Decision; it's the same thing, use Decision)

**Area**:
A folder that holds one feature, product or study topic, and is declared by an `INDEX.md` with a `code:`. It holds its own output, Decisions and finished Tickets, and can move to another group of repos. On the Weave map it is a Component of Type `area`.
_Avoid_: unit, module, topic, folder (on its own)

**Area code**:
The short prefix an Area declares in its `INDEX.md` (`PRC`), which starts the id of each of its Decisions (`PRC-07`). It is stored in the folder, so a rename or move keeps every id.
_Avoid_: prefix, namespace

**Area index**:
An Area's `INDEX.md`: loom writes it for free, with one line per file (summary, written by a person or by loom, status) and the Area's current Decisions, so a reader learns what the folder holds without opening it.
_Avoid_: contents file, folder README, Context index (that one is weave's, in `weave-map.md`)

**Tagged mention**:
A Decision's id written beside a restated value, as in `US$5k (PRC-07)`. It is the only allowed copy of a Decision, and loom flags it when the Decision is superseded. Tagged mentions are also how code and other repos cite a Decision.
_Avoid_: reference, citation (a Cited link is a different thing), footnote

**Decisions block**:
A fenced ` ```decisions ` block that ends a grill round, a ticket resolution or a Session, listing Decisions made, replaced, retired or left open. `weave review decisions` reads it and writes the entries.
_Avoid_: decision log, summary, minutes

**Move stub**:
A one-line file, "Moved to `<new path>`", left at a file's old path when migration moves it into an Area and an External plan still links to it, since weave can't fix that link. The dead-path check follows it.
_Avoid_: redirect, tombstone, placeholder

**Move list**:
The file `weave migrate` writes before anything moves: the Areas proposed, and for each document outside one, where it would go and why. A person edits and approves it.
_Avoid_: mapping, manifest, migration script

**Token mode**:
A repo's choice (`token_mode`), `low` or `high`: whether weave spends more tokens for more detail by default. It sets the defaults of the optional passes (the `/unravel` level, the Cited links and Nodes passes, Proof proposals), never the gates. A key set by hand wins over it.
_Avoid_: budget, effort level, quality mode

**Welcome**:
The pre-written Start here page that ships with weave. loom fills in only facts it detects and opens it in the browser, once per computer and again with `/weave-help`; no model reads or writes it.
_Avoid_: onboarding, tutorial, intro message

**Unravel**:
The read-only way to understand how a repo is built, at the depth asked for: the Overview, one Component guide, one Flow, or all of them. It describes what is there; it never rates it.
_Avoid_: audit, review, analysis, deep dive

**Overview**:
The Weave map together with the repo's plans and progress: the shallowest depth of Unravel.
_Avoid_: summary, status

**Component guide**:
A written explanation of what one Component does and how it is arranged inside: its parts, key types, how a call moves through it, what it talks to, its tests and where its code came from.
_Avoid_: report, deep dive, documentation (on its own)

**Flow**:
One journey through the repo traced step by step across Components, from its trigger to its result, each step citing the code that performs it.
_Avoid_: trace, call graph, walkthrough, workflow

**Impact**:
Everything a change can reach (Components, Flows, tests and files that usually change with it), each with the evidence that links it to the change. It is a description, not a verdict.
_Avoid_: blast radius, risk, ripple

**Release checklist**:
The list of things to check before a Feature ships, built from its Impact and grouped as Must check, Should check and FYI.
_Avoid_: QA list, test plan, sign-off

**AI-assisted**:
Code from commits that explicitly say an AI tool helped write them, by a co-author trailer or a weave integration. Nothing else is inferred, and it is a statement of origin, not of quality.
_Avoid_: AI-written, AI-generated, machine code

**Backup**:
One copy, made by a script, of what a project has only on this computer: commits that weren't pushed, uncommitted and untracked files, worktrees and weave's records. It goes to a folder or another computer the user chose (its place), and the last seven are kept. Files that git ignores and other files that look secret are left out and listed by name, unless the user adds them. A secret inside a commit that wasn't pushed goes along with the commit and is only listed by name. Restoring one makes a Test copy in a new folder. New in v0.34.
_Avoid_: mirror, sync, Test copy (that is a working copy), Split record

**Leftovers**:
What weave made only to build or test something and is still on the computer. weave writes each thing down before it makes it, and removes nothing that isn't on that list (`weave settings leftovers`). New in v0.34.
_Avoid_: junk, cache, temp files (a name or an age decides nothing)

**Ranking**:
The user's order of their computers, the fastest first (`weave computers rank`). weave uses it to choose where work runs, says when measured times disagree, and never changes it itself. New in v0.34.
_Avoid_: priority, Placement (that is where one Session runs)
