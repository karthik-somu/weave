# Writing a Component guide or a Flow

Describe how the code is built, in its own terms: what each part does, how a call moves through it, what it talks to. Record facts, not opinions on quality. Write only the one file named below; read everything else.

`weave` is given in your prompt. Every `file:line` you cite must be a real path in the repo. `weave` checks them and lists afterwards the files that change after you write.

## Component guide

1. **Facts.** Run `weave unravel glance "<Component>"`. It prints the Component's parts, largest files, entry points, declarations, dependencies, tests and history, so you don't need to list files yourself.
2. **Read.** Read the entry points and the largest files the facts name, plus anything a step leads to. **Refresh:** run `weave refresh` first. It re-finds cited lines that only moved. Then read the existing guide plus the lines it lists as changed.
3. **Write.** On a first pass, run `weave unravel new guide "<Component>" --level <guide|detail>`, then fill in the template:
   - **Purpose:** one paragraph.
   - **Inside:** the Component's parts (Part | Purpose | Files) and the edges between them.
   - **How a call moves through it:** numbered steps, each citing `file:line`.
   - **Key types and functions:** the 5–15 a newcomer meets first.
   - **Talks to:** the other Weave map Components, with direction and mechanism.
   - **Tests:** what they cover, stated as facts.
   - **Key files** (`detail` level only): one line per file a newcomer should open.

   Leave "Where it came from" and "Diagram" to weave.
4. **Check.** Run `weave unravel check guide "<Component>"`, fix every error it lists, and run it again until it passes.

At `detail` level, also write one Flow for each main journey inside the Component, using `--component "<Component>"`.

## Flow

1. **Trace.** Start from the trigger and follow the code, step by step, until the journey ends.
2. **Write.** Run `weave unravel new flow "<journey title>"` (add `--component "<C>"` for a Flow inside one Component), then fill in:
   - **Trigger:** what starts the journey.
   - **Steps:** a table of # | Component (from the Weave map, or `User` / `External`) | What happens | Where (`file:line`).
   - **Data:** what passes between steps.
3. **Check.** Run `weave unravel check flow <slug>` until it passes.

Done when the check passes. Reply in one line: the file you wrote, and anything you couldn't trace.
