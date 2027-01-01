---
name: unravel
description: Explain how a repo is built, at the depth you ask for: the Overview, one Component, one Flow, or all; impact names what a change could break. Read-only.
argument-hint: "[<Component> | flow \"<journey>\" | all] [glance | guide | detail] | impact <part>"
disable-model-invocation: true
---

# Unravel

`weave` below means `python3 "<this skill's base directory>/scripts/loom.py"` (`python` where there is no `python3`); `loom` works as well.

Describe how the repo is built, in the code's own terms: what exists, how it connects, where it came from. Write only inside `.orchestrator/`; leave code and commits to the user. When something is out of date, name the files that changed.

## Overview (every run)

1. **First pass.** Run `weave help --open --first`; once per computer it opens the welcome page and prints three lines to pass on as written. If `.orchestrator/weave-map.md` does not exist, ask once: "Map this repo and read its plans? One sub-agent reads it once (standard detail, or full in high token mode; say *full* or *standard* to change it)." On yes, follow [reference/mapper.md](reference/mapper.md). On no, stop.
2. **Read.** `weave status`.
3. **Refresh.** If `status` lists `weave map: stale` or `progress: stale`, or any guide or Flow is out of date, run `weave refresh`. It is free, using code only. Report each change it lists. If it lists items left for a model, show them with its cost estimate and offer one `fast`-tier pass for just those items: the Weave map and progress per [reference/mapper.md](reference/mapper.md), guides and Flows per [reference/unraveler.md](reference/unraveler.md). On no, leave them listed.
4. **Words.** If `weave map draw` or `refresh` says links found by code have no words yet, offer one `fast`-tier pass (background sub-agent on the native tier) that runs `weave map draw --labels` and adds each as an Edges row from caller to callee, labelled with what information moves, in words a non-programmer understands. The same pass proposes better words for the generic labels it lists (`calls`, `uses`, `reports to`, `runs on`); show the user those proposals and write them only on their yes. The words are stored in the map, so they are written once. If they say Components could get Cited links, offer that pass with its estimate the same way (when `status`'s `cited links:` line says the token mode runs it, show the estimate and run it): `weave map draw --cited`, then `weave map draw --cite <file>`, which keeps only proposals whose cited lines check out.
5. **Routing.** On the first pass in a repo weave hasn't set up, ask once: "Add five lines to your agent instructions so agents read the map first and open only the files a task needs?" On yes, `weave map draw --routing`.
6. **Show.** `weave map --if-new` opens the dashboard in the user's own browser; pass on the printed link. Its Weave map has five Lenses (Dependencies, Changes together, Impact, Runs on, Features) on one layout, with a legend. Its Deployment tab draws where things run, one environment at a time, and can sit beside the map with one selection for both.

## By argument

With no level named, use the one `status`'s `Token mode:` line gives for `/unravel with no level`, else `glance`, which is free. Spend tokens only at that level or the one the user names. In high token mode, when an estimate doesn't say to ask, show it and go ahead.

- **No argument.** Report the Overview briefly:
  - the Weave map's Components;
  - one line per Feature, per External plan, and for the progress digest, plus each working Session's note status from `status` (describe it only; `/weave-run` records it);
  - any out-of-date guides or Flows.

  Then name the depths: `/unravel <Component>`, `flow "<journey>"`, `all`, each with `guide` or `detail`. If `status` lists weave work to act on, say that `/weave-run` handles it.
- **`<Component>` (glance).** `weave unravel glance "<Component>"`. Summarise its facts in a few lines and point to the dashboard panel (click the Component).
- **`<Component> guide | detail`.** `weave unravel estimate "<Component>" --level <level>`. If it says to ask, show the estimate and wait for a yes. Then write the guide per [reference/unraveler.md](reference/unraveler.md): one sub-agent at the `standard` tier on the native tier, otherwise yourself.
- **`flow "<journey>"`.** `weave unravel estimate flow`, ask if it says to, then write the Flow per [unraveler.md](reference/unraveler.md).
- **`all`.** `weave unravel glance all` (free), then report one line per Component.
- **`all guide | detail`.** First run `weave unravel estimate all --level <level>`, show the estimate and wait for a yes. Then:
  1. Propose 3–5 Flows, drawn from entry points and plans, and wait for a confirmation.
  2. Write the guides for Components that have code, in parallel sub-agents, up to `run.concurrency` at a time.
  3. Write the Flows.
- **`impact <Component|file>`.** `weave unravel impact <target>` (free) prints what a change reaches, as counts and names. Report them and point to the Impact lens for the evidence. It describes; it never says whether a change is safe.
- **A name that isn't a Component.** List the Components and ask which one was meant.

Finish with what was written, where it lives, and anything `weave unravel stale` lists.
