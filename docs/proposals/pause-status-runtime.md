# Proposal: a safe pause, a status file, runtime isolation and the multi-repo layout (v0.20)

Status: built in v0.20 (ADR-0024, ADR-0025, ADR-0026); see "Built differently" at the end. Amended 2026-12-20 after the PR #23 review: only `shuttle` refuses while paused, every worktree has its own Compose project, `[runtime] isolate` is the off switch, and existing worktrees move with their repo. Every decision here was settled in a grilling session on 2026-12-20, after comparing weave with a multi-project session-manager skill. Switching between unrelated projects was left out on purpose: the Harness provides it. Items marked *unconfirmed* are checked before the code that depends on them is written. Machines (ADR-0023, `docs/proposals/machines.md`) moves to v0.21.

## The problem

What weave already covers:
- a worktree and branch per Ticket, and one writer per worktree (Claims, Owns overlap)
- agents never merge to `main`, and review and checks run before `bind`
- no forced removal of user work
- a completion note per Session, with git facts added by `collect`
- liveness checks through Hosts
- resuming from the repo (`rethread`, `/unravel`)

What's missing:
1. A deliberate pause.
2. A status page you can read.
3. Checks on resume.
4. Isolation of Docker stacks between parallel worktrees.
5. Guidance toward the one-folder layout that workspace mode needs for multi-repo projects.

Two smaller ones:
- Session names don't carry the project.
- The ACP route approves every request without saying so where people look.

## Pause and resume (ADR-0024)

### `/weave-pause ["reason"]` → `loom tie [--reason TEXT] [--checkpoint]`

- **New skill.** `skills/weave-pause/SKILL.md` (`disable-model-invocation: true`, plus `agents/openai.yaml`). It runs `loom tie`, passes on loom's printed lines, and asks the one question loom prints: whether to request checkpoints. On a yes it runs `loom tie --checkpoint`.
- **`loom tie`** works in this order:
  1. Append a `pause` event (`"ev": "pause"`, with the reason in `data`) to `events.jsonl` and rebuild.
  2. List running Sessions from the Claims and the Hosts' state, as `loom wait` reads them: `<ID> <role> · <Host> · <Harness> · <model> · <state>`.
  3. List uncommitted changes in the main checkout and each child: `<repo>: N files`. It never commits, stashes, resets or cleans.
  4. If any listed Session's Host can deliver a message, print the checkpoint question.
- **`--checkpoint`** sends each such Session one fixed line: "Commit your work now and write a `NOT DONE` note with Done / Now / Next / Problems, then stop."
  - herdr: `hc send <name> <line>`
  - T3 and Orca: *unconfirmed* whether their CLIs can send to a running thread or worker. If one can't, its Sessions are only listed.
  - Native sub-agents and ACP Sessions are only listed.
- **While paused,** `shuttle` and `/weave-run`'s dispatch step (which runs `shuttle`) refuse with "Paused since <date>: <reason>. `/weave-run` resumes." `wait`, `collect`, `inspect`, `bind`, `pattern`, `tapestry` and `/unravel` still work. `wait` never starts a Session, and it collects the notes.
- **Resume.** `/weave-run` runs `loom rethread --resume`, which appends a `resume` event, runs the checks below, then recovers as usual.

### Resume checks (free)

`rethread --resume` and `loom unravel glance` print one line per finding:

| Check | How |
|---|---|
| Branch moved since the pause by someone other than loom | each `weave/*` branch's tip vs the commit recorded at `pause` (or the last `bind`/`collect` event) |
| Worktree changed outside a Session | a worktree whose Ticket has no live Claim but new commits or uncommitted changes |
| Session alive, stopped, or gone | `session_state` per Host, as `loom wait` reads it |
| New uncommitted changes in the main checkout or children | `git status --porcelain`, compared with the `pause` event's counts |
| Stack not running | `docker compose ls --format json`, compared with the worktrees that have a stack (ADR-0025) |
| Missing environment variable | the setting names that `picture.service_facts` cites for each Outside service (its `keys`, shown as "signs in with" in the Deployment picture), checked with `os.environ` (names only) |

