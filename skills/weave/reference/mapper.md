# Drawing the Map

The Map is `.orchestrator/MAP.md`. It describes the repo's architecture as Components and the edges between them. It is committed, so one drawing serves every later Session.

## Orchestrator: who draws it

- **native tier**: dispatch one sub-agent. Use the `standard` tier for a first drawing and `fast` for a refresh. Its prompt is: "Follow `<this file's path>`. `loom` is `python3 <loom path>`. Detail: `<standard|full>`." When it reports back, run `loom draft` yourself to confirm the Map passes.
- **sequential or manual tier**: follow the steps below yourself.

## Mapper: steps

Write only `.orchestrator/MAP.md`. Read everything else, change nothing else.

1. **Outline.** Run `loom draft --outline` (add `--detail full` when asked for full detail). It prints folders with file counts, entry points and manifests, and imports between folders. When a Map already exists, it also prints the Map's drift and the new files nothing covers.
2. **Read sparingly.** Read the README, the manifests and the entry points the outline names. Open other files only when a folder's role is unclear from its name and its imports. **Refresh**: read the existing Map, then only the new and unmapped files.
3. **Write.** On a first drawing, run `loom draft --new` to get the template, then fill it in:
   - **Overview**: one paragraph on what the repo is and how a request or command flows through it.
   - **Components**: group code by responsibility, not by folder. Use the repo's own names, from `GLOSSARY.md` when it exists. Give each a one-line purpose and backticked path globs (`src/api/**`). At `standard` detail, keep to at most 12. Put tests with the code they test.
   - **Edges**: `From` depends on `To` (it calls it, imports it, or reads its data). Label an edge only when the mechanism matters: `HTTP`, `SQL`, `queue`, `CLI`.
   - **Refresh**: keep the Components that still fit. Add or extend Components to cover new code, and remove the ones whose code is gone.
4. **Validate.** Run `loom draft`, fix every error it lists, and run it again until it passes. It regenerates the Mermaid diagram itself, so edit the tables only. Resolve any "belong to no Component" warning that names source code. Config files, assets and other incidental files may stay unmapped.

Done when `loom draft` passes and every source folder belongs to a Component. Reply in one line: the number of Components, plus anything you were unsure how to group.
