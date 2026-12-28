---
name: weave-help
description: Open weave's Start here page in the browser, at your Harness's section or a topic's. /weave-help [topic]
argument-hint: "[claude-code | codex | opencode | hermes | antigravity | modes | machines | rules | loop | pause | move | status | docker | repos]"
disable-model-invocation: true
---

# Weave: help

Run `python3 "<this skill's base directory>/scripts/loom.py" welcome <topic>` (`python` where there is no `python3`), leaving out `<topic>` when none was given. Pass on the line it prints and nothing else. Don't read the page or the files under `reference/welcome/`: the user reads them in the browser.