`pause` events record the branch tips and counts that the checks compare against.

### `.orchestrator/STATUS.md`

- Written by `Loom.rebuild()` next to `STATE.json`, from the same snapshot. `ensure_gitignore` adds it.
- Sections and their order as in ADR-0024.
- Built by a new `status.py` (stdlib only), so `loom.py` doesn't grow. `tapestry.py` gets the same snapshot.
- Every value passes through `redact.py`, as the dashboard's does.

## Runtime isolation (ADR-0025)

- **Finding stacks.** `nodes.py` already finds compose files and reads each service's `ports` line by line (`compose_services`, `nodes.py:182`). It doesn't read `container_name`, volumes or networks yet. A new function, `compose_facts(worktree)`, extends that reader and returns for the worktree's compose files:
  - published host ports
  - fixed `container_name`s
  - `external: true` volumes and networks
  - bind mounts outside the repo
  - the host ports written as `${WEAVE_PORT_<P>:-<P>}` (opted in)
- **Environment.** In the environment `Loom.sh` builds for every project command (`cmd_env`: Verify, the can-fail check and Proofs through `run_cmds`, worktree setup, and `bind`'s suite), and every launch in `harness.py` (native briefs excepted, since sub-agents inherit the Orchestrator's environment):
  - `COMPOSE_PROJECT_NAME` from the worktree: `<repo>-<feature>-<NN>` for a Ticket, `<repo>-<feature>-<NN>-canfail` for its can-fail check, `<repo>-<feature>-integration` for `bind`'s suite; lower-cased, with characters other than `a-z 0-9 _ -` replaced by `-`, as Compose requires
  - `WEAVE_PORT_<P>=<P + 100 × slot>` for each opted-in host port P (slot 0 for the first worktree); one that would pass 65535 isn't set
  
  *unconfirmed:* whether a native sub-agent's shell sees variables set by the Orchestrator. If not, the native brief carries one line, `export COMPOSE_PROJECT_NAME=…`, only when the repo has a compose file.
