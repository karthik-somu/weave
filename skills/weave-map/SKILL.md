---
name: weave-map
description: Show the Features and the code as a map. /weave-map refreshes it by code and opens it; standard or full has a model draw it again.
argument-hint: "[standard | full]"
disable-model-invocation: true
---

# Weave: map

`weave` below means `python3 "<this skill's base directory>/scripts/loom.py"` (`python` where there is no `python3`). [mapper.md](../unravel/reference/mapper.md) says how a map is drawn; where it writes `loom`, that is the same script.

## No word

Uses none of the plan limit.

1. Run `weave refresh`. It brings the map up to date by code. Report what it changed, and don't start on what it leaves for a model.
2. Run `weave map`. It opens the map in the user's browser, the Features view first. Pass on the line it prints.

With no map yet, say that `/weave-map standard` draws one.

## `standard`

A model draws the map again: at most 12 parts, a light outline. It uses some of the plan limit, and typing the word is the user's yes.

1. Follow mapper.md with Detail `standard`, the Weave map only. Over a map that is there, draw the parts again in its tables, and keep the rows and words the user wrote.
2. End with `weave map draw --detail standard`, then open it with `weave map`.

## `full`

The deep dive: every part, a deeper outline, links that code alone can't find (each with the lines that show it), where things run, and words on the links. It uses the most of the plan limit.

1. First show the estimate. No command gives one total, so call it rough:
   - drawing: 150,000 to 250,000 tokens, two to three times a standard map;
   - plus the tokens of the `cited links:` and `nodes:` lines that `weave status` prints, when it prints them. With no map yet, those can't be estimated: say so.
2. Ask whether to go ahead, and wait for a yes. Without one, do nothing more.
3. On a yes, follow mapper.md with Detail `full`: the parts, then its steps for words on the links, for links code can't see (`weave map draw --cited`) and for where things run (`weave map draw --nodes`). The yes covers these; skip one that the project's settings have switched off.
4. End with `weave map draw --detail full`, then open it with `weave map`.

For the inside of each part, point to `/unravel all detail`.
