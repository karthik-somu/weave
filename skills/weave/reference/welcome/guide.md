## A short guide

Commands that start with a slash are typed in the chat of your agent, as Claude Code writes them (Codex writes `$weave`, Pi `/skill:weave`). Commands that start with `weave` are typed in your own terminal.

| Command | What it is for |
|---|---|
| `/weave` | Plans what you ask for. Alone: what is going on, what waits for you, and the next step |
| `/weave-run` | Builds approved work with you there, and goes on after a pause |
| `/weave-autorun` | Works through approved work with nobody there |
| `/weave-pause` | Starts nothing new |
| `/weave-move` | Another app or computer |
| `/unravel` | Explains how the code is built |
| `/weave-map` | Shows the Features and the code as a map |
| `/weave-settings` | Shows every setting and changes it |
| `/weave-help` | Opens this guide, and more, in your browser |

**The words used here**

- **agent**: the AI that does the work, such as Claude Code, Codex or Antigravity
- **plan**: your request cut into small pieces of work, each with its tests
- **pull request**: the finished work on GitHub, for you to check and merge
- **Feature**: something your product does, such as signing in
- **plan limit**: what is left of your subscription until it resets
- **autorun**: weave works through approved work with nobody there
- **Test copy**: a second copy of the project, on which nothing can be approved, merged or pushed

**Eight examples**

- **Understand a project you were handed:** `/unravel` → `/weave-map` → `/unravel <part> guide`
  - You see an explanation, then a map, then one part in depth. You decide which part to look into.
- **Add something:** `/weave add a login page` → say yes → `/weave-run`
  - You see questions, then a plan, then a pull request. You decide whether to approve the plan and to merge.
- **Fix a bug:** `/weave the total is wrong when the cart is empty` → `/weave-run`
  - You see the cause and the planned fix. You decide whether to approve it.
- **Let it work while you sleep:** `/weave <what you want>` → say yes to the plan → `/weave-autorun` → in the morning, `/weave`
  - You see what is done and what waits for you. You decide when it starts, and about what waits.
- **Use up the week's plan limit:** plan a few things with `/weave` → `/weave-autorun week`
  - You see when it would start: late enough to leave you room, early enough to finish. You decide whether it may.
- **Come back after a break:** `/weave` → `/weave-run`
  - You see where things stand. You decide whether to go on.
- **Test on another computer:** `/weave-move` → "test there" → go on working here
  - You see what would be copied there, or one command to run yourself. You decide what goes along.
- **Keep secrets from agents:** `weave settings secrets on` → from then on `/weave-autorun` works in that project too
  - You see the files and names that would be hidden from agents. You decide whether to hide them.
