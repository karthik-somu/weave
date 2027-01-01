"""welcome: the pre-written Start here page (ADR-0022).

The text lives in `reference/welcome/*.md`; `guide.md` is the short guide, which the README shows as well. loom fills `{{…}}` placeholders by plain string substitution
from facts it already detects (installed Harnesses, Hosts, Machines from `hc machine ls`, the token mode)
and turns the small Markdown subset those files use into HTML. No model reads or writes any of it.
"""
from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
from pathlib import Path

import textio as T

DIR = Path(__file__).resolve().parent.parent / "reference" / "welcome"
HARNESSES = ("claude-code", "codex", "opencode", "hermes", "antigravity", "cursor", "grok", "pi")
TITLES = {"claude-code": "Claude Code", "codex": "Codex", "opencode": "OpenCode", "hermes": "Hermes",
          "antigravity": "Antigravity", "cursor": "Cursor", "grok": "Grok Build", "pi": "Pi"}
# How a user calls a skill named `s` in each Harness; checked against each Harness's docs on 2026-12-18 (Cursor, Grok, Pi: 2026-12-22)
CALL = {"claude-code": "/{s}", "codex": "${s}", "opencode": "@{s}", "hermes": "/{s}", "antigravity": "/{s}",
        "cursor": "/{s}", "grok": "/{s}", "pi": "/skill:{s}"}
TOPICS = {"modes": "modes", "machines": "others", "hosts": "others", "rules": "rules", "loop": "loop",
          "start": "what", "harness": "harness", "pause": "pause", "move": "move", "status": "status", "docker": "docker",
          "repos": "repos"}
ALIASES = {"claude": "claude-code", "claudecode": "claude-code", "agy": "antigravity", "gemini": "antigravity",
           "grok-build": "grok"}
PLACEHOLDER = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")


def call(harness: str, skill: str) -> str:
    return CALL.get(harness, "/{s}").format(s=skill)


def anchor(topic: str | None, home: str) -> str:
    """The section a topic opens at; no topic opens the Home Harness's section."""
    t = (topic or "").strip().lower()
    t = ALIASES.get(t, t)
    if not t:
        return f"harness-{home}" if home in HARNESSES else "harness"
    if t in HARNESSES:
        return f"harness-{t}"
    if t in TOPICS:
        return TOPICS[t]
    raise ValueError(f"no welcome topic '{topic}'; topics: {', '.join(HARNESSES + tuple(sorted(TOPICS)))}")


def machines() -> list[str]:
    """Machine names from herdr's `hc machine ls --json` (ADR-0023); empty when herdr isn't installed."""
    exe = shutil.which("hc")
    if not exe:
        return []
    try:
        r = subprocess.run([exe, "machine", "ls", "--json"], capture_output=True, **T.TEXT, timeout=5)
        data = json.loads(r.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return []
    out = []
    for m in data.get("machines", []) if isinstance(data, dict) else []:
        if isinstance(m, dict):
            out.append(str(m.get("name") or m.get("id") or "?"))
        elif isinstance(m, str):
            out.append(m)
    return out


def fill(text: str, facts: dict[str, str]) -> str:
    def sub(m: re.Match) -> str:
        if m[1] not in facts:
            raise KeyError(f"welcome placeholder {{{{{m[1]}}}}} has no value")
        return facts[m[1]]
    return PLACEHOLDER.sub(sub, text)


# ---------------------------------------------------------------- a small Markdown subset

HEAD_RE = re.compile(r"^(#{1,4})\s+(.*?)\s*(?:\{#([a-z0-9-]+)\})?\s*$")


def inline(s: str) -> str:
    s = html.escape(s, quote=False)
    s = re.sub(r"`([^`]+)`", lambda m: f"<code>{m[1]}</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", lambda m: f'<a href="{html.escape(m[2])}">{m[1]}</a>', s)
    return s


def to_html(md: str) -> str:
    out: list[str] = []
    para: list[str] = []
    lists: list[int] = []  # indent of each open <ul>
    lines = md.splitlines()
    i = 0

    def close_para():
        if para:
            out.append(f"<p>{inline(' '.join(para))}</p>")
            para.clear()

    def close_lists(to: int = -1):
        while lists and lists[-1] > to:
            lists.pop()
            out.append("</li></ul>")

    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            close_para(); close_lists()
            j = i + 1
            while j < len(lines) and not lines[j].startswith("```"):
                j += 1
            out.append("<pre><code>" + html.escape("\n".join(lines[i + 1:j])) + "</code></pre>")
            i = j + 1
            continue
        if (m := HEAD_RE.match(line)):
            close_para(); close_lists()
            n = len(m[1]) + 1
            out.append(f"<h{n}" + (f' id="{m[3]}"' if m[3] else "") + f">{inline(m[2])}</h{n}>")
        elif line.lstrip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|[\s:|-]+\|\s*$", lines[i + 1]):
            close_para(); close_lists()
            cells = lambda l: [c.strip() for c in l.strip().strip("|").split("|")]  # noqa: E731
            out.append("<table><tr>" + "".join(f"<th>{inline(c)}</th>" for c in cells(line)) + "</tr>")
            i += 2
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                out.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in cells(lines[i])) + "</tr>")
                i += 1
            out.append("</table>")
            continue
        elif (m := re.match(r"^(\s*)[-*]\s+(.*)$", line)):
            close_para()
            ind = len(m[1])
            if lists and ind > lists[-1]:
                out.append("<ul>"); lists.append(ind)
            else:
                close_lists(ind)
                if lists and lists[-1] == ind:
                    out.append("</li>")
                else:
                    out.append("<ul>"); lists.append(ind)
            out.append(f"<li>{inline(m[2])}")
        elif not line.strip():
            close_para()
            if not (i + 1 < len(lines) and re.match(r"^\s*[-*]\s+", lines[i + 1])):
                close_lists()
        elif lists and line.startswith(" "):
            out[-1] += " " + inline(line.strip())
        else:
            close_lists()
            para.append(line.strip())
        i += 1
    close_para(); close_lists()
    return "\n".join(out)


