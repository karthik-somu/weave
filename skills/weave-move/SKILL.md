---
name: weave-move
description: Copy this project to another computer for tests, make another copy the Live one, lend a Change to a copy, or move on to another app. /weave-move [app | computer[:folder] | copy]
argument-hint: "[app | computer[:folder] | copy]"
disable-model-invocation: true
---

# Weave: move

`loom` means `python3 "<this skill's base directory>/scripts/loom.py"` (`python` where there is no `python3`). A project has one **Live copy**, where work goes on, and any number of **Test copies** (ADR-0047). `loom spool --copies` says which one this is and lists the others.

**Find out what the user wants.** A name such as `codex` or `cursor` is another app on this computer: "Another app" in [move.md](../weave/reference/move.md). For a computer, ask with one question, and put the user's default first (`loom spool --to <computer>` prints it; without one, the Move):

- **A copy to test in; the work stays here** → "A Test copy" in [copies.md](../weave/reference/copies.md)
- **Go on there; this copy becomes a Test copy** → with a copy there already, "Go on there" in copies.md. Without one, "A Move" in move.md
- **Build one Change there while I go on here** → "Lend a Change" in copies.md
- **Something with a copy that exists:** refresh, bring its edits in, make it live, remove it → "A copy that exists" in copies.md

Read that section, and follow it.

These are the user's, in their own terminal: a Move's `--go`, `--live`, `--lost`, `--bring`, `--secrets`, `--unpack` and `--undo-rejoin`. When loom says something needs the user's own terminal, give them the command in a code block and stop. Never read, list or print `.env` files, `.orchestrator/carried/` or `.orchestrator/moves/`, and never copy the project any other way. Never stop a Session.
