"""The dashboard's Settings tab: every setting by topic, for viewing only (v0.34, docs/proposals/v0-34.md, section 5).

`of(root)` gives the tab's HTML, which `tapestry.py` puts into state.js. It is made from `settings.every()` and has nothing
that changes a setting. Each value is cleaned of secrets, so only their names are ever in it.
"""
from __future__ import annotations

import sys
from html import escape
from pathlib import Path


def of(root: str) -> str:
    """The tab for the project in `root`, or '' where weave is not set up."""
    if not root or not (Path(root) / ".orchestrator" / "config.toml").exists():
        return ""
    import settings as S  # here, since loom loads tapestry before all that settings needs
    main = sys.modules.get("__main__")
    api = main if hasattr(main, "DEFAULT_CONFIG") else __import__("loom")
    loom = api.Loom(root=Path(root))
    items = loom.clean_obj([{"key": s.key, "topic": s.topic, "level": s.level, "value": S._shown(s.value),
                             "default": "(default)" if s.value == s.default else f"(default: {S._shown(s.default)})",
                             "meaning": s.meaning, "how": s.how} for s in S.every(loom)])
    return render(items)


def render(items: list[dict]) -> str:
    out = ['<p class="muted">For viewing only. To change a setting, ask <code>/weave-settings</code> or type its command in a terminal.</p>'
           '<div class="mapctl"><input id="setq" type="search" placeholder="Search by name or meaning…" aria-label="Search the settings"></div>'
           '<p class="muted" id="setnone" hidden>No setting matches.</p>']
    for topic in dict.fromkeys(x["topic"] for x in items):
        mine = [x for x in items if x["topic"] == topic]
        common = [x for x in mine if x["level"] == "common"]
        rest = [x for x in mine if x["level"] != "common"]
        more = f'<details><summary class="muted">{len(rest)} advanced</summary>{_table(rest)}</details>' if rest else ""
        out.append(f'<div class="card settopic"><h3>{escape(topic.capitalize())}</h3>{_table(common)}{more}</div>')
    return "".join(out)


def _table(items: list[dict]) -> str:
    return f'<div class="settable"><table>{"".join(map(_row, items))}</table></div>' if items else ""


def _row(x: dict) -> str:
    e = {k: escape(str(v)) for k, v in x.items()}
    find = escape(f'{x["key"]} {x["meaning"]}'.lower())
    return (f'<tr data-key="{e["key"]}" data-find="{find}"><td><code>{e["key"]}</code><br>{e["meaning"]}</td>'
            f'<td><b>{e["value"]}</b> <span class="muted">{e["default"]}</span></td><td><code>{e["how"]}</code></td></tr>')
