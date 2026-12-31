---
name: weave-pause
description: Pause weave on this project. New Sessions stop starting; running ones finish. /weave-pause ["reason"]
argument-hint: "[reason]"
disable-model-invocation: true
---

# Weave: pause

`loom` means `python3 "<this skill's base directory>/scripts/loom.py"` (`python` where there is no `python3`).

1. Run `loom tie --reason "<the reason the user gave>"`, leaving out `--reason` when they gave none. Pass on loom's lines as written. Don't read Ticket files, notes or logs: loom has listed everything that matters.
2. If loom printed a `question:` line, ask the user that question in loom's words. On a yes, run `loom tie --checkpoint` and pass on its lines. On anything else, do nothing more.
3. If loom says that a Test copy is behind and offers a refresh, pass that on. On a yes, run the command it named.

Never stop, kill or interrupt a Session, and never commit, stash, reset or clean the user's changes. Pausing only stops new Sessions starting: in a Hub, for every repo under it; in one of its repos, for that repo. An Unattended run waits too, and goes on by itself after the resume. `/weave-run` resumes.
