# Proposal: Machines through herdr, computer use, and default placement (v0.21)

Status: proposed, not built (ADR-0023). Moved from v0.20 to v0.21 on 2026-12-20; v0.20 is `docs/proposals/pause-status-runtime.md`. Every decision here was settled in a grilling session on 2026-12-18. Facts about outside tools were read from the installed CLIs (`hc` 0.1.23, Codex, OpenCode, T3, Claude Code) and vendor docs on 2026-12-18; see `docs/research/herdr.md` (Machines) and `docs/research/skydive.md`. Items marked *unconfirmed* are checked by the trial.

## The problem

weave runs every Session on the computer the Orchestrator runs on, through native sub-agents, a Host, ACP or manual pasting. People have other computers on their network that sit idle. Some work needs a screen of its own: computer-use agents take over the screen they run on, only one can control it at a time, and running them on the main machine takes it away from the user.

herdr-core already reaches other computers: `hc machine add <ssh target>`, then `hc run --on <machine>`, `hc exec --on`, `hc file read --on` and `hc get <machine>/<terminal>`. The hub opens `ssh <target> hc connect` and speaks hc's protocol over it. Workers never connect to each other or back to the hub, and their terminals outlive a dropped connection.

## Config

```toml
[machine.main]          # the computer running /weave-run
cap = 2                 # Sessions at once here (Provers, you-look, and headless work that fell back)
labels = []             # add "computer-use" only if you want GUI work to take over this screen

[machine.mini]          # written by `loom frame mini`; labels and computer_use are yours
hc = "mini"             # its name in `hc machine ls`
labels = ["computer-use"]
cap = 3
copy = []               # untracked files to send, e.g. [".env.test"]; nothing is sent otherwise
harnesses = ["codex", "claude-code"]   # loom: found by `hc exec --on mini`

[machine.mini.harness.codex]
computer_use = true     # yours; loom never guesses this

[placement]             # your rules; they beat the defaults, a Ticket's **Machine:** pin beats them
# prover = "main"
# implementer = "workers"   # wait for a worker rather than fall back to main
# needs.gpu = "tower"
```

A Machine's Harness profile inherits the main machine's `[harness.<name>]` profile (models, Tiers, roles). Only differences are written under the Machine.

## Ticket fields

- **`**Needs:**`**, a comma list: `computer-use`, `you-look`, and later `gpu` or `windows`. `/weave` sets it at planning from the criteria:
  - `computer-use` when a criterion needs a GUI
  - `you-look` when a criterion says the user confirms something by sight
- **`**Machine:**`** pins a Machine, `main` or `workers`.
- **No code.** A `computer-use` Ticket none of whose criteria ask for a code change is marked as such at planning (`**Verify:** evidence`). Its `DONE` note may come with no commits.

## Placement

`loom shuttle` decides, by a rule that costs no model:

1. **A `**Machine:**` pin.**
2. **`[placement]`:** a `needs.<value>` key first, then the role key.
3. **The defaults:**

