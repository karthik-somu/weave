# Proposal: token modes and a pre-written welcome (v0.19)

Status: proposed, not built (ADR-0021, ADR-0022). Every decision here was settled in a grilling session on 2026-12-18. Items marked *open* were not decided and must be settled before the code that depends on them is written.

## The problem

- **Detail costs a separate yes every time.** weave keeps token use low: `/unravel` starts at `glance`, and every paid pass is offered with an estimate. People who want more detail must answer the same offers on every objective, or find and set each key in `config.toml` themselves.
- **Newcomers get no introduction.** `install.sh` prints `linked …` lines. `loom warp` sets the repo up in silence. How to call the skills, and which dispatch routes work, depends on the Harness, and that is spread across a 300-line README.

## Token mode (ADR-0021)

### Asking and storing

- **First run.** `loom warp` asks: "Low token use (default) or high detail?". The skill relays the question; loom prints the two-line explanation, so the wording is fixed.
- **Stored** as `[weave] detail = "low" | "high"` in `config.toml`. `loom warp --detail low|high` changes it, and so does editing the line.
- **Existing repos.** `warp` and `rethread` add `detail = "low"` when the key is missing, and print once: "Token mode: low. `loom warp --detail high` for more detail."
- **Hubs.** In workspace mode the hub's key applies to every child repo (ADR-0011).

### What the mode sets

Each row has its own key. A key the user writes wins over the mode. loom works out each value as **the key if set, else the mode's default**.

| Key (new unless noted) | Low (today) | High |
|---|---|---|
| `unravel.default_level` | `"glance"` | `"guide"` |
| `lenses.cited_links_pass` | `"offer"` | `"run"` |
| `lenses.nodes_pass` | `"offer"` | `"run"` (only when the objective is about where things run) |
| `proof.propose` | `"offer"` | `"size-m"` (proposed on every Size M Ticket) |
| `machines.screenshots` (v0.20) | `3` | `10` |
| `unravel.confirm_above` (exists) | as set | 5× as set |

- **Existing switches still win.** `[lenses] cited_links = "off"`, `[lenses] deployment = "off"`, `[proof] enabled = false` and `[proof] formal` keep their meaning in both modes, so a pass that's switched off never runs.
- **Estimates stay.** A pass that runs without a yes prints its estimate first. Anything above the (raised) `confirm_above` still asks.
- **Gates are untouched:** Reviewer, can-fail, Test authors, Claims, rework limits and `bind`.
- **Shown.** `/weave`'s planning summary and the dashboard header carry one line: "Token mode: low" or "high".

### Open

- *open:* `[map] detail` (`"standard"` or `"full"`) already exists and controls how many Components the mapper draws (full costs 2–3× the mapping tokens). The grilling didn't decide whether high mode sets it to `"full"`. The proposal leaves it unchanged until that's decided.
- *open:* the new table name `[weave]` sits beside the existing top-level `autonomy` key. Moving `detail` to the top level, next to `autonomy`, would avoid a table that holds a single key.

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
  - `warp --detail`, and the first-run question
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
  - **Existing repos:** `warp` on an existing repo adds `detail = "low"` without asking.
  - **Welcome names:** every command, flag and config key named in `reference/welcome/*.md` appears in `loom help` or `DEFAULT_CONFIG`.
  - **Template:** the page has no unfilled `{{…}}` and has one anchor per Harness.
- **Trial** on scratchpad clones of a real repo:
  - a first run on a computer with no marker opens the welcome and asks the mode
  - a second repo asks only the mode
  - `/weave-help` and `/weave-help codex` open the right sections
  - a high-mode `/unravel` with no level gives a guide after printing its estimate
- **Version:** `LOOM_VERSION = "0.19.0"`.
