---
name: weave-move
description: Copy this project to another computer for tests, make another copy the Live one, lend a Change to a copy, or move on to another app. /weave-move [app | computer[:folder] | copy]
argument-hint: "[app | computer[:folder] | copy]"
disable-model-invocation: true
---

# Weave: move

`weave` below means `python3 "<this skill's base directory>/scripts/loom.py"` (`python` where there is no `python3`); `loom` works as well. A project has one **Live copy**, where work goes on, and any number of **Test copies** (ADR-0047). `weave copies` says which one this is and lists the others.

**Find out what the user wants.** A name such as `codex` or `cursor` is another app on this computer: "Another app" in [move.md](../weave/reference/move.md). Something with a copy that exists (refresh, bring its edits in, make it live, remove it) → "A copy that exists" in [copies.md](../weave/reference/copies.md). Otherwise ask one question, "Test there, lend work, or go on there?", with the user's default first (`weave copies move --to <computer>` prints it; without one, go on there):

- **Test there** (the work stays here) → "A Test copy" in copies.md
- **Lend work** (one Change is built there while you go on here) → "Lend a Change" in copies.md
- **Go on there** (this copy becomes a Test copy) → with a copy there already, "Go on there" in copies.md. Without one, "A Move" in move.md

Read that section, and follow it.

These are the user's, in their own terminal: a Move's `--go`, `weave copies live` (with `--lost`), `weave copies bring`, `--secrets`, `weave copies unpack` and `weave copies undo`. When weave says something needs the user's own terminal, give them the command in a code block and stop. Never read, list or print `.env` files, `.orchestrator/carried/` or `.orchestrator/moves/`, and never copy the project any other way. Never stop a Session.