| Ticket | Goes to |
|---|---|
| `computer-use` (with or without `you-look`) | a free Machine labelled `computer-use` whose Harness has `computer_use = true`; else it waits, and is never placed on main unless main is labelled |
| `you-look`, Prover, journey Prover | main, within `cap`; else it waits |
| Implementer, Test author, Reviewer | a free worker with a Harness that fits (ADR-0018's rule); else main at once, within `cap` |

- **Machine filters.** A Machine is free when it is reachable (`hc machine ls` shows it connected), under its `cap`, and, for `computer-use`, not holding the computer-use lock. Machines that aren't free are skipped, and each is named in one sentence.
- **Harness choice.** ADR-0018's rule picks the Harness on the chosen Machine: Tier, role, room for the Size, and a Reviewer on a different Harness from the Implementer. `prefer` breaks ties.
- **Shown at planning.** `loom thread` prints each Ticket's Machine and why: "mini (headless, default)", "main (you-look)", "mini (pinned)".
- **Order unchanged.** Dependency order and readiness still pick which Ticket starts next.

## Dispatch to a Machine

1. **Clone (once).** If `~/.weave/clones/<repo>-<hash8>` isn't on the worker, loom makes it a bare repo with `hc exec --on mini git init --bare <path>`. A bare repo has no checked-out branch, so pushes to it are never refused, and `git worktree add` works from it. Then loom runs `git push ssh://<target>/~/.weave/clones/… <base> <ticket-branch>`. The SSH target comes from `hc machine ls --json`.
   - *unconfirmed:* that `hc machine ls --json` gives the SSH target. If it doesn't, `loom frame` asks for it once.
2. **Worktree.** `hc exec --on mini --cwd <clone> git worktree add <wt> <ticket-branch>`. loom adds `.weave/` to the clone's `info/exclude`.
3. **Setup.** loom runs the Ticket's setup commands there with `hc exec --on`. It copies the `copy` list with `hc file write --on`, and nothing else.
4. **Launch.** `hc run --bg --json --on mini --name <agent> --cwd <wt> --outlive-parent <agent argv>`, then `hc wait`, then `hc send` the brief, as in `herdr_sequence`. The address is `mini/tN`.
   - Codex gets `--disable computer_use` unless the Ticket needs computer use; with it, `--enable computer_use`.
   - Claude Code gets the `computer-use` server only when the Ticket needs computer use. How it is switched on per launch is *unconfirmed*: the docs say it is off by default and enabled by the user, and per-launch enabling is checked in the trial.
   - No bypass or auto-approve flags on any route.
5. **Lock.** A computer-use dispatch writes `.orchestrator/claims/machine-<name>.lock` with the Ticket ID. `collect` or `bind` removes it.

## Collecting

- **Read without tokens.** `loom wait` reads the note with `hc file read --on mini <wt>/.weave/handover.md` and the Session's state with `hc get mini/tN --json` (as `session_state` does for herdr today).
  - "Unreachable" is a new state, neither ended nor stopped. Only `session_timeout` pauses a Ticket that stays unreachable.
- **Fetching back.** On `DONE`, loom `git fetch`es the Ticket branch from the worker's clone into the main repo, then runs `collect`'s usual checks, with "uncommitted" read on the worker through `hc exec --on … git status --porcelain`.
- **Evidence.** Screenshots in `.weave/evidence/` are copied back with `hc file read --on` only when the note names them, at most `machines.screenshots` of them (3, or 10 in high mode). The Reviewer gets the note and the diff. A screenshot is opened only for a criterion that can't be judged from text.
- **Approval prompts.** A prompt waiting on the worker is reported as "auth/03 stopped, waiting at its prompt on mini".
- **Watching.** For `you-look` work on a worker, loom prints "mini is running auth/03; open Screen Sharing to mini to watch."

## `bind`

- **Remote cleanup.** `hc kill` and `hc rm` for each of the Ticket's remote terminals, then `git worktree remove` on the worker. The clone stays.
- **Lock.** The Machine lock is removed if it is still held.

## `loom frame <machine>`

- **Checks the Machine.** It checks that the Machine is in `hc machine ls` and reachable; if not, it points to `hc machine add` or `hc machine login`.
- **Finds Harnesses.** It runs `hc exec --on <m> sh -lc 'command -v claude codex opencode hermes …'` and the version of each.
- **Writes the entry.** It writes `[machine.<m>]` with lines marked `# loom:`, so a line the user writes wins, as for Harness profiles. It never writes `labels` or `computer_use`, and prints what the user still needs to set.

## Display

- **Agents tab.** Each Session shows "<machine> · <Harness> · <model>", its status line and the time since it changed. A Machine strip shows each Machine's Sessions, cap, computer-use lock and reachability.
- **`/unravel` and `loom pattern`** show the same, read-only (ADR-0008).

## Changes, by file

- **`harness.py`:**
  - `machines()` from `hc machine ls --json`
  - `herdr_sequence` gains `--on`
  - `session_state` reads `machine/tN` and gains "unreachable"
  - remote `herdr_close`
  - computer-use flags per Harness
- **`loom.py`:**
  - `[machine.*]` and `[placement]` in config
  - the placement rule in `shuttle` and `thread`
  - the computer-use lock
  - remote clone, worktree, setup and fetch
  - `collect` and `wait` reading notes over hc
  - `bind` remote cleanup
  - `frame`
  - the `Needs`, `Machine` and `Verify: evidence` fields
- **`tapestry.py`:** Machine in the Agents tab; the Machine strip.
- **`reference/implementer.md`:** the evidence rules (screenshots in `.weave/evidence/`, named in the note next to the criterion, at most the limit).
- **`reference/reviewer.md`:** read the text first, and open a screenshot only for a criterion text can't judge.
- **`reference/ticket-format.md`:** the `Needs`, `Machine` and `Verify: evidence` fields.
- **`skills/weave/SKILL.md`:** set `Needs` at planning; show placement.
- **`skills/weave-run/SKILL.md`:** report waits and approval prompts on Machines.
- **Docs:**
  - README: Machines and placement
  - DESIGN: v0.21 line
  - GLOSSARY: Machine, Needs, Placement, Computer-use lock
  - research notes

## Done when

- **Offline unit tests pass** (CI: Linux in `unshare -rn`, with a fake `hc` that has Machines).
  - **Placement:** pin, then rule, then each default row, plus fallback to main and waiting.
  - **Lock:** one computer-use Session per Machine.
  - **Flags:** Codex gets `--disable computer_use` on coding Tickets.
  - **Untracked files:** nothing is copied without `copy`.
  - **Unreachable:** shown, not paused, before `session_timeout`.
  - **`frame`:** never writes `labels` or `computer_use`.
  - **Evidence:** a `DONE` with no commits is accepted only on `Verify: evidence` Tickets.
- **Trial** on a throwaway repo in the scratchpad with one real worker added by the user, scheduled for when the user has one set up:
  - a headless Ticket on the worker, collected and integrated
  - a `you-look` Ticket on the main machine
  - a computer-use Ticket on the worker with Codex · gpt-6.3-astra, with the lock held and its evidence reviewed by another Harness
  - `bind` cleaning up the remote terminals and worktree
- **Version:** `LOOM_VERSION = "0.21.0"`.
