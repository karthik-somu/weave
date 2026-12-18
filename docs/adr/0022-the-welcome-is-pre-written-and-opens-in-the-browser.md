# The welcome is pre-written, filled in by loom and opened in the browser, never generated

**Status:** accepted, to be built in v0.19 (decided in a grilling session on 2026-12-18). Details are in `docs/proposals/token-modes-and-welcome.md`.

A newcomer today sees `install.sh` print `linked …` lines. Then `loom warp` creates `config.toml` and an agent-instructions block without saying how weave works. Help lives in `loom help` and a 300-line README. Each Harness also calls the skills differently and supports different dispatch routes, so "how to use it" depends on where you run it.

A model could explain all this, but text a model reads aloud costs tokens twice, once to read it and once to write it, and the result changes from run to run.

**So the welcome is pre-written text that ships with weave. loom fills in the facts it detects, then opens it in the user's own browser as the dashboard's Start here tab. The model never reads it.**

- **Files.** The text lives in `skills/weave/reference/welcome/`:
  - `weave.md`, shared by every Harness
  - one file per Harness: `claude-code.md`, `codex.md`, `opencode.md`, `hermes.md`, `antigravity.md`
- **Facts by template.** loom substitutes only what it already detects for free: installed Harnesses, running Hosts, Machines from `hc machine ls` (ADR-0023) and the token mode (ADR-0021). No model writes any part of the page.
- **Your Harness first.** The page shows the Home Harness's section at the top, with the others below. Every section has its own anchor, and the page links between them, so you can click across to any Harness.
- **Sections, in order:**
  1. What weave does: plan (`/weave`), act (`/weave-run`), understand (`/unravel`).
  2. A typical loop, from objective to Tickets to workers to review to `bind`.
  3. Your Harness: how to call the skills, which dispatch routes work from it, and what it does best.
  4. Token modes and the per-feature keys.
  5. Other Harnesses, Hosts and Machines.
  6. House rules: state changes only through `loom`; `STATE.json` and the dashboard are rebuilt; plans weave didn't write are read-only.
  7. Links into the README.
- **When it opens.** It opens once per computer, on the first `/weave` or `/unravel` ever. loom keeps a marker in `~/.weave/`. The chat gets three fixed lines that loom prints: what weave is, the three commands, and that the page is open. Then comes the token-mode question.
  - A repo that is new on a computer that has already seen the welcome gets only the mode question.
- **Opening it again.** `loom welcome [topic]` opens it again. So does a fourth user-typed skill, `/weave-help`, which uses `disable-model-invocation: true` like the others:
  - `/weave-help` with no topic opens the page at the section for the Harness you're in.
  - `/weave-help <topic>` (for example `codex` or `machines`) opens that section.
- **`install.sh`** ends with a short fixed message: which Harness folders got the skills, the first command to type in each one, and that the full welcome opens on first use.
- **Kept honest.** A unit test checks every command, flag and config key the welcome files name against `loom help` and the default config, like the test that checks role files against `collect` (ADR-0019). A rename then fails CI instead of leaving the welcome out of date.

## Considered options

- **The model explains weave on first run.** It costs about 1–2k tokens each time, the text changes between runs, and weak models get details wrong.
- **The model pastes a Markdown file into chat.** It is the same text every time, but it still passes through the model's context twice.
- **Only a better README.** People don't read a 300-line README before typing `/weave`, and it can't put the reader's own Harness first or list what is installed on their computer.
- **Shown on every repo's first run.** The welcome is about weave, not about one repo. Once per computer is enough. `/weave-help` brings it back.
- **`/weave help` as an argument.** It would clash with an objective that starts with "help". A separate skill keeps `/weave <objective>` unambiguous and matches the hyphenated command names.