- **Scheduling.** `shuttle` and `/weave-run`'s ready list treat these as conflicts, the same way as overlapping Owns:
  - two Tickets whose stacks publish a common fixed host port (opted-in ports move per worktree, so they don't count, unless one would pass 65535)
  - any Ticket whose stack has a warning

  `thread` prints the warnings at planning, one line each.
- **Cleanup.** `bind` runs `docker compose -p <name> down` in the worktree before it removes the worktree, and never adds `-v`. (Today `bind` removes the worktree, without `--force`, and only then calls `bind_cleanup`.) It records the project's volumes (`docker volume ls --filter label=com.docker.compose.project=<name>`) in a `volumes-left` event. `loom tie` and `STATUS.md` list them. `loom bind --remove-volumes <name>` removes one project's volumes after the user says yes.
  The can-fail check and `bind` also run `down` (no `-v`) on the can-fail and integration projects when their step ends, and record those volumes the same way.
- **Off switch.** `[runtime] isolate = true` by default. `false` sets neither variable, adds no stack conflicts and runs no `down`. The warnings and the Runtime section stay.
- **No Docker.** `shutil.which("docker")` is None, so all of this is skipped and `STATUS.md` says so.

## The multi-repo layout (ADR-0026)

- **Detection.** A new `workspace.siblings(root)` returns sibling repos the current repo points at:
  - compose `build:`/`context:` into `../X`
  - `file:../X` in `package.json`
  - path dependencies in `pyproject.toml`
  - `replace … => ../X` in `go.mod`
  - `path = "../X"` in `Cargo.toml`

  It counts only targets that are git repos. `warp --repo NAME=FOLDER` with a folder outside the hub now prints the recommendation instead of only the error.
- **When it runs.** `warp`, and `/weave`'s Ground step (through `pattern`, which prints `siblings: api, web` when any are found). An objective that names a sibling path makes the skill run `loom workspace plan <paths…>`.
- **`loom workspace plan [<sibling>…]`** prints the plan:
  - the parent folder (the current repos' common parent when that holds only them, otherwise a new folder the user names)
  - the `mv` commands, each repo's `../<repo>.weave` folder included (it becomes `<hub>/<child>.weave`, the child's default)
  - `git -C <repo> worktree repair <moved worktree paths…>` for each repo
  - `loom adopt <child>` for each child with its own `.orchestrator/`
  - the `.gitignore` lines: each child and each `<child>.weave/`
  - the `[workspace]` table, pinning `worktree_dir` under `[workspace.<child>]` only for a repo that had a custom one
  - if the parent isn't a git repo: the steps to make the hub repo, which the user runs
- **`loom workspace plan --apply`** runs the moves, `worktree repair` and `adopt` after the skill has the user's yes. It refuses, saying why, if any repo has uncommitted changes or a live Claim. It never runs `git init`, never creates a remote and never pushes. It prints a reminder that Harness and IDE sessions tied to the old paths need reopening.

## Smaller changes

- **Session names.** `<repo> — <ID> — <role>`, for example `acme-api — auth/03 — Reviewer`:
  - Orca `--task-title`
  - T3: *unconfirmed* whether `thread start` takes a title; if not, unchanged
  - herdr `--name` as `acme-api-auth-03-rev`, within 32 characters of `a-z 0-9 - _`, shortened with a hash by the existing `herdr_name`
- **ACP.** The dispatch line for `dispatch = "acp"` ends with "(ACP approves every request; logged in <log>)", and `STATUS.md`'s Safety section says the same.
- **Welcome and help.**
  - section 2 (the loop) gains pause and resume
  - section 6 (house rules) gains "pausing never stops a Session" and the one-folder layout
  - new `/weave-help` topics: `pause`, `status`, `docker` and `repos`
  - the welcome test covers the new commands and keys

## Changes, by file

- **`loom.py`:**
  - `tie`
  - `rethread --resume` and the resume checks
  - the pause guard in `shuttle`
  - `[runtime] isolate`
  - `STATUS.md` in `rebuild` and `ensure_gitignore`
  - `COMPOSE_PROJECT_NAME` and `WEAVE_PORT_<P>` in `cmd_env`
  - the stack conflicts in the ready list and `thread`
  - `compose down` in `bind` before the worktree is removed, and `bind --remove-volumes`
  - `workspace plan [--apply]`
  - the `siblings:` line in `pattern`
  - `LOOM_VERSION = "0.20.0"`
- **New `status.py`:** builds `STATUS.md` from the snapshot.
- **`nodes.py`:** `compose_facts`.
- **`harness.py`:**
  - the environment variables on every launch
  - Session names
  - `send_checkpoint(route, ref, line)` per Host
  - the ACP note on the dispatch line
- **`workspace.py`:** `siblings`, and the plan builder.
- **`tapestry.py`:** a "Paused since" banner, and a Runtime panel from the same facts.
- **`welcome/*.md`:** the new sections and topics.
- **New:** `skills/weave-pause/` (SKILL.md, agents/openai.yaml).
- **Updated skills:**
  - `skills/weave-run/SKILL.md`: `rethread --resume` first, and the pause guard message
  - `skills/weave/SKILL.md`: siblings and the workspace plan in Ground
- **`install.sh`:** links `weave-pause`.
- **Docs:**
  - README: commands, config, Docker
  - DESIGN: v0.20 line, and five user-typed skills instead of four; Machines moves to v0.21
  - GLOSSARY: Pause, Status file, Compose project, Sibling repo
  - ADR-0011: a pointer to ADR-0026

## Done when

- **Offline unit tests pass** (CI: Linux inside `unshare -rn`, with fake `docker` and `hc` CLIs).
  - **Pause and resume:**
    - `tie` blocks `shuttle` but not `wait`, and never touches uncommitted files
    - `--checkpoint` sends the fixed line only through Hosts that can send
    - resume clears the pause, and each check fires on its own fixture
  - **`STATUS.md`:**
    - rebuilt and gitignored, with every section present and fed through `redact`
    - no environment values
  - **Compose:**
    - `COMPOSE_PROJECT_NAME` is set in commands and launches, and only with a compose file; the can-fail and integration worktrees get their own names; `isolate = false` turns it off
    - shared host ports make Tickets conflict, and writing a port as `${WEAVE_PORT_<P>:-<P>}` lifts that
    - each warning makes its Ticket run alone
    - `bind` runs `down` without `-v` and records the volumes
    - no `docker` skips everything
  - **Workspace:**
    - `siblings` finds each manifest kind
    - `workspace plan` prints the steps
    - `--apply` refuses with uncommitted changes or a live Claim, moves `<repo>.weave` with its repo and repairs it, and never runs `git init` or pushes
  - **Session names:** fit herdr's limit.
- **Trial** on scratchpad clones (never the user's real repos):
  - Pause a run with one herdr Session and one native Session, then resume. The Session keeps running and its note is collected.
  - Two Tickets on a repo with a small compose stack run with separate project names. A third one sharing a port waits.
  - Two sibling repos linked by `../` are found, the plan is printed, and `--apply` moves them and repairs their worktrees.
- **Version:** `LOOM_VERSION = "0.20.0"`.

## Built differently

Checked on 2026-12-20 against the installed CLIs, not guessed:

- **T3 Code** (`t3`): `thread start` takes `--title`, so T3 threads get the Session name. `thread send <thread> <message>` queues a message for a running thread without interrupting it, so T3 Sessions get the checkpoint line.
- **Orca** (the CLI bundled in Orca.app; no `orca` on PATH here): orchestration workers can be messaged with `orca orchestration send --to dispatch:<id> --subject … --body …`, so they get the checkpoint line. Sessions started with `agent launch` leave loom no handle, so they are only listed. `worker-start --task-title` takes the Session name.
- **herdr** (`hc`): `hc send <name> <text>` delivers the checkpoint line. `hc run` has no option for environment variables, so loom puts `env COMPOSE_PROJECT_NAME=…` in front of the agent's command. Terminal names are `<repo>-<feature>-<NN>-<role tag>`, with `-d<N>` on a later dispatch so two live terminals never share a name.
- **Environment reaching Sessions.** T3, Orca and Hermes start agents from their own server process, so variables set when loom calls them never reach the agent. Native sub-agents inherit the Orchestrator's environment, not loom's. So whenever the worktree's repo has a compose file, every brief (Implementer, Test author) carries one line: `export COMPOSE_PROJECT_NAME=…`. ACP and VS Code launches also get the variables in their process environment.
- **Reviewer and Prover briefs refuse while paused** (`inspect --brief`, `inspect --proof --brief`, `inspect --feature --brief`), as `shuttle` does: each starts a Session. `inspect` without `--brief` still runs the checks.
- **A Ticket's stack** is the compose files whose folder holds one of its Owns (a compose file at the repo's top holds everything). Host ports clash across repos too, since they belong to the machine. Only the ports a repo writes as `${WEAVE_PORT_<P>:-<P>}` are exempt from the port rule. Each worktree's slot is kept in the gitignored `.orchestrator/runtime.json` until its stack is brought down.
- **2026-12-20: `WEAVE_PORT_<P>` replaced `WEAVE_PORT_OFFSET`** after review. Compose can't add numbers, so `"${WEAVE_PORT_OFFSET:-0}5432"` with an offset of 100 gave `1005432`. loom now exports one finished value per opted-in port: P + 100 × slot.
- **`STATUS.md`'s Session column** shows what loom last recorded (Claim live or ended, and the note's status line), not a fresh Host probe, because it is rewritten whenever loom changes its state. `loom tie` and the resume checks ask the Hosts.
- **New module `runtime.py`** holds the Compose naming, stack, clash and docker helpers, so `loom.py` grows less. `compose_facts` lives in `nodes.py` as planned.
- **Pause details.** Resume checks run in `unravel glance` only while weave is paused. `loom workspace plan --apply` writes the hub's `.gitignore` lines and runs `warp --repo` and `adopt` only when the hub is already a git repo. Otherwise it stops after the moves and repairs and prints the steps left for the user.
