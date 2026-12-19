# Proposal: token modes and a pre-written welcome (v0.19)

Status: built in v0.19 (ADR-0021, ADR-0022); see Built differently at the end. Every decision here was settled in a grilling session on 2026-12-18. Items marked *open* were not decided and must be settled before the code that depends on them is written.

## The problem

- **Detail costs a separate yes every time.** weave keeps token use low: `/unravel` starts at `glance`, and every paid pass is offered with an estimate. People who want more detail must answer the same offers on every objective, or find and set each key in `config.toml` themselves.
- **Newcomers get no introduction.** `install.sh` prints `linked …` lines. `loom warp` sets the repo up in silence. How to call the skills, and which dispatch routes work, depends on the Harness, and that is spread across a 300-line README.

## Token mode (ADR-0021)

### Asking and storing

- **First run.** `loom warp` asks: "Low token use (default) or high detail?". The skill relays the question; loom prints the two-line explanation, so the wording is fixed.
- **Stored** as `token_mode = "low" | "high"` at the top of `config.toml` (named on 2026-12-19; see Built differently). `loom warp --token-mode low|high` changes it, and so does editing the line.
- **Existing repos.** `warp` and `rethread` add `token_mode = "low"` when the key is missing, and print once: "Token mode: low. `loom warp --token-mode high` for more detail."
- **Hubs.** In workspace mode the hub's key applies to every child repo (ADR-0011).

### What the mode sets

Each row has its own key. A key the user writes wins over the mode. loom works out each value as **the key if set, else the mode's default**.

| Key (new unless noted) | Low (today) | High |
|---|---|---|
| `unravel.default_level` | `"glance"` | `"guide"` |
| `lenses.cited_links_pass` | `"offer"` | `"run"` |
| `lenses.nodes_pass` | `"offer"` | `"run"` (only when the objective is about where things run) |
| `proof.propose` | `"offer"` | `"size-m"` (proposed on every Size M Ticket) |
| `machines.screenshots` (v0.21) | `3` | `10` |
| `unravel.confirm_above` (exists) | as set | 5× as set |

- **Existing switches still win.** `[lenses] cited_links = "off"`, `[lenses] deployment = "off"`, `[proof] enabled = false` and `[proof] formal` keep their meaning in both modes, so a pass that's switched off never runs.
- **Estimates stay.** A pass that runs without a yes prints its estimate first. Anything above the (raised) `confirm_above` still asks.
- **Gates are untouched:** Reviewer, can-fail, Test authors, Claims, rework limits and `bind`.
- **Shown.** `/weave`'s planning summary and the dashboard header carry one line: "Token mode: low" or "high".

### Open

- *decided 2026-12-19:* `[map] detail` (`"standard"` or `"full"`) already exists and controls how many Components the mapper draws (full costs 2–3× the mapping tokens). High mode sets it to `"full"`: a deep dive is what high mode is for.
- *decided 2026-12-19:* the key is top-level `token_mode`, next to `autonomy`, not a `[weave]` table holding one key. A bare `detail` would read like `[map] detail`; `token_mode` names the weight of the choice.

## Welcome (ADR-0022)

### Files

`skills/weave/reference/welcome/`:
- `weave.md`, the shared sections 1, 2, 4, 6 and 7
- section 3 for each Harness: `claude-code.md`, `codex.md`, `opencode.md`, `hermes.md`, `antigravity.md`
- section 5, on other Harnesses, Hosts and Machines, is in `weave.md` and gets loom's detected facts

Placeholders such as `{{harnesses}}`, `{{hosts}}`, `{{machines}}` and `{{mode}}` are filled by plain string substitution from what `loom host` and `hc machine ls` already report. No model writes any part of the page.

### Showing it

- **`loom welcome [topic]`** builds the page into the dashboard as a **Start here** tab, then opens the dashboard in the user's browser at that tab's anchor. Each Harness section has an anchor, and the sections link to each other.
  - With no topic, it opens the Home Harness's section.
  - Topics: each Harness name, plus `modes`, `machines`, `rules` and `loop`.
- **`[dashboard] open = false`** (SSH or headless use) prints the file path instead of opening a browser.
- **First use.** The first `/weave` or `/unravel` on a computer runs `loom welcome`, which writes the marker `~/.weave/welcomed`. loom then prints three fixed lines:
  - what weave is
  - the three commands
  - that the page is open
  
  Then comes the token-mode question, pointing to the page's section 4. On a computer that already has the marker, a new repo gets only the mode question.
- **`/weave-help [topic]`** is a new skill (`skills/weave-help/SKILL.md`, `disable-model-invocation: true`, plus `agents/openai.yaml`) whose body runs `loom welcome [topic]` and passes on loom's printed lines.
- **`install.sh`** links `weave-help` too. It ends with a fixed message: the folders it linked, the first command to type in each Harness, and that the welcome opens on first use.

### What each Harness file says

Facts are taken from each Harness's docs and checked when the file is written:
- how to call a skill there
- whether `disable-model-invocation` is honoured (README: Codex uses `agents/openai.yaml`; Antigravity has no such switch)
- which dispatch routes work from it: native sub-agents, Hosts, ACP or manual
- what it is best used for in weave

*open:* the exact skill-call syntax for Codex, OpenCode, Hermes and Antigravity is checked against their docs when the files are written. It is not guessed here.

## Changes, by file

- **`loom.py`:**
  - `warp --token-mode`, and the first-run question
  - `detail` added on `warp` and `rethread`
  - `effective(key)`, which applies the mode
  - `welcome [topic]`
  - the `~/.weave/welcomed` marker
  - the mode line in `pattern` and the planning summary
  - `DEFAULT_CONFIG` gains `detail` and the commented keys
