# weave

Weave is a persistent multi-agent development orchestrator, packaged as agent skills (`/weave`, `/weave-run`, `/unravel`) plus `loom`, a state engine written in Python using only the standard library. You give it an objective. It turns that into small Tickets that each fit in one session, and every Ticket has its tests defined before any code is written. Sub-agents carry out the Tickets in parallel git worktrees. Their work is verified independently, then merged into a feature branch. Everything is recorded in the repo, so any session in any harness can pick up where the last one stopped.

**Thanks** to Matt Pocock, whose skills weave's way of working is built on, and to Lauren Tan, Cursor and everyone else in the [Acknowledgements](#acknowledgements).

## Commands

| Command | What it does |
|---|---|
| `/weave <objective>` | Reads the repo's Weave map and existing plans, shows the dashboard, grills you on the objective, then writes a spec, Tickets and Test contracts, and asks for your approval |
| `/weave tasks` | Goes through your own and the shared tasks, and turns what an agent can do into Tickets (see One task list below) |
| `/weave-run` | Recovers interrupted work, asks you to approve plans, dispatches ready Tickets, verifies the work, and integrates it |
| `/unravel [<Component> \| flow "<journey>" \| all] [glance \| guide \| detail]` | Explains how the repo is built, read-only, at the depth you ask (see [Unravel](#unravel)). On a repo weave hasn't seen, it first offers one pass that maps the architecture and reads the existing plans |
| `/weave-pause ["reason"]` | Pauses the project: no new Sessions start, running ones finish and are listed, and your own uncommitted changes are listed and left alone. Where the Host can deliver a message it offers to ask running Sessions to commit and note now. `/weave-run` resumes, after free checks on what changed |
| `/weave-move [app \| computer[:folder] \| copy]` | Copies this project to another computer for tests, makes another copy the live one, lends a Change to a copy, or takes the work to another app (see [Moving](#moving)). What decides something you run yourself, in your own terminal |
| `/weave-help [topic]` | Opens the **Start here** page in your browser, at your Harness's section or a topic's (a Harness name, `modes`, `machines`, `rules`, `loop`, `pause`, `move`, `status`, `docker`, `repos`). The model never reads the page |

How you type them depends on the Harness: `/weave` in Claude Code, Hermes, Antigravity, Cursor and Grok Build; `/skill:weave` in Pi; `$weave` in Codex (type `$` to mention a skill); in OpenCode, mention the skill (`@weave`) or ask for it by name, since OpenCode has no slash command for a skill. Checked against each Harness's docs on 2026-12-18 (Cursor, Grok Build and Pi on 2026-12-22).

**First use (v0.19, ADR-0022).** The first `/weave` or `/unravel` on a computer opens the pre-written welcome page as the dashboard's Start here tab and prints three fixed lines. loom fills in what it detects (your Harnesses, Hosts, Machines, the token mode); no model writes or reads it. `~/.weave/welcomed` records that it was shown. Then a new repo gets one question, its token mode.

**Token mode (v0.19, ADR-0021).** Each repo has a `token_mode`: `low` (the default, weave as before) or `high`, which spends more tokens for more detail. It is asked on the repo's first `loom warp`. High sets other defaults: the Weave map is drawn at `full` detail (2–3× the mapping tokens), `/unravel` with no level gives a `guide`, the Cited links and Nodes passes run (printing their estimate), Proofs are proposed on every Size M Ticket, and `unravel.confirm_above` is 5× higher. Gates never change. `loom warp --token-mode low|high` switches it; a hub's mode covers its child repos; every row has its own key, and a key you set wins (see [Configuration](#configuration)).

`/weave-status` was retired in v0.5.0. Viewing moved to `/unravel` and acting to `/weave-run` (ADR-0008); the installer removes its old link.

**Pause, status and resume (v0.20, ADR-0024).** `/weave-pause` runs `loom tie`, which records a `pause` event (committed, so other computers see it). While paused, `loom shuttle` and every brief that would start a Session refuse; `wait`, `collect`, `inspect`, `bind` and `/unravel` still work, and no Session is ever stopped. `/weave-run` starts with `loom rethread --resume`: it ends the pause and prints one line per finding, for free: branches moved by someone other than loom, Sessions alive, stopped or gone, new uncommitted changes, Compose stacks that aren't running, and sign-in setting names the Deployment picture cites that aren't set (names only). `.orchestrator/STATUS.md`, rewritten whenever loom changes its state and gitignored, says what's paused, done, running, next and waiting, with the worktrees, their stacks and the gates.

**Docker stacks (v0.20, ADR-0025).** In a repo with a compose file, every worktree loom makes gets its own Compose project (`COMPOSE_PROJECT_NAME=<repo>-<feature>-<NN>`, `…-canfail` for the can-fail check, `<repo>-<feature>-integration` for `bind`'s suite), set for every command loom runs there and every Session it launches (briefs carry an `export` line, since some Hosts start agents from their own process). Tickets whose stacks publish the same host port run one after the other, unless the repo writes a port as `"${WEAVE_PORT_5432:-5432}:5432"`: loom then sets `WEAVE_PORT_<P>` to P + 100 × the worktree's slot (the first worktree keeps P), and outside weave the default applies. A port that would pass 65535 keeps its own number, and that Ticket waits. A fixed `container_name`, `external: true` volumes or networks and bind mounts outside the repo are warned about at planning, and Tickets using them run one at a time. `bind` runs `docker compose down` without `-v`, so volumes keep their data; `loom bind --remove-volumes <project>` removes one project's volumes after you say yes. `[runtime] isolate = false` switches it all off; with no `docker` command it is skipped.

**Several repos (v0.20, ADR-0026).** A project made of several repos lives in one parent folder, the hub (see [Workspace mode](#workspace-mode)). When a repo points at a sibling with `../` (compose build paths, `file:` dependencies, path dependencies in `pyproject.toml`, `go.mod` or `Cargo.toml`), `loom pattern` prints `siblings:` and `loom workspace plan [<repo>…] [--parent DIR]` prints the moves: each repo and its `<repo>.weave` worktree folder, `git worktree repair`, the `.gitignore` lines, the `[workspace]` table and each repo's own record. `--apply` runs it after your yes, refuses with uncommitted changes or a running Session, and never runs `git init`, creates a remote or pushes.

**Features and Changes (v0.32, ADR-0045).** A Feature is something your product does, and it lasts. Each addition or edit is a **Change**, with its own Tickets, branch and pull request.
- **Its page:** `loom motif` lists what your product does. `loom motif <feature>` shows one page: what it does now, its Changes and pull requests, and ideas for later. Ask `/weave` for something in an existing Feature and it plans a Change there. Work that belongs to no Feature goes in **Upkeep**. weave suggests which older Features belong together, and joins them only on your yes.
- **One Change at a time:** a repo builds one Change at a time, and its Tickets can still run side by side. Others can be built in Test copies meanwhile (see [Moving](#moving)). Different repos go on side by side. If you reject a Change, those that rest on it stop and weave asks you.
- **Add to a run:** `loom treadle --add <feature or Ticket>` shows what would join; `--yes` adds it.

**One task list (v0.32, ADR-0046).** `loom creel` shows everything still to do and whose it is: yours, an agent's or both. Tickets, reviews, Decisions, questions and finished Features are on it by themselves. Tell the agent to note anything else, or run `loom creel --add "Renew the domain"`. Only you close your own. `/weave tasks` goes through yours and the shared ones, and turns what an agent can do into Tickets. The tasks you add stay out of git unless you choose otherwise, and a Move takes them along.

**Other computers (v0.31, ADR-0043).** weave can spread approved Tickets over your computers: a Windows PC, a Mac, a Linux machine. This one plans, checks and merges; the others build. Setting it up takes a few minutes, and you do the parts that need a sign-in. See [Working on several computers](#working-on-several-computers).

With no other computer set up, none of this runs.

**Unattended runs (v0.29, ADR-0037 to ADR-0040).** When you approve a plan of two or more Tickets, `/weave` offers to work it with nobody there: now, or saved for the end of your subscription's week. "I'll run it myself" stays the default, and is `/weave-run` as always.
- **How it goes on:** a script, not a model, does the Orchestrator's loop. A timer of your system (launchd, Task Scheduler or systemd) starts it every 10 minutes while you are signed in, and whenever a Session ends. It collects, checks, merges into the Feature branch, and starts a new Session for each build and each review. After a usage limit it goes on by itself, also when the limit lifts early, such as after an upgrade. `loom treadle` says whether the timer really runs, and `loom treadle --timer` starts one that the system dropped. When only your answers are left, you are told once. It removes its timer at the end. Keep the computer awake, a laptop with its lid open. Where there is no such timer, your own scheduler runs `loom treadle --step`.
- **The plan is attacked first (v0.30):** before you say yes, one Session of another agent, from another Harness where one can take it, looks for what would make the run fail. You see what it found and that it cost one Session.
- **Your reviews come later:** work that passed every check and an independent review but needs you (`Risk: high`, a sign-off, a Decision) is merged as **Provisional**, and the rest goes on. A question only you can answer **Parks** its Ticket. One list in `STATUS.md`, printed first by your next `/weave-run`, says what waits. Reject a Ticket and a fix goes first; or take the whole approach out with `--undo`.
- **Never beyond your subscription:** `loom skein` shows what each one has left. Work goes to your own order of preference, then to the Allowance that would lapse first. Nothing is spent beyond it unless you allow it: see [What it may spend](#what-it-may-spend).
- **It shows in the app you started it from (v0.32):** T3 Code, Orca or herdr, on your other computers too. Started from Claude Code by itself, its Sessions are in `claude agents` on a Mac, and in the background elsewhere. `loom watch` shows one of this computer's live in a terminal. See [Unattended work in your app](#unattended-work-in-your-app).
- **Which Harnesses:** Claude Code, Codex and Antigravity; none was tested at a real limit. `--only codex` limits a run to one. Cursor and Grok Build aren't used, since weave can't check whether they would charge. Sessions work in the Harness's automatic mode, with its safety checks on, never with full access.
- **Pull requests:** in a repo on GitHub, each Ticket gets one into its Feature branch, and the finished Feature one into your base branch, which is yours to merge. Only you can let loom merge that one too, per repo, in your own terminal: `loom bind --base-merge on`.
- **A project with secret files waits for your switch (v0.33).** No run starts there until `loom selvage --on` hides them from agents. See [Secrets](#secrets).
- **One project at a time on a computer.** `loom treadle` shows the run and its rules, `loom treadle --stop` ends it, `/weave-pause` holds it.

**Breaking reviews (v0.30).** For a `Risk: high` Ticket, the Reviewer also tries to break the work, aiming at its acceptance criteria. Low and medium Tickets keep the usual review.
- **Shown, not claimed:** a problem counts only with a test that fails on the work, which loom runs on a separate copy with one of the commands you approved, or with exact steps. The builder adds that test before the fix, and loom checks that it did.
- **A pass that tried nothing isn't accepted.**
- **A fault outside the Ticket** doesn't block it. It becomes a suggested Ticket (`loom thread --suggested`), and nothing is built until you say yes.
- **Your own review of high-risk work stays.** `gates.breaking_review = false` switches breaking reviews and plan attacks off.

All six skills are user-invoked (`disable-model-invocation: true`). They cost no context until you type them.

One folder over several git repos? Make it a **hub** with `loom warp --repo NAME=FOLDER` (once per child repo). Weave then plans, maps and runs work across every child while the children keep no weave files. See [Workspace mode](#workspace-mode).

## Install

One command downloads only what your system needs (about 3 MB, no tests, docs or history) from the newest release.

**Mac, Linux or WSL**

```bash
curl -fsSL https://github.com/karthik-somu/weave/releases/latest/download/install.sh | bash
```

**Windows**, in PowerShell

```powershell
irm https://github.com/karthik-somu/weave/releases/latest/download/install.ps1 | iex
```

- **There is one copy,** in `~/.weave/app`. The skills folder of each Harness links to it: `~/.claude/skills` and `~/.agents/skills`, and `~/.hermes/skills` and `~/.gemini/config/skills` if they exist.
- **It installs nothing else.** It says if Python 3.11 or Git is missing, and how to get it. Without Python it installs nothing; without Git, weave is in place and works once Git is there.
- **Update** when you want to: run the same command again, or `loom update`. weave never looks for a new version by itself, and never changes while an Unattended run goes on.
- **Remove:** `loom uninstall` says what it would take away, the timer included, and `loom uninstall --go` does it. Your projects keep their `.orchestrator/` folders. (The installer prints both commands in full.)
- **Just `/unravel`,** to understand a repo you've been handed: add `-s -- --only unravel` after `bash`. On Windows, see the top of [`install.ps1`](install.ps1).

**To work on weave itself,** clone this repo and run `./install.sh` in it (Windows: `powershell -ExecutionPolicy Bypass -File install.ps1`). It links the skills to the clone, as before v0.30, and `git pull` updates it. To move from a clone to an installed copy, run the command above; the clone stays until you delete it.

`~/.agents/skills` is read by Codex, OpenCode, Gemini, Cursor, Grok Build and Pi, and by Antigravity in a workspace. Each skill ships `agents/openai.yaml` so Codex, which ignores `disable-model-invocation`, also keeps it out of context until you type it. Antigravity (and probably Gemini) has no such switch, so there the skill descriptions may cost a little context.

Requires git and Python 3.11+.

### Which systems

| | Mac | Windows 11 | Linux |
|---|---|---|---|
| Plan, build, review, merge, `/unravel`, dashboard | yes | yes | yes |
| Unattended runs, started by | launchd | Task Scheduler | a systemd user timer; without systemd, a command you schedule yourself |
| Notifications | yes | yes | no: `loom treadle` says how a run stands |
| `/weave-move` and Rejoin, to any of the three | yes | yes | yes |
| Computer use | yes | no: the Ticket waits for a Mac or you | no: the same |
| Docker test stacks | yes | untested | yes |
| It also needs | git, Python 3.11+ | [Git for Windows](https://git-scm.com/download/win), Python 3.11+ | git, Python 3.11+ |

- **Windows means Windows itself.** WSL counts as Linux, and it can stop when no terminal is open, which also stops an Unattended run.
- **Timers run only while you are signed in.** A locked screen is fine. The computer must stay awake.
- **Your project's commands run in `sh` on every system,** on Windows the one in Git for Windows, so a Verify command means the same everywhere.
- **Tried how far:** real agents on a Mac, on one Windows 11 PC and on Ubuntu inside WSL on that PC. The public install command was tried on Windows 11 and Ubuntu (WSL) in an empty home folder, without a GitHub sign-in. What was tried, and what wasn't: [v0.33](docs/proposals/v0-33-tested.md), [v0.32](docs/proposals/v0-32-tested.md) and [v0.31](docs/proposals/v0-31-tested.md).
- **One project folder belongs to one system.** `.orchestrator/` keeps full paths, so don't open a synced folder on another one; use `/weave-move`.

### Working on several computers

One computer is the **main** one: it holds the plan and the record, checks every result again and merges, one Ticket at a time. Any Mac, Windows PC or Linux machine can be the main computer, and any can work for it. There are two ways to reach another computer.

**1. With weave on it too: a Helper (v0.31, ADR-0043).** The other computer's own timer starts weave there every minute. It takes jobs from your main computer, as many at once as that computer's limit allows, starts each Session in **T3 Code, Orca or herdr**, brings in the newest work, runs the checks itself and sends the result back. No model decides any of that.

1. On both computers: install weave, git and a Harness such as Claude Code, and sign in to it.
2. On the main computer, in the project, in a terminal of your own: `loom frame pc --pair --through folder:/path/to/shared/folder`. `pc` is any name you like. It prints a pairing code once.
3. On the other computer, in a terminal: `loom heddle --join /path/to/that/folder --app t3` (or `orca`, or `herdr`), and type the code.
4. Back on the main computer: `loom frame pc` checks that it answers and which Harnesses it has. `loom frame pc --go` shows what would be copied there and which commands may run there, and asks you.

From then on `/weave-run` sends Tickets there by itself. (`loom` here is the command the installer prints in full.)

| Work travels through | Say | Good to know |
|---|---|---|
| A folder both computers see (a network share, or a synced one) | `folder:PATH` | Works for any project whose packed history is under about 65 MB. Nobody works inside the folder; it only holds signed, packed messages |
| The project's own GitHub repo | `github` | Private repos only: loom asks GitHub before every write, and refuses a public or internal one. Both computers need `gh` signed in. There, join with `github:owner/name`, and add more projects with `loom heddle --also github:owner/other` |
| herdr's own connection | `herdr` | The other computer is in `hc machine ls` here (`herdr:NAME` if it has another name there). There, join with `herdr` |

- **Whom it obeys:** only the computer that made the code. Every job is signed with it, so a job that someone else puts in the folder or repo is refused. Keep the code to yourself.
- **What it may run:** the project's checks and setup steps you said yes to, and the Verify and Proof lines of Tickets you approved. When the project's commands change, you are asked again.
- **What never leaves this computer:** `.env` files. A project that has one in git, or had one, isn't sent at all. Other files that look like keys are sent only if you say they are harmless. loom goes by file names here: a key written into your code goes along with it, as it would to GitHub. If the project needs a file that git ignores, put it in `~/.weave/keep/<project>/` on the other computer yourself; `loom heddle` there names the folder.
- **Unattended runs** use it too, in the app the run was started from, if that app is open there. Otherwise the Session works in the background, and loom says why. Paid use never goes to another computer.
- **Answer the first question there.** In herdr, and in Orca if it opens Claude Code in a terminal, Claude Code asks whether to trust the project's folder. Only you can answer, once for each project and computer. loom says that the Session is waiting, and gives it its work once you have.
- **Full access:** switch the lock on there too (`loom guard --on`, on that computer). It covers Claude Code only: for Codex and Antigravity, set the permission to Auto in T3 Code's and Orca's own settings. T3 Code gets no Session that would have full access. loom can't see Orca's setting.
- **If it goes offline,** it keeps its Ticket and the others go on. After two hours the Ticket is Parked. It goes on by itself when the computer is back. loom never starts it elsewhere unless you say so, since its Session may still be running.
- **Turn it off** on either computer: `loom heddle --off` there, or `loom frame pc --off` here. It starts nothing more and ends an unattended Session; one that is open in an app goes on there. Only that computer can turn it on again. `loom heddle --leave` ends the pairing.
- **Keep it awake and signed in,** with the app open. T3 Code and Orca can also be linked to each other in their own settings, if you want to watch from the main computer; weave doesn't need it.
- **It adds no usage:** two computers on one subscription finish sooner, but share its limits.

**How much runs at once on a computer (v0.33).** Every computer has a limit for Sessions, set from its processors and memory: one for every two processors and every 4 GB, six at most. `loom limits` shows it, and `loom limits --sessions 3` changes it on that computer. It counts all your projects there and what a Helper does, reviewers included. `run.concurrency` is still each project's own limit, and the lower one wins. Full test runs (`[verify] suite`) take turns on a computer, also between projects, so that one doesn't slow another until it fails.

**2. Without weave on it: through herdr alone (v0.21, ADR-0023).** Add the computer with `hc machine add <ssh target>`, then `loom frame <name>`. loom pushes the Ticket's branch to a bare clone there (`~/.weave/clones/`), starts the Harness in an `hc` terminal, and fetches the commits back. This is as before v0.31, and isn't used in an Unattended run.
- **What goes there:** the Ticket's, Feature's and base branches, and redacted copies of the weave files its brief names. No untracked project file goes unless you list it in that Machine's `copy`.
- **A Windows PC** needs herdr, [Git for Windows](https://git-scm.com/download/win) and a Harness; `loom frame` says what is missing and installs nothing.
- **A worker that drops off** shows as *unreachable*: its Session keeps running there, and only `run.session_timeout` pauses the Ticket.

**Both ways**
- **Where a Ticket runs:** its `**Machine:**` pin, then your `[placement]` rules, then the defaults. Implementers, Test authors and Reviewers go to a free computer, else here at once. Provers and `**Needs:** you-look` Tickets stay here.
- **A Windows PC gets only Tickets chosen for it:** by its name, by a `[placement]` rule that names it (`"workers"` means Macs and Linux), or by `**Needs:** windows`. A Ticket that needs Windows also has its checks run there. With a Helper, a separate Session reviews it there too, never the one that built it.
- **Computer use:** a `**Needs:** computer-use` Ticket goes only to a Mac you labelled `computer-use`, reached through herdr alone, with a Harness you gave `computer_use = true`, one Session per screen.

**What was tried,** with real agents on small throwaway projects ([details](docs/proposals/v0-31-tested.md)):

| Main computer | Worker | T3 Code | Orca | herdr |
|---|---|---|---|---|
| Mac | Windows 11 | works | works | works |
| Mac | Ubuntu in WSL 2 | works | starts, not tried to the end | works |
| Windows 11 | Mac | works | works | works |
| Ubuntu in WSL 2 | Windows 11 | works | not tried | not tried |

That table is v0.31's, for work you start yourself. With its settings as installed, Orca on Ubuntu starts Claude Code without permission checks, and Claude Code asks you once whether you accept that. Set Orca's agent permission to Auto, or use the lock.

T3 Code must be 0.1.18 or newer. For Orca, use a version from December 2026 or later; nothing older was tried with a Helper.

## How it works

- **Records**: everything lives in `.orchestrator/` inside the project. The ticket files and `events.jsonl` are the source of truth. `STATE.json` and `dashboard.html` are rebuilt from them by `loom` and are gitignored.
- **Outside skills**: `loom fibre <name>` fetches the current version of a skill weave follows, caches it for 24 hours, and the agent follows it inline. For workers, loom does this itself when it writes the brief, and the brief names each skill's file. A bare name comes from [mattpocock/skills](https://github.com/mattpocock/skills). `pstack:<name>`, `cursor-team-kit:<name>` and `cli-for-agent:<name>` come from those folders of [cursor/plugins](https://github.com/cursor/plugins). Planning uses `grill-with-docs`, `to-spec` and `to-tickets`. Implementation uses `tdd`, review uses `code-review`, and bugs go through `triage` and `diagnosing-bugs`. The Reviewer also follows `pstack:blast-radius` for `Risk: medium` and `high`, and `pstack:benchmark-checklist` when a criterion states a measured number. Its brief names them only then, so nothing else loads.
- **No network needed**: weave works where GitHub can't be reached (ADR-0002). On a machine with access, `loom fibre --pack DIR` copies every skill weave can name, each with its licence, into a **Skill pack**. Carry the folder over and set `[fibre] pack` in `.orchestrator/config.toml` (or `WEAVE_FIBRE_PACK`). While it's set, the pack always wins. Without a pack, fibre tries the network with a 3-second probe and stops trying for an hour after a failure. `[fibre] offline = true` (or `WEAVE_FIBRE_OFFLINE=1`) skips the network entirely. It then uses the cache, a locally installed copy, and finally weave's own short **stand-in** (`skills/weave/reference/fallback/`), which the agent declares. The Verification tab shows which source each Ticket's skills came from, with stand-ins in amber.
- **Proofs (optional)**: while planning, `/weave` lists the Tickets that could get a Proof, each with a token estimate, and asks you. A **Proof** shows the work running from outside, through the app's real surface (a command, an endpoint, a script that prints numbers), written by a **Prover** who didn't build it. Once written, loom re-runs Proofs for free: after rework, and on the whole Feature branch before it offers a PR. Numeric Proofs compare output with a committed reference within a stated tolerance (`loom compare`). Every new test, and every Proof, must also fail without the work, which loom checks for free (the **can-fail check**). See ADR-0010.
- **Many Harnesses at once (v0.13, ADR-0018)**: `config.toml` holds one **Harness profile** per Harness you have installed (Claude Code, Codex, OpenCode, Antigravity, Hermes and others): its models per tier, its context window, its own overhead, the roles it may take. loom fills the windows from published data with no model call: the window a local Ollama, LM Studio or llama.cpp server has actually loaded, then the Harness's own default, then [models.dev](https://models.dev), then OpenRouter, then a small snapshot shipped with weave. It never guesses. loom then picks a Harness for each Ticket by a fixed rule: it must offer the Ticket's tier and allow the role, and its window, minus its overhead and the brief's reading, must leave the room the Ticket's Size needs. Size **XS** lets a small local model take mechanical work. Reviewers and Provers go to a different Harness from the Implementer's where one fits. The plan shows every choice, and `**Harness:**` pins one.
- **Switching Harnesses**: `loom warp` writes a profile for every Harness it finds installed, and the plan lives in the repo, so you can stop in one Harness and run `/weave-run` in another with nothing to set up. loom detects the Harness and the Host each time it runs. A Harness you install later gets its profile on the next `loom warp` (`loom pattern` tells you) or `/weave-run`.
- **How Sessions start**: sub-agents of the Harness you're in when it has them; otherwise a running **Host** (T3 Code, Orca or herdr) starts a thread in the chosen Harness and model, in weave's own worktree, so you can watch it there. With the Orchestrator inside Orca, the Session is a supervised Orca orchestration worker (when Orca's experimental orchestration is on). With Hermes's gateway running, the Hermes Harness's Tickets can go to Hermes's kanban board. loom never starts a Host, and asks you once before setting Orca up (`loom host orca --allow`). Where you set `dispatch = "acp"`, weave's own small ACP client (`acp.py`, plain Python) runs the Session headless and logs every permission it approves. Otherwise `loom shuttle <ID>` prints a brief to paste into any Harness, and `dispatch = "vscode"` opens the worktree in VS Code with the brief in chat. loom installs nothing. `loom host` shows your Harnesses and Hosts.
- **What a worker does (v0.15, ADR-0019)**: nothing with loom. loom claims the Ticket when it dispatches it. The worker builds test-first, commits on its branch, and keeps one note file in its worktree, `.weave/handover.md` (git ignores it): its first line is `IN PROGRESS: …` while it works, then `DONE` or `NOT DONE`. Reviewers write `.weave/review.md` ending `VERDICT: pass|fail`, and Provers `.weave/proof.md` ending `PROOF: pass|fail`. `loom collect` (also run by `loom wait` and `loom rethread`) turns notes into Handovers, Checkpoints, verdicts and Proofs, moves the Ticket, and says what happened in a sentence. Every gate stays in loom: the machine checks, the can-fail check, the independent Reviewer, rework and integration. A Host's "done" only tells loom to look. `loom wait <ID>` watches the notes and asks each Host, read-only, whether its Session is still going. A Session that stops at its prompt without a final note (asking you something, perhaps) wakes you without being paused, and one that ends without a note is paused with what it left. `loom pattern`, `/unravel` and the dashboard's Agents tab show each Session's live status line. `loom bind` closes the Ticket's herdr terminals.
- **Weave map**: `.orchestrator/weave-map.md` describes the repo's architecture as Components (name, purpose, paths, built or planned) and the edges between them, plus a Mermaid diagram that renders on GitHub and in IDE previews. One sub-agent draws it, and it's committed, so later Sessions reuse it instead of re-reading the code. `loom` notices for free when new code falls outside it and offers a refresh.
- **Existing plans**: weave shows plans it didn't create, read-only, and never edits them (ADR-0007). Matt Pocock's local tracker (`.scratch/<effort>/map.md` and `issues/`) is parsed directly, for free. Free-form progress docs (handovers, session tables, roadmaps) are summarised once into `.orchestrator/PROGRESS.md`, with each milestone citing its source line. That summary is refreshed when those docs change. `/weave` can take over chosen issues as weave Tickets that link back to the original.
- **Plans on the Weave map**: `loom` links each plan item to the Components it touches, for free. It checks commits that name the item (`S10: …`, `Ticket 41: …`) and the files they changed, then file paths the item mentions, then Component names and their **Also called** terms. Components then take the colour of their most urgent work. Items that touch no code are listed as "not tied to code". `loom pattern` prints one summary line; `loom pattern --component "<name>"` lists one Component's work.
- **Dashboard**: `.orchestrator/dashboard.html` has Weave map, Roadmap, Board, Graph, Flows, Agents, Tasks and Verification tabs, and a Decisions tab when the repo has Areas. Existing plans appear on Roadmap, Board and Graph. On the Weave map, each Component lights up with the state of the Tickets working on it. The Graph highlights the critical path (the longest chain of unfinished Tickets) and marks the Tickets that can start now. It runs without a server. An open tab checks for changes every 30 seconds and shows a banner listing what moved. Click **Show** to apply it without losing your place. `/unravel` opens it for you (a link over SSH or headless) and won't pile up tabs.

- **Lenses (v0.10)**: the Weave map is drawn for people who don't read code, in Lenses on one layout, so nothing moves when you switch. **Dependencies** shows what uses what, including **Outside services** (Stripe, Postgres, an AI API) found from the SDKs a Component imports, the settings it reads and the addresses it calls. **Changes together** shows files that usually change in the same commit, from git history. **Impact** shows, for a Component you click, everything a change to it can reach, grouped Must / Should / FYI, each with the reason it's listed. **Features** (v0.32) lights up the Components of the Feature you pick and opens its page. Every view has a legend: shape says what a thing is, line style what a link is, colour only work in flight. Clicking a Component also shows which of its parts use which. All of it is computed by code, with no model, and drawn in the page by a bundled copy of Graphviz, so it works offline and nothing about your repo leaves the machine (ADR-0012). Links are found for Python, JS/TS (with tsconfig/jsconfig path aliases), Go, Kotlin/Java/Scala, Rust, C#, Ruby, PHP, Dart and C/C++, using dependency-cruiser for JS/TS when the repo has it installed. Swift files are not linked, since files in one Swift module use each other without import lines. Outside services are found in any source file and in npm, PyPI, Go, Gradle/Maven, Cargo, NuGet, Gem, Composer and pub manifests.
- **Cited links (v0.12)**: some links leave no import line, such as one Component calling another over HTTP or through a queue. weave reuses Component guides that already cite such calls, at no cost. For Components with no guide, it offers one `fast`-tier pass, showing the token cost first, that reads their code and proposes links. Each proposed link must cite a line in each Component that share the same route, topic or setting name, or one line that names the other Component. loom checks every cited line and keeps only the links that pass, in the Weave map's Edges table with their citations. They are drawn with a hollow arrowhead ("found by a model reading the code"), listed in Impact and Context files with their lines, and checked again on every `draft` and `mend`: when the lines move the line numbers are updated, and when the text is gone the link is marked stale and that Component is offered for reading again. Nothing is asked twice for code that hasn't changed (ADR-0017).
- **Impact and the Release checklist**: `loom unravel impact <Component|Decision id|file>` prints what a change reaches, as counts and names. When a Feature is done, `/weave-run` runs `loom checklist <slug>` on its real diff and puts the list in the PR description: which Components may be affected and why, which tests to run, which journeys to try (ADR-0013). It describes reach; it never says a change is safe.
- **Context files (v0.10)**: every Component gets one markdown file an agent reads instead of the code around it. loom writes its **Links** section from code (uses, used by, Outside services, changes together, tests) and keeps it fresh; the prose comes with `/unravel <Component> guide`. The Weave map's **Context index** lists every file, and the block in `AGENTS.md` tells any agent to read the map first and open only the files its task names (ADR-0014). You can add your own rows and "Load when" notes to the index; loom keeps them. In a project weave builds from scratch, each new Component gets its own folder with its Context file inside as `AGENTS.md`, which harnesses load on their own (ADR-0015). Each Feature's records (handovers, checkpoints, verification) live in its own folder.
- **Shared context (v0.26, ADR-0034)**: two short files you may add, named in the brief of every Implementer, Test author, Reviewer and Prover they apply to, whatever its Harness or Machine.
  - **`SHARED.md`**, at the top of a hub, at most 100 lines: facts every repo needs, and the paths of shared material such as branding or research. You write your part; the Orchestrator adds one fact at a time with `loom ply "<fact>"`, which notes who wrote it, never touches your part and refuses when the file is full. A repo's own rules win over it.
  - **`SPECIALTY.md`**, in a repo's or an Area's folder, at most 60 lines: how that field works, which skills to use, the preferred Tier, what a Reviewer checks. The nearest one above a Ticket's files applies. `/weave` drafts it and you approve it. A program repo doesn't need one: its `AGENTS.md` covers this.
  - A worker on another computer gets copies of both, and of the hub files its Ticket names. Without these files, briefs are as before.
- **CI/CD while planning**: in a repo without CI, `/weave` offers a final **Pipeline** Feature, built after the others: a GitHub Actions workflow that runs the suite and every Proof (`loom pipeline --template`). Your answer is recorded, so it asks once.
- **Areas and Decisions (v0.23, ADR-0028)**: a repo whose product is decisions (prices, policies, a study) gets one home for each. An **Area** is a folder whose `INDEX.md` declares a code, such as `code: PRC`. Its Decisions are entries in `DECISIONS.md` (or one file each in an `adr/` folder), and everything else cites them by id: `US$60/h (PRC-07)`.
  - **Start:** `loom draft --areas` proposes Areas, and `loom draft --areas pricing=PRC:product --approve` makes them.
  - **Checks:** `loom pattern` lists mentions of a Decision that was replaced, ids nobody defined, ids used twice, and pointers that don't match. `loom bind` sends a branch back when its new id is already taken, with a free number to use.
  - **Written for you:** `loom mend` keeps each Area's `INDEX.md`, a `CHANGELOG.md` of Decisions, and any region you mark in your own file: `<!-- weave:start areas -->` … `<!-- weave:end areas -->` (also `changelog`, and `decisions PRC`). Each marker goes on its own line. Nothing else in your files is touched.
  - **What cites it:** `loom unravel impact PRC-07` lists every file and Component, across a hub's repos. Areas are on the Weave map too, with an arrow from whatever cites them.
  - **Recording (v0.24, ADR-0029):** a planning round or a Ticket ends with a short ` ```decisions ` block. `loom weft` gives each Decision its id and writes it as `proposed`. Only you accept one: say yes, and `loom weft --accept PRC-08` marks it accepted and the one it replaces superseded. `loom weft` alone lists what waits for you, as do `STATUS.md` and the dashboard's Decisions tab. You can also edit `DECISIONS.md` yourself; loom checks it.
  - **Tickets without code:** a Ticket in a `product` or `study` Area is verified when the free checks pass on its branch and you have answered each Decision it proposed. When a Feature is done, its Tickets are filed in their Area's `tickets/` folder.
  - **Moving an existing repo:** `/weave migrate decisions` proposes Areas, lists where each file would go and why, and shows the cost. After you approve, the files move with their links fixed, and a one-line stub stays where an External plan still names the old path.
  - **New and growing projects (ADR-0030):** `/weave` proposes Areas when it plans a new project, and offers them when a document or folder has grown past the `[areas]` limits. A no is remembered until the size has doubled.
  - A repo with no such `INDEX.md` works as before.
- **Hygiene checks (v0.22, ADR-0027)**: `loom pattern` says where a tracker or a hub doc in `docs/agents/` has drifted: a ticket number used twice (also across branches), a ticket missing from its map or listed twice, a `Status:` weave doesn't know, a claim with no commit for a week, a path that doesn't exist. The checks use files and git only, with no model. Weave describes and never fixes: External plans stay read-only.
- **Worktree setup**: a new git worktree has no dependencies and no `.env`. If the repo has a `.worktreeinclude` or a `t3.json`, loom uses them to set up every worktree it makes. See [Worktree setup](#worktree-setup).
- **Secrets**: loom redacts secrets from what it records and prints. See [Secrets](#secrets).
- **Workspace mode**: a hub repo can hold weave's records for several child repos, which then keep no weave files. Each Ticket names the one repo it changes. Its worktree, branch, verification, merge and PR all happen in that repo (ADR-0011). See [Workspace mode](#workspace-mode).

`python3 skills/weave/scripts/loom.py help` lists the `loom` verbs, with the plain meaning of each.

### Worktree setup

Harnesses set up only the worktrees they make themselves, so loom reads the same files and does it for its own (ADR-0016):

- **`.worktreeinclude`** (Claude Code, Codex): gitignore-style patterns. loom copies the files that match *and* are gitignored from the repo's main checkout. It never overwrites a file and skips symlinks.
- **`t3.json`** (T3 Code): loom runs each entry in `scripts` with `"runOnWorktreeCreate": true`, in order, from the worktree's root, and waits for it. Other scripts are ignored.

```json
{ "scripts": [{ "name": "Setup", "command": "pnpm install --frozen-lockfile", "runOnWorktreeCreate": true }] }
```

- **Commit both files on the base branch.** loom reads that version only, so a Ticket can't change what runs on your machine. The commands still read the Ticket's own files, such as `package.json`.
- **A failure stops the command** and names what failed. Fix it and run the same command again. During the can-fail check, a setup failure is an error, so tests that fail only because dependencies are missing no longer count as a pass.
- **Nothing it makes may show up in git.** Gitignore generated files, and have install commands leave lockfiles alone.
- **It runs once per worktree.** If a Ticket adds a dependency, put the install command in its Verify list and in the suite.
- In a workspace, each child repo uses its own two files. A repo with neither works as before.

### Moving

**Another app on this computer.** The plan and the records are in the repo, so nothing is copied. `/weave-move` writes a **Move note** of at most 40 lines (open questions, choices not recorded yet, the next step), shows it to you, and the next `/weave-run` reads it once. git ignores it.

**Another computer: one Live copy, and Test copies (v0.33, ADR-0047).** A project has one **Live copy**. It holds the newest work, and only it approves, queues, merges and pushes. Every other copy is a **Test copy**. `/weave-move mini` asks which of these you want:

| You want to | What happens |
|---|---|
| **Test there, and go on here** | weave makes a Test copy. What git ignores, such as `.env`, stays behind and is listed by name. You can approve single files |
| **Go on there** | The work of both copies is joined there and every file is checked. Then that copy becomes the live one, and this one a Test copy. weave says when the old copy is safe to delete |
| **Build one Change there** | You **lend** a Change. That copy may plan, approve and build it, and nothing else, also while this computer is off. It comes back tested, and you merge it here |

- **What a Test copy refuses:** approving, queueing, merging and pushing. An ordinary `git push` fails there too, also from an app. Pushing to an address typed by hand still works, so this stops a slip, not a person who means it.
- **Agents stay out of a Test copy that holds secrets.** They work freely in one without.
- **Run the tests there from here:** `loom spool --run NAME`. In a copy with secrets only the commands you approved run, and what they print comes back without the values.
- **Every copy holds a note,** `.orchestrator/COPY.md`, that tells a Session which kind it is in. git ignores it.
- **Refresh:** weave says how old each copy is when you pause and when a run ends. `loom spool --auto on` refreshes this project's copies then. It never replaces something you changed there without asking.
- **Keep the Live copy on the computer you mainly use,** so that it is never out of reach. If it is lost, `loom spool --live --lost` makes a Test copy the live one, after telling you how old it is. When the other computer comes back, its copy becomes a Test copy, and `loom spool --bring NAME` brings in what was only there.
- **A hidden mark in the repo** (`refs/weave/live/…`) holds random ids and a number, so that a copy which was away notices before its next push that another one is live. A private repo gets it by itself. For any other, weave asks first.
- **Several copies** can be on one computer, each with its own Docker setup: `--to here:FOLDER`. Put them in different parent folders.

`loom spool --copies` lists them all. The commands that decide something, such as a switch, are yours to run in your own terminal, so no model reads a secret on the way.

**Lending Changes.** `loom lend auth --to mini` lends a planned Change, and `loom lend --idea pay --areas "Shop" --to mini` one that will be planned there. `loom lend --suggest` says which Changes can be built at the same time and which computer suits each, from the files they share, what they need and how free each computer is; `--yes` lends them all. The Live copy leaves it alone and keeps its files free, so the two never touch the same file. A Ticket there that needs another file waits, and weave adds the file if it is free when the two next meet. `loom lend` shows the progress, `--back` joins finished ones one after the other and runs your full tests on each, and `--take` ends a loan early. What turns up later is kept on a branch of its own. Several Sessions at once use up a plan's limits faster, so this suits people with high ones.

**A Move, when there is no copy there yet.** `/weave-move mini` shows a free plan and gives you one command to run. It pauses weave, copies the project folder and its worktrees over your own `ssh`, `.env` files included, checks every file by hash and every repo with git, and only then makes the new copy the live one. If it breaks off, this copy stays live and running it again carries on.

- **The other computer needs** Remote Login (SSH), git, Python 3.11+ and the same weave version. Any two of Mac, Windows and Linux work (ADR-0041); Windows needs its OpenSSH server.
- **Skipped:** `node_modules`, virtualenvs and caches that git ignores. The command lists what to install again.
- **Between two different systems** (a Mac and a PC, say), installed packages, Docker volumes and links that Windows can't hold stay behind too. The command lists them, and runs the project's setup steps on the new computer as it ends.
- **Only if you ask:** Docker volumes (`--volumes`, with the stack stopped), and files outside the project such as `~/.aws` (`--also PATH`). Those wait in one private folder on the new computer until you run `loom spool --unpack` there; no Session starts before each has an answer.
- **If the project is already there:** `--set-aside` renames that copy with today's date, and `--in-place` updates it and keeps a dated copy of everything it replaces.
- **Kept in both copies, never printed:** `.orchestrator/moves/` (what the project looked like, with a fingerprint of every file) and a private git ref with your uncommitted edits, so that two copies can be joined later. `git push --mirror` would send that ref, so loom asks first when a repo has a mirror remote.
- **Copies from before v0.33:** a locked one becomes a Test copy by itself. If you had unlocked one and worked in both, `loom spool --live` asks once which is live.

**How two copies are joined (v0.28, ADR-0032).** A switch and `--bring` build the joined copy in a folder of its own, run your suite on it, and only then put it in place.

- **By itself:** finished Tickets are replayed one at a time in the order they were finished, along with your own commits and unfinished Tickets with their worktrees. Work that is on GitHub already is taken as it is. Nothing is pushed.
- **You choose, in your terminal,** where both copies changed the same Ticket, spec, Decision or `.env` setting. Only setting names are shown, never values. Two things that got the same number both stay: the incoming one gets the next free number, after you see the list.
- **What doesn't fit** goes to `REWORK` with a note, and so do the Tickets that build on it. The rest still arrives.
- **Before a `--bring`,** type `/weave-pause`. Joining needs free disk space for about two more copies of the project.
- **Afterwards,** your copy as it was stays beside the joined one under a dated name, and `loom spool --undo-rejoin` goes back to it after a `--bring`. loom says what exists only in the other copy. What wasn't used of its commits and edits is on `weave-saved/…` branches.
- **Not joined:** databases, submodules, and files git ignores that aren't settings. Those are listed by name, and then weave doesn't call the old copy safe to delete.

### Secrets

Without the switch below, an agent can read your secrets: it can open the main checkout's `.env` by its path, and its commands inherit your shell's variables.

**Hide them (v0.33, ADR-0016).** In your own terminal, in the project:

```bash
loom selvage              # what agents can read here, and which apps are held
loom selvage --on         # shows the list and every change; add --yes to do it
loom selvage --try --yes  # asks each app for a made-up secret
```

- **The list** has the names of `.env` files, key files and secret-looking shell variables. You approve it, and `--leave NAME` and `--also NAME` change it. weave stores no value. Example files such as `.env.example` stay readable. A file that git holds can't be hidden, and weave says so. When a new secret file appears, weave asks again.
- **What it changes.** For **Claude Code**, `.claude/settings.local.json` in this project only. For **Antigravity**, its one settings file for the whole computer, where weave adds only rules for this project's own files. For **Codex**, nothing on disk. weave also stops copying secret files into the agents' worktrees. `loom selvage --off` puts everything back as it was.
- **It is set on each computer.** A Move or a switch of the Live copy leaves these settings behind, so run `loom selvage --on` in the new Live copy too. If it was on there before, weave puts it back by itself. A Test copy without secret files needs nothing.
- **An app is trusted only after a trial** on that computer, with a made-up secret in a throwaway project. After an app is updated it has to pass again.
- **Changed in v0.33: unattended runs stop in projects with secret files** until you switch the blocking on. Such runs worked before. weave now refuses to start one, says why, and shows the command: `loom selvage --on --yes`, then `loom selvage --try --yes`. A run that is already going starts no new Session there. An app that didn't pass its trial isn't used either. When you are there, weave only warns and you decide. A project without secret files isn't affected; example files don't count, and `--leave NAME` takes out a file that holds no secret.

**Tests that need a secret still run.** The commands you approve (weave suggests the project's `suite` and the checks of its open Tickets; `loom selvage --approve` brings the list up to date) are run by a small program that your computer's timer starts outside every agent. It works in a private copy, removes it afterwards, and gives back the result with the secrets taken out. When an agent asks, it can take up to a minute to begin. Each command has to stand on its own: it gets a fresh copy with your worktree setup, but nothing that an earlier command left behind. Outside an agent, weave runs no other check of such a project, and a run with nobody there doesn't start while one of its checks isn't approved.

**Where it was tried** (2026-12-31; Claude Code 2.1.358, Codex 0.180.0, Antigravity 1.6.7), for Sessions that weave starts with nobody there:

| | Mac | Ubuntu in WSL | Windows itself |
|---|---|---|---|
| Claude Code | stayed hidden, also in Sessions you open yourself | the same | can't: it has no sandbox there. Use WSL |
| Codex | stayed hidden | not tried: it wasn't installed | not trusted: it refuses to start with these rules until an administrator sets up its "elevated" sandbox |
| Antigravity | files stayed hidden, variables didn't | the same | the same |
| OpenCode, Cursor and others | can't | can't | can't |

What it **doesn't** cover, whatever the switch says:

- **An approved test can give a secret away.** An agent may have written it, or changed a file that it or your worktree setup loads, and all of that runs with your own rights, whatever the command looks like. It could send the value somewhere, or print it in a changed form. Use test keys, never production ones.
- **Codex and Antigravity Sessions you open yourself.** Codex is held only where weave starts it in the background; `loom selvage --print codex` prints a profile you can add. Antigravity's Auto can run a command outside its sandbox, and its desktop app has rules of its own.
- **Agents that work in another project.** Those that weave starts unattended are kept from the secrets of every project whose switch is on, but only when the switch is on where they work too. One that you open elsewhere can read this project's files by their path (in Antigravity its file tools can't).
- **Hooks, MCP servers and plugins** that you added to an app run outside its sandbox. So do commands you type with `!`.
- **T3 Code's threads and Claude Code's background sessions** weren't tried, so in such a project weave runs unattended Sessions in the background instead. Those in Orca weren't tried either.
- **A git repo inside a worktree, and submodules.** weave stops there with a message, since git would follow settings that an agent can write. weave also switches git's hooks off for its own git commands in such a project.
- **A secret file made while a Session is open** may be readable in it, on Linux above all.
- **The makers' own word:** Anthropic says its sandbox isn't a security boundary.

It has a cost. Claude Code's commands run in its sandbox, so they can't reach Docker, a database on this computer, an app's socket or `git push` over ssh. Run those yourself, or approve the test that needs them.

- **Records.** Before writing to `.orchestrator/` or printing, loom replaces secrets in command output, notes and dashboard data with `[redacted: NAME]`. It knows the values in the repo's `.env` files and in secret-named shell variables, plus common shapes: private keys, cloud and GitHub tokens, `API_KEY=...`. Short or common values (`true`, `3000`, `localhost`) are left alone. A secret printed in another form gets through (results of approved tests are also checked for base64 and hex). So does one an agent writes into its own files.
- **Environment.** `run.env = "minimal"` gives the commands loom runs only basics such as `PATH` and `HOME`, plus the names in `run.env_allow`. It doesn't change what agents see in their own shells.
- **Without the switch,** list only development or dummy values in `.worktreeinclude`: every agent in a worktree can read what it copies. `loom selvage --write` still saves settings for Claude Code that nothing uses until you start it with `claude --settings <that file>`.

### What it may spend

**Nothing beyond your subscriptions, by default (v0.32, ADR-0044).** A forgotten API key, or credits switched on in an account, can turn subscription work into paid work. weave guards against that in two places:

- **Before each Session** it checks for keys, for paid credits and for a project that puts a key back. Where a Harness might charge, no Session starts, and loom names the cause. A Harness that weave can't check isn't used unattended.
- **The lock** goes into your own Claude Code settings: `loom guard --on` shows the change, and `--on --yes` makes it after a backup; `--off` takes it off again. It blanks what makes Claude Code bill an account (keys, and the switches to Amazon, Google and Microsoft) and turns full access off, so Sessions work in Auto. It holds in every app on that computer. You also can't choose full access by hand until you take it off.

**If you want to pay for more:** allow it for one Harness on one computer with `loom guard --paid claude-code`, or ask the agent you are talking to. An agent that works on a Ticket can't do it, nor can an Unattended run; `--unpaid` ends it. In a run, and in terminals that weave opens, the subscription goes first. Anywhere else, Claude Code uses a key it finds before the subscription. An Unattended run needs its own yes and an amount too: `loom treadle --start now --spend 5` stops at $5. Also set a limit with the provider, since only that one holds outside weave. In a run, paid use works for Claude Code only, on the main computer. **It was tested with stand-ins only, never with real money.**

`loom guard` says how each Harness stands. No key is ever written to weave's files or logs.

### Unattended work in your app

An Unattended run stays in the app you start it from: each Session is a thread in **T3 Code**, or a terminal in **Orca** or **herdr**. Your other computers use the same app.

- **T3 Code and Orca need the lock.** T3 Code also needs its default permission set to **Auto** in its settings, once on each computer. `loom treadle --start` says what is missing.
- **When the app isn't open there,** work goes on in the background, and loom says so. New Sessions are back in the app once it is open. weave never opens an app or picks another.
- **Codex builds run in the background beside T3 Code,** because T3 Code can't give Codex the one extra folder it needs to commit. Its reviews show there.
- **Antigravity** works in T3 Code with the models that T3 Code offers for it. Its Auto keeps commands in a sandbox rather than judging each one.
- **A permission question** is never answered by weave. The Ticket is Parked, the rest goes on, and the question is on your list.
- **Claude Code without an app:** Sessions are its own background sessions, in `claude agents`, once you have trusted the project's folder. That was tried on a Mac only, so on Windows and Linux they run in the background.
- **To watch any Session:** `loom watch [Ticket]`; on another computer, `loom heddle --watch`.

### Workspace mode

Use it when one folder holds several separate git repos (each with its own `origin`). The folder itself must be a git repo with at least one commit: it is the **Hub**. Each child repo must be a folder inside it, and the Hub can gitignore them.

```bash
cd ~/work/acme                                   # the Hub: a git repo with the children inside it
python3 <weave>/skills/weave/scripts/loom.py warp --repo plan=acme-plan --repo infra=acme-infra
```

**Each repo keeps its own record (v0.27, ADR-0035).** `warp` gives every child its own `.orchestrator/`, with its own Tickets and Weave map. You can open a session in `acme-infra`, run `/weave` and `/weave-run` there, and nothing outside it is touched. The Hub keeps its own Tickets, and reads the others' status when you ask or when its dashboard is written.

- **Work across repos.** Plan one Feature in each repo, then tie them together in the Hub: `loom braid launch --part infra=edge --part plan=words --after plan=infra`. loom won't start `plan`'s part, from anywhere, until `infra`'s is merged into its base branch (squashed and rebased merges count). You close the task when every part is merged and its `--check` commands pass.
- **One session manages a repo or Area at a time.** A second one can look, but not start work, and is told who has it. It can take over when the first has stopped.
- **Leads for larger work (ADR-0036).** You mainly talk to the session in the Hub, the **Coordinator**. When work in one repo or Area takes several Tickets and more than one session, it proposes a **Lead**: a session of its own that plans, dispatches and checks that work, which you can open and talk to. The plan shows the estimated cost first. On your yes, `loom lead infra --start` opens it in a running Host (T3 Code, Orca or herdr), or prints the command for you to run. A Lead works only in its place and never approves its own plan: you do, with the Coordinator or in your own terminal. A Ticket it adds to an approved Feature, or an approved Ticket whose title, files or acceptance criteria it changes, waits for a new yes, while the others go on. At most 2 run at once. `[leads] enabled = false` in the Hub turns them off.
- **Records are committed** with each repo. For a public or shared repo, or one loom can't check with `gh`, it asks first: `--records infra=commit` or `--records infra=private`. A private record stays on this computer, and no tracked file mentions weave.
- **Settings.** The Hub's config is the default and a child's own keys win, except the limits on Sessions (`run.concurrency`, a Machine's `cap`), which are the Hub's and count every repo together. A child cloned without its Hub works on its own with weave's defaults.
- **Maps.** Each repo has its own Weave map. The Hub's is an overview with one box per repo.
- **Pause and move.** `/weave-pause` in the Hub covers every repo, and in a child only that one. `/weave-move` takes the whole Hub.

**A Hub from before v0.27** keeps every repo's records in the Hub, and goes on working as it did. To move it, run `loom workspace records` in the Hub: it prints what goes where and changes nothing. With `--apply` it gives each repo its own record and turns a Feature that spans repos into one Feature per repo plus a Hub task. It refuses while a Session is running. If it breaks off, run it again. The records as they were stay in `.orchestrator/before-records/`, which git ignores, and nothing is committed for you.

<details>
<summary>How a Hub that hasn't moved works</summary>

- **Paths are hub-relative.** A child's file is `acme-infra/stacks/edge/compose.yml`. The Weave map, `loom draft --outline`, `mend`, plan-item linking (commits are read from each repo's own history), `/unravel` and the dashboard all use these paths. A stamp records one commit per repo (`hub@1a2b3c4+plan@5d6e7f8+infra@9a0b1c2`), so drift is checked per repo.
- **Tickets name their repo.** `**Repo:** infra` (or `hub` for the hub's own files) is required, and every Owns path must sit under that repo's folder. `loom thread` rejects a Ticket whose Owns spans two repos. A Feature can span repos: each repo it touches gets its own `weave/<slug>` branch, made from that repo's own base branch.
- **Work happens in the child.** The worktree is `<child>/../<child>.weave/<feature>-<NN>`. Verify, the can-fail check and Proofs run there. `loom bind` merges into the child's feature branch and runs the child's `suite`. When a Feature is done, `loom pattern` lists one PR per repo, each with that repo's `origin` and base branch. Briefs carry `WEAVE_ROOT=<hub>` and tell the agent that the child's own `CLAUDE.md` or `AGENTS.md` rules apply. Run inside a child, `loom` also finds its hub on its own.

**Moving a repo you warped on its own into a hub.** Declare it with `loom warp --repo`, then run `loom adopt <name>`. This copies the child's `.orchestrator/` into the hub. Features get `**Repo:**` and prefixed Owns. The Weave map's Component paths, PROGRESS sources and guide cites gain the child's folder (merged into the hub's map if it already has one), and the child's events are appended. Feature branches and worktrees stay where they are. Then run `loom draft`, `loom draft --progress` and `loom unravel stale` in the hub to re-check and re-stamp what was copied. `loom adopt <name> --clean` also removes the child's `.orchestrator/`, its weave block and "Agent skills" section, and the `docs/agents/` files weave wrote. These are ordinary uncommitted changes: commit them in the child through its usual branch-and-PR flow. Loom never commits in a child.

</details>

## Unravel

`/unravel` explains how a repo is built, for a repo you've been handed or a handover between human-written and AI-written code. It describes; it doesn't audit. It never rates the code, never edits it and never commits. It writes only inside `.orchestrator/`.

| Request | What you get | Cost |
|---|---|---|
| `/unravel` | The Overview: the Weave map, existing plans and progress on the dashboard | Free after the first pass |
| `/unravel <Component>` (`glance`) | loom's facts: parts, largest files, declarations, entry points, dependencies, tests, history, AI-assisted share | **Free** |
| `/unravel <Component> guide` | A Component guide (`.orchestrator/unravel/<component>.md`): purpose, parts and their diagram, how a call moves through it, key types, what it talks to, tests | ~60–150k tokens (measured: 82k for a 957-line Component) |
| `/unravel <Component> detail` | The guide plus key files and the Component's internal Flows | ~1.5–2× guide |
| `/unravel flow "<journey>"` | One journey traced step by step across Components, with a sequence diagram (`.orchestrator/unravel/flows/`) | ~90k (measured: 89k for a 22-step Flow) |
| `/unravel all` | `glance` for every Component | **Free** |
| `/unravel all guide` or `all detail` | Every Component guide plus 3–5 Flows you confirm. Always shows its estimate and asks first | Sum of the above |

- **Estimates.** These are plain arithmetic on line counts (`loom unravel estimate`), not a model call. They're calibrated on trials, where about 55k of each guide or Flow was the sub-agent's fixed context rather than reading code. A single guide or Flow asks first only above `unravel.confirm_above`.
- **On the dashboard.** Click a Component on the Weave map to open its panel: the guide, or the glance facts when there's no guide. The Flows tab draws each Flow as a sequence diagram.
- **Staleness and refresh.** Guides and Flows are stamped with the commit they were written at. When files they cover change, the dashboard and `loom unravel stale` name exactly which files. `/unravel` then runs `loom mend`, which refreshes with code alone:
  - it extends a Component to a new folder beside it, or adds a Component for a new top-level folder;
  - it marks planned Components built, drops deleted paths and adds edges the imports show;
  - it follows progress checkboxes;
  - it re-finds cited lines that only moved.

  Anything it can't decide is listed, and a model pass is offered for just those items.
- **AI-assisted** means code added by commits that say so explicitly, through a `Co-Authored-By:` trailer naming an AI tool or a weave integration commit. AI help that a commit doesn't mention can't be seen. Add your own conventions with `unravel.ai_patterns`.
- **Briefs.** Weave's Implementer briefs list the guides for the Components a Ticket touches, so agents read a page instead of re-exploring the code.

## Token cost

Weave tries to keep model context small. Recurring work is done by `loom`, which costs no tokens: status, drift checks, dashboard updates, validation. The model is only needed where judgement is.

| Step | Rough cost | How often |
|---|---|---|
| Typing a skill | Size of that one `SKILL.md` (~1k tokens); nothing until then | Each use |
| First pass (Weave map + progress digest), `standard` detail | One sub-agent pass at the `standard` tier, typically ~20–60k tokens, up to ~1.5× that on doc-heavy repos | Once per repo |
| First pass, `full` detail | Roughly 2–3× `standard` | Once per repo |
| Refreshing the Weave map, progress digest, guides and Flows | **Free** (`loom mend`, code only). A `fast`-tier model pass (~65–90k tokens) runs only when you accept it, and only for what code can't settle: describing new Components, prose that changed, guide steps whose lines changed | When code or docs change |
| Linking plan items to Components | None: `loom` matches commits, paths and names | Always |
| Matt Pocock tracker issues | None: `loom` parses them | Always |
| Reading the Weave map and digest | About one line per Component or milestone | Each plan |
| Dashboard | None: loom writes it and the model never reads it | Always |
| Can-fail check, Proof re-runs, Feature re-run | None: `loom` runs the commands | Every verification |
| An Unattended run's own steps | None, except one short question to a small model when a failed check has to become rework notes. Builds and reviews cost what they do in `/weave-run`, without an Orchestrator Session | While a run goes on |
| A Proof | One Prover Session at `standard`, about 40k tokens for Size S and 80k for M; a Feature journey about 100k | Only for Tickets you said yes to |
| Formal verification | About 120–200k per Ticket | Only with `proof.formal = "ask"` and your yes |

`/unravel` asks before the first pass, because that is the one step with a noticeable cost. Guides and Flows cost tokens only when you ask for them by level. Figures are estimates; they vary with the repo and the model.

## Configuration

`loom warp` writes `.orchestrator/config.toml`, and `loom` re-reads it on every command. Missing keys use the defaults below.

| Key | Default | What it does |
|---|---|---|
| `autonomy` | `"supervised"` | `"autonomous"` skips the plan-approval and scope-change gates |
| `runtime.isolate` | `true` | One Compose project per worktree, the host-port and warning rules, and `compose down` at `bind` (v0.20). `false`: stacks as before v0.20 |
| `token_mode` | `"low"` (asked on a repo's first `warp`) | `"high"` spends more tokens for more detail: it changes the defaults of the six keys marked *mode* below; gates are the same. Repos set up before v0.19 get `"low"` on their next `warp` or `rethread` |
| `unravel.default_level` | *mode*: `"glance"` / `"guide"` | `/unravel` with no level |
| `lenses.cited_links_pass` | *mode*: `"offer"` / `"run"` | `"run"` runs the Cited links pass without asking, printing its estimate first (under `confirm_above`) |
| `lenses.nodes_pass` | *mode*: `"offer"` / `"run"` | The same for the Terraform/Helm/Kubernetes pass, when the objective is about where things run |
| `proof.propose` | *mode*: `"offer"` / `"size-m"` | `"size-m"` proposes a Proof on every Size M Ticket while planning; you can drop any |
| `machines.screenshots` | *mode*: `3` / `10` | The most evidence screenshots a computer-use Ticket brings back |
| `machine.main.cap` · `labels` | the computer's limit · `[]` | This project's Sessions at once on this computer, once any `[machine.*]` table exists. It can only lower that limit (`loom limits`). Label it `computer-use` only if GUI work may take over this screen |
| `machine.<name>.hc` · `cap` · `harnesses` | written by `loom frame` | Its name in `hc machine ls`, Sessions at once there, and the Harnesses found. A line you write yourself wins. A Helper takes as many as its own computer's limit; `cap` can lower that |
| `machine.<name>.helper` | written by `loom frame --pair` | `true`: weave runs there too and does the work (v0.31). The pairing code is never in this file |
| `machine.<name>.labels` · `harness.<h>.computer_use` | unset | Yours; loom never sets them. `["computer-use"]` and `true` let GUI work go there |
| `machine.<name>.os` · `sh` | written by `loom frame` | Only for a Windows PC: `"windows"`, and where Git's `sh.exe` is |
| `machine.<name>.copy` · `ssh` | `[]` · from hc | Untracked, git-ignored files to send there, such as `[".env.test"]`; the SSH target, if hc doesn't give one |
| `placement.<role>` · `placement.needs.<value>` | unset | Your rules: a Machine, `"main"` or `"workers"` (any Mac or Linux worker; waits for one, never falls back here) |
| `gates.plan_approval` | `true` | You approve the Tickets before any work starts |
| `gates.scope_change` | `true` | You approve changes to a Ticket's Owns or criteria mid-flight |
| `gates.human_review_high_risk` | `true` | `Risk: high` Tickets need your review before they count as verified |
| `gates.breaking_review` | `true` | The Reviewer of a `Risk: high` Ticket also tries to break the work, and one Session attacks the plan before an Unattended run. `false`: neither, as before v0.30 |
| `gates.max_rework` | `2` | Failed verification rounds before a Ticket is escalated to you |
| `run.concurrency` | `3` | Tickets in progress at once. In a Hub, across all its repos; only the Hub's value counts |
| `leads.max` | `2` | Leads at work at once across a Hub. Only the Hub's value counts |
| `leads.enabled` | `true` | `false` turns Leads off, and the Coordinator runs all the work itself. Only the Hub's value counts |
| `run.stale_minutes` | `30` | A Claim a worker made with `pick` (briefs before v0.15) with no heartbeat for this long counts as dead |
| `run.session_timeout` | `240` | Minutes with no change to a Session's note, and no Host saying it is still there, before loom counts it as gone |
| `run.command_timeout` | `900` | Seconds allowed per verification or setup command |
| `run.env` | `"inherit"` | What commands loom runs see: `inherit` (your whole shell environment) or `minimal` (basics plus `run.env_allow`) |
| `run.env_allow` | `[]` | With `minimal`, extra variable names to pass on (`*` matches) |
| `worktree.setup` | `true` | Set up new worktrees from `.worktreeinclude` and `t3.json` |
| `run.tier` | `"auto"` | How the Home Harness dispatches: `native` (its sub-agents), `sequential` (one session), `manual` (paste briefs) |
| `run.home` | `"auto"` | The Harness the Orchestrator runs in: detected each time loom runs (Claude Code, Codex, OpenCode, Antigravity, Gemini, Hermes, Cursor, Grok Build, Pi), or set, which stops it following you between Harnesses (`loom pattern` says so); `WEAVE_HARNESS` overrides. The pre-v0.13 top-level `harness` key still works |
| `run.prefer` | `[]` | Tie-break order between Harnesses that fit equally |
| `run.hosts` | `["t3", "orca", "herdr", "hermes"]` | Hosts weave may use when one is running; the one you're inside goes first. `"hermes"` is Hermes's kanban board, for the Hermes Harness only |
| `host.hermes.profile` | `"default"` | The Hermes profile kanban cards are assigned to |
| `run.room` | `{ XS = 12000, S = 40000, M = 100000 }` | Tokens of free context each Size needs |
| `harness.<name>.models` | per Harness | `{ deep = …, standard = …, fast = … }`; a Harness without a tier's model never gets that tier. With none listed at all, a Harness gets work only while you run weave in it, on the model you're using there |
| `harness.<name>.context` | looked up | Context window to plan against (loom fills and refreshes lines it marked `# loom:`; yours win) |
| `harness.<name>.overhead` | per Harness | Tokens its own system prompt and tools take |
| `harness.<name>.roles` | every role | Roles it may take: `implementer`, `test-author`, `reviewer`, `prover` |
| `harness.<name>.concurrency` | none | At most this many of its Sessions at once |
| `harness.<name>.dispatch` | loom decides | `"acp"`: start Sessions over ACP (approves every request) · `"manual"` · `"vscode"` |
| `harness.<name>.acp` | from the ACP registry | Its ACP launch command, when installed |
| `harness.<name>.hosts` | known ids | The Host's name for this Harness, e.g. `{ t3 = "codex" }` |
| `host.orca.allowed` | unset | Set by `loom host orca --allow` after you agree |
| `git.base` | your branch at warp | Branch that feature branches start from and PRs target |
| `git.worktree_dir` | `"../<repo>.weave"` | Where Ticket worktrees go |
| `verify.suite` | detected | Full test suite, run after every merge into the feature branch |
| `verify.test_globs` | common test paths | Files that count as tests (deleting one fails verification) |
| `tasks.in_git` | `false` | Whether the tasks you add go into git. Only you change it, with `loom creel --in-git on` |
| `queue.builds` | `3` | Unattended runs: build Sessions at once, all repos together. `loom treadle --rule` changes these after showing the change |
| `queue.reserve` | `0` | Percent of every Allowance kept back for your own chats |
| `queue.margin_hours` | `3` | Hours before the latest useful start that work saved for the end of the week begins |
| `queue.min_free_gb` | `10` | GB of free disk space below which nothing new starts |
| `queue.pull_requests` | `true` | One pull request per Ticket where the repo is on GitHub |
| `queue.clean_test_data` | `true` | Delete the Docker volumes and images a run's own test stacks made, once a Ticket is merged |
| `queue.prefer.<kind>` | none | Which subscription takes `code`, `infra`, `data`, `doc` or `review` first, e.g. `["codex", "claude-code"]` |
| `hygiene.claim_days` | `7` | Days with no commit before a claimed ticket in a tracker counts as stale |
| `hygiene.statuses` | `[]` | Extra `Status:` words that are fine in this repo |
| `hygiene.off` | `[]` | Hygiene checks to skip: `duplicate-number`, `map-gap`, `unknown-status`, `stale-claim`, `dead-path` |
| `areas.doc_lines`, `.doc_sections` | `300`, `8` | Size of the root README at which `/weave` offers Areas |
| `areas.folder_files` | `15` | Files in the folder the work touches, when it has no `INDEX.md`, at which it offers one |
| `areas.area_decisions`, `.area_lines` | `40`, `400` | Accepted Decisions, or README lines, at which it offers to split an Area |
| `areas.declined`, `.declined_at` | unset | Your no to an offer and the sizes then, written by loom |
| `workspace.repos` | none | `{ "name" = "folder" }`: makes this repo a hub over those child repos (set by `loom warp --repo`) |
| `workspace.<name>.base` | the child's branch at warp | That child's base branch: its `weave/<slug>` branches start here and its PRs target it |
| `workspace.<name>.suite` | detected | That child's full suite, run after every merge into its feature branch |
| `workspace.<name>.kind` | unset | `"decisions"`: that child holds decisions, not code (set by `loom warp --decisions <name>`) |
| `workspace.<name>.worktree_dir` | `"../<folder>.weave"` | Where that child's worktrees go, relative to the child |
| `workspace.<name>.test_globs` | `verify.test_globs` | Files that count as tests in that child |
| `workspace.<name>.setup`, `.env`, `.env_allow` | `worktree.setup`, `run.env`, `run.env_allow` | Override those settings for that child |
| `verify.can_fail` | `true` | New tests must fail without the implementation (Tickets planned from v0.8) |
| `proof.enabled` | `true` | `false` ignores every `**Proof:**` field; Tickets verify as before v0.8 |
| `proof.formal` | `"off"` | `"ask"` offers formal verification for high-risk Tickets while planning |
| `dashboard.open` | `true` | `/unravel` and the welcome open the dashboard; set `false` to only print the link or path |
| `dashboard.check_seconds` | `30` | How often an open dashboard checks for updates |
| `dashboard.reopen_hours` | `12` | Within this window `/unravel` prints the link instead of opening another tab |
| `lenses.cited_links` | `"on"` | `"off"` stops weave offering, checking and drawing Cited links (links found by a model reading the code), in both token modes |
| `lenses.deployment` | `"on"` | `"off"` turns off the Deployment and Runs on tables, the Deployment tab and the Nodes pass, in both token modes |
| `map.detail` | *mode*: the map's own / `"full"` | `standard`: at most 12 Components and a light outline. `full`: no limit, deeper outline, 2–3× the mapping tokens, plus pan, zoom and search on the dashboard. Unset in low mode, a map keeps the detail it was drawn at (`standard` for a new one) |
| `unravel.confirm_above` | `150000` | A single guide or Flow estimated above this many tokens asks first (`all guide` and `all detail` always ask). High token mode multiplies it by 5 |
| `unravel.ai_patterns` | `[]` | Extra regexes that mark a commit as AI-assisted, on top of the built-in co-author trailers |

On a repo that has a Weave map but no `config.toml` yet, you choose the detail when `/unravel` asks to map it. Say *full* for a large repo. Set `WEAVE_NO_BROWSER=1` to stop `loom` opening a browser on a given machine.

## Stop using weave

Weave only adds files. It never repoints an existing issue tracker, so Matt Pocock's skills keep working on their own. To remove weave from the computer, see [Install](#install). To remove it from a repo:

1. If an Unattended run goes on, `loom treadle --stop` ends it and removes its timer.
2. Delete `.orchestrator/`. Branches named `weave/*` and worktrees in `../<repo>.weave/` can go too, once merged or abandoned.
3. Remove the `<!-- weave:start -->` … `<!-- weave:end -->` block from `AGENTS.md` (or `CLAUDE.md`).
4. If `loom warp` created them, delete `docs/agents/issue-tracker.md` (only when it points at `.orchestrator/features/`) and the weave line under "Agent skills".

In a hub, those steps apply to the hub alone. The child repos hold nothing of weave's except their `weave/*` branches and their `../<child>.weave/` worktrees.

## Docs

- [docs/DESIGN.md](docs/DESIGN.md): design
- [docs/proposals/v0-33-tested.md](docs/proposals/v0-33-tested.md): what v0.33 was tested on, and what not
- [docs/proposals/v0-32-tested.md](docs/proposals/v0-32-tested.md): what v0.32 was tested on, and what not
- [GLOSSARY.md](GLOSSARY.md): vocabulary
- [docs/adr/](docs/adr/): records of the decisions that are hard to reverse

## Acknowledgements

Weave stands on other people's work. None of the outside skills below are bundled: `loom fibre` downloads each one from its author's repository when it's needed and follows it as written, so you get the current version. The offline stand-ins in `skills/weave/reference/fallback/` are weave's own short versions, not copies. A Skill pack you build yourself with `loom fibre --pack` keeps each skill's own LICENSE file.

### Matt Pocock: [mattpocock/skills](https://github.com/mattpocock/skills) (MIT)

The planning, implementation, review and handover phases run Matt Pocock's skills. This repo does not bundle them; the offline fallbacks are weave's own short stand-ins. `loom fibre` downloads each skill from his repository when it is needed and follows it as written, so you always get his current version. Credit for these skills, and for the ideas behind them, belongs to Matt and the repository's contributors:

| Weave phase | Skill |
|---|---|
| Requirements interview, glossary, ADRs | `grill-with-docs` (`grilling` + `domain-modeling`) |
| Plans too big for one session | `wayfinder` |
| Spec and ticket breakdown | `to-spec`, `to-tickets` |
| Bug intake and diagnosis | `triage`, `diagnosing-bugs` |
| Test-first implementation | `tdd`, `implement` |
| Design spikes | `prototype` |
| Independent review | `code-review` |
| Session handover, deferred decisions | `handoff`, `to-questionnaire` |

Several parts of this repo adapt his material directly:

- **Ticket format.** Weave keeps his local-tracker ticket format and folder layout, moved from `.scratch/` to `.orchestrator/features/`, and adds its own fields.
- **Tracker doc.** The tracker doc that `loom warp` writes is adapted from his `issue-tracker-local.md`.
- **Domain docs.** `GLOSSARY.md` and `docs/adr/` follow the formats from his `domain-modeling` skill.
- **Skill writing.** The skill files were written following his `writing-for-agents` guidance.
- **Design process.** Weave's own design was settled in a `grill-with-docs` session.

That adapted material is used under the MIT License:

> Copyright (c) 2026 Matt Pocock
>
> Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

### Lauren Tan (@poteto): [pstack](https://github.com/cursor/plugins/tree/main/pstack) (MIT)

Weave's verification uses skills from pstack, Lauren Tan's engineering skills for agents. They come from the `pstack/` folder of `cursor/plugins`, © 2026 Lauren Tan, under MIT. Credit for these skills and the ideas behind them belongs to her:

| Weave phase | Skill |
|---|---|
| Review: what a diff could break elsewhere, proven by running code (`Risk: medium`/`high`) | `pstack:blast-radius` |
| Review: vetting a measured number | `pstack:benchmark-checklist` |
| Plain prose, where those skills ask for it | `pstack:unslop` |
| Proof: formal verification, when you opt in | `pstack:create-formal-verification-skill` |

Weave's Proof pass and can-fail check come from pstack's idea that a check you have never seen fail proves nothing.

### Cursor: [cursor-team-kit and cli-for-agent](https://github.com/cursor/plugins) (MIT)

`loom fibre` can also fetch Cursor's `cursor-team-kit:control-cli`, `cursor-team-kit:control-ui` and `cli-for-agent:cli-for-agents` (© 2026 Cursor, MIT). Weave plans to use them to build a project's own control CLI.

### Viz.js and Graphviz

The dashboard draws its diagrams with [Viz.js](https://github.com/mdaines/viz-js) 3.32.0 by Michael Daines (MIT), a WebAssembly build of [Graphviz](https://graphviz.org) (EPL-2.0, source at https://gitlab.com/graphviz/graphviz) with the Expat parser (MIT). It's bundled unmodified in `skills/weave/scripts/vendor/` with its licences; see `vendor/THIRD_PARTY.md`.

### The apps, data and standards weave works with

None of these are bundled, apart from the few figures and commands named here.

- **[T3 Code](https://github.com/pingdotgg/t3code)** (MIT), **[Orca](https://github.com/stablyai/orca)** by Stably AI (MIT) and **[herdr](https://github.com/herdrdev/herdr)** (Apache-2.0): the apps weave can start its Sessions in. Through herdr it also reaches your other computers.
- **[models.dev](https://github.com/anomalyco/models.dev)** (MIT) and **[OpenRouter](https://openrouter.ai)**: where weave looks up how much a model can read at once. A few of those figures ship with weave for use without a network.
- **[Agent Client Protocol](https://github.com/agentclientprotocol/agent-client-protocol)** (Apache-2.0): the standard weave's own client speaks to an agent. The commands that start each agent come from its [registry](https://github.com/agentclientprotocol/registry).

### Ideas borrowed, not code

- **C4 model** (Simon Brown, https://c4model.com): one simple top-level map, legends on every diagram, verb labels on lines, zooming in one level at a time.
- **code-maat** (Adam Tornhill, GPL-3.0): the method for files that change together (shared commits over average commits, its default thresholds). weave reimplements the method and contains none of its code.
- **dependency-cruiser** (Sander Verweij, MIT): the model for "what does this change reach". weave uses its JSON output when a repo has it installed.

### Agent Skills

The skills use the open [Agent Skills](https://agentskills.io) `SKILL.md` format, which Anthropic introduced. That shared format is what lets the same skill folders load in Claude Code, Codex, Cursor, OpenCode and other harnesses.

## Tests

```bash
python3 tests/parallel.py                       # every test, one worker process per CPU (-k NAME for some)
python3 -m unittest discover -s tests -v        # the same tests, one after another
```

CI ([`.github/workflows/tests.yml`](.github/workflows/tests.yml)) runs the first on Python 3.11 for a PR and on 3.15 for a push to `main`, with outbound network blocked (`unshare -rn`). Windows runs too once a PR is ready to merge (not a draft) and again after merging. It splits the tests over three runners (`--part 1/3`) and skips a part that already passed with the same code in the last 30 days ([`tests/passed.py`](tests/passed.py)); a change to the docs alone doesn't count as other code. **Re-run all jobs** on GitHub runs them all again.

## License

[MIT](LICENSE) © 2026 karthik-somu. Material adapted from Matt Pocock's skills remains © 2026 Matt Pocock under MIT. Skills fetched from pstack (© 2026 Lauren Tan) and Cursor's plugins (© 2026 Cursor) remain theirs under MIT. See [Acknowledgements](#acknowledgements).