# ---------------------------------------------------------------- the page

def facts(home: str, installed: list[str], hosts: list[tuple[str, str]], mode: str, readme: str,
          machine_names: list[str] | None = None) -> dict[str, str]:
    known = [h for h in installed if h in HARNESSES]
    others = [h for h in installed if h not in HARNESSES]
    ms = machine_names if machine_names is not None else machines()
    return {
        "home": TITLES.get(home, home),
        "mode": mode,
        "weave": call(home, "weave"), "weave_run": call(home, "weave-run"), "unravel": call(home, "unravel"),
        "weave_help": call(home, "weave-help"), "weave_pause": call(home, "weave-pause"), "weave_move": call(home, "weave-move"),
        "harnesses": ", ".join(TITLES.get(h, h) for h in known + others) or "none found on PATH",
        "hosts": "; ".join(f"{t}: {s}" for t, s in hosts) or "none listed in `[run] hosts`",
        "machines": ", ".join(ms) if ms else "none (herdr's `hc machine ls` lists none, or herdr isn't installed)",
        "readme": readme,
    }


def sections(home: str, f: dict[str, str]) -> str:
    """The whole page as HTML: shared sections from weave.md, the Home Harness's section 3, the others in 5."""
    shared = fill(T.read(DIR / "weave.md"), f)
    order = ([home] if home in HARNESSES else []) + [h for h in HARNESSES if h != home]
    nav = " · ".join(f"[{TITLES[h]}](#start:harness-{h})" + (" (yours)" if h == home else "") for h in HARNESSES)

    def part(h: str) -> str:
        body = fill(T.read(DIR / f"{h}.md"), dict(f, here=TITLES[h], w=call(h, "weave"),
                                                         wr=call(h, "weave-run"), u=call(h, "unravel"),
                                                         wh=call(h, "weave-help")))
        return f"### {TITLES[h]} {{#harness-{h}}}\n\n{body.strip()}\n"
    yours = part(order[0]) if home in HARNESSES else \
        f"weave has no section for {f['home']}. Pick the agent you use: {nav}.\n"
    rest = "\n".join(part(h) for h in (order[1:] if home in HARNESSES else HARNESSES))
    md = shared.replace("<!-- guide -->", T.read(DIR / "guide.md").strip()) \
        .replace("<!-- harness:yours -->", yours).replace("<!-- harness:others -->", rest) \
        .replace("<!-- harness:nav -->", nav)
    if (left := PLACEHOLDER.search(md)):
        raise KeyError(f"welcome placeholder {left[0]} left unfilled")
    return to_html(md)


STANDALONE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Start here · weave</title>
<style>
:root { --bg: #f7f6f3; --panel: #fff; --ink: #1d1c1a; --muted: #6b6862; --line: #e3e0da; --accent: #7a4fd6; color-scheme: light dark; }
@media (prefers-color-scheme: dark) { :root { --bg: #141413; --panel: #1e1d1b; --ink: #ecebe7; --muted: #9b978f; --line: #34322e; --accent: #a888ef; } }
body { margin: 0; background: var(--bg); color: var(--ink); font: 15px/1.55 ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width: 860px; margin: 0 auto; padding: 16px; }
a { color: var(--accent); } code { font: 13px ui-monospace, SFMono-Regular, Menlo, monospace; }
pre { background: var(--panel); border: 1px solid var(--line); border-radius: 8px; padding: 10px; overflow-x: auto; }
table { border-collapse: collapse; width: 100%; } th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line); vertical-align: top; }
h3 { border-top: 1px solid var(--line); padding-top: 12px; }
</style></head><body><main>
__BODY__
</main>
<script>
// links are written for the dashboard's Start here tab (#start:<id>); here each one is a plain anchor
document.querySelectorAll('a[href^="#start:"]').forEach(a => a.setAttribute("href", "#" + a.getAttribute("href").slice(7)));
</script>
</body></html>
"""


def standalone(body: str) -> str:
    return STANDALONE.replace("__BODY__", body)