- **`tapestry.py`:** the Start here tab, anchors per section, and the mode in the header.
- **`unravel.py`:** reads `unravel.default_level` through `effective`.
- **`skills/weave/SKILL.md`, `skills/unravel/SKILL.md`:**
  - first-use step: run `loom welcome`, then relay the mode question
  - high mode runs the passes, still showing loom's estimate
- **New:**
  - `skills/weave-help/` (SKILL.md, agents/openai.yaml)
  - `skills/weave/reference/welcome/*.md`
- **`install.sh`:** links `weave-help`; adds the closing message.
- **Docs:**
  - README: commands table, config reference
  - DESIGN: v0.19 line
  - GLOSSARY: Token mode, Welcome

## Done when

- **Offline unit tests pass.**
  - **Mode defaults:** each key's value follows the mode, and a key the user sets wins.
  - **Gates:** a high-mode repo has the same gates as a low-mode one.
  - **Existing repos:** `warp` on an existing repo adds `token_mode = "low"` without asking.
  - **Welcome names:** every command, flag and config key named in `reference/welcome/*.md` appears in `loom help` or `DEFAULT_CONFIG`.
  - **Template:** the page has no unfilled `{{…}}` and has one anchor per Harness.
- **Trial** on scratchpad clones of a real repo:
  - a first run on a computer with no marker opens the welcome and asks the mode
  - a second repo asks only the mode
  - `/weave-help` and `/weave-help codex` open the right sections
  - a high-mode `/unravel` with no level gives a guide after printing its estimate
- **Version:** `LOOM_VERSION = "0.19.0"`.

## Built differently

What v0.19 does where this proposal left something unsaid or said it another way:

- **The question doesn't block.** `loom warp` runs inside an agent, so on a repo's first run it writes `token_mode = "low"` and prints the question (fixed text in `MODE_QUESTION`). The skill relays it, and on *high* runs `loom warp --token-mode high`. A repo whose user never answers stays `low`, which is the off-switch default anyway. `--token-mode` on the first `warp` skips the question.
- **First use is its own command.** Both skills run `loom welcome --first`, which prints nothing once `~/.weave/welcomed` exists. `/weave` runs it before `loom pattern` and `warp`, so the three lines come before the mode question.
- **A page outside the dashboard when there is none.** The first `/weave` on a new repo runs before `warp`, so no dashboard exists yet. Then (and outside a git repo) `loom welcome` writes the same page on its own to `~/.weave/welcome.html`. In a repo weave has set up, it goes into the dashboard as the Start here tab (`.orchestrator/welcome.html`, derived and gitignored, read into `state.js`).
- **Anchors are `#start:<section>`.** A dashboard hash names a tab, so a section is `#start:harness-codex`, `#start:modes` and so on. Topics also accept `hosts` (with `machines`, section 5), `harness` (section 3), and the aliases `claude` and `agy`. An unknown topic is an error that lists the topics.
- **Where each Harness's section goes.** Section 3 holds the Home Harness's section, and section 5 holds the other four, each with its own anchor. A strip of links to all five sits at the top and in section 5. A Home Harness without a section of its own (for example `manual`) gets the strip in section 3 and all five in section 5.
- **Skill-call syntax, as checked on 2026-12-18:**
  - Claude Code: `/weave`.
  - Codex: `$weave` (type `$` to mention a skill; `/skills` lists them). This comes from a summary of its docs page, not a verbatim line, so it is marked to recheck.
  - OpenCode: no slash command for a skill. You mention it (`@weave`, per opencode.ai/docs/skills) or ask for it by name. OpenCode honours `disable-model-invocation`.
  - Hermes: `/weave`, since every installed skill is a slash command. Its docs name no switch like `disable-model-invocation`.
  - Antigravity: `/weave`. It has no such switch either; its one related field, `disable-slash-command`, does the reverse.
- **Machines in the page** come from `hc machine ls --json` with a 5-second limit. Without herdr the page says none.
- **`machines.screenshots` is in `MODE_DEFAULTS`** (3 / 10) and commented in the config, marked v0.21. Nothing reads it yet.
- **The raised limit also gates the passes.** In high mode, the Cited links and Nodes passes run without a yes only when their estimate is at most 5× `confirm_above`. Above that they still ask. `/unravel all guide|detail` asks in both modes, as before.
- **`loom unravel estimate` with no `--level`** uses `unravel.default_level` when that isn't `glance`, so high mode estimates a guide.
- **The mode line** is "Token mode: low · `loom warp --token-mode high` for more detail" while nothing differs from low, with `(not set yet)` on a repo set up before v0.19, and "Token mode: high (more detail) · …" in high mode. Otherwise it names each effective value and the raised limit. It shows in `pattern`, the planning table and the dashboard header.
- **Hub and child.** Inside a child repo loom already works from the hub, so `loom warp --token-mode` run there sets the hub's mode. That is the only mode a child has.
- **`[map] detail` follows the mode** (decided 2026-12-19): high draws the map at `full`. The order is your key, then high mode's `full`, then the detail the map was drawn at, then `standard`, so in low mode an existing map keeps its stamp as before. New configs carry the key commented out. The `detail = "standard"` line warp wrote before v0.19 counts as loom's default, not a choice: `warp` and `rethread` comment it out when they add the mode, and `warp --token-mode` does when it changes it. A line you wrote yourself wins.
- **`token_mode`, top-level** (decided 2026-12-19), with `loom warp --token-mode low|high`. The name says what the choice costs. What high buys is said wherever the mode shows: the question ("high to spend more tokens for more detail"), the config comment, `Token mode: high (more detail)` in `pattern` and the welcome's table heading.
- **Decided for this build** (still open, listed in the PR): the per-feature key names are the proposal's.

