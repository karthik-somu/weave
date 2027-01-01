---
name: weave-pause
description: Pause weave on this project. New Sessions stop starting; running ones finish. /weave-pause ["reason"]
argument-hint: "[reason]"
disable-model-invocation: true
---

# Weave: pause

`weave` below means `python3 "<this skill's base directory>/scripts/loom.py"` (`python` where there is no `python3`); `loom` works as well.

1. Run `weave pause --reason "<the reason the user gave>"`, leaving out `--reason` when they gave none. Pass on weave's lines as written. Don't read Ticket files, notes or logs: weave has listed everything that matters.
2. If weave printed a `question:` line, ask the user that question in weave's words. On a yes, run `weave pause --checkpoint` and pass on its lines. On anything else, do nothing more. The same goes for a Test copy that weave offers to refresh, with the command it names.

Never stop, kill or interrupt a Session, and never commit, stash, reset or clean the user's changes. Pausing only stops new Sessions starting: in a group of repos, for every repo in it; in one of its repos, for that repo. An autorun waits too, and goes on by itself after the resume. `/weave-run` resumes.
