"""learn_show: `weave status learned`, what past work shows (v0.34, section 3): the numbers of learn.py by model and kind
of work. It only looks. Standard library only."""
from __future__ import annotations

import statistics

import learn
import names

ROWS = [("status learned", "", "what past work shows about models, and what Features cost", names.MORE, False)]


def _usually(seconds: list[float]) -> str:
    if not seconds:
        return "usual time unknown"
    minutes = round(statistics.median(seconds) / 60)
    hours, rest = divmod(minutes, 60)
    return f"usually {f'{hours} h {rest} min' if hours else f'{rest} min' if rest else 'under 1 min'}"


def _table(rows: list[dict]) -> list[str]:
    kinds: dict[str, dict[tuple[str, str], list[dict]]] = {}
    for r in rows:
        if r["kind"] and r["model"]:
            kinds.setdefault(r["kind"], {}).setdefault((r["model"], r["agent"]), []).append(r)
    out = []
    for kind, models in sorted(kinds.items()):
        out.append(kind)
        for (model, agent), some in sorted(models.items()):
            right = sum(r["right"] for r in some)
            usual = _usually([r["seconds"] for r in some if r["seconds"] is not None])
            out.append(f"  {model} ({agent}): {len(some)} finished, {right} right the first time ({right / len(some):.0%}), {usual}")
    return out


def command(loom, args: list[str]) -> None:
    print("\n".join(_table(learn.rows(loom.root if loom else None))))
