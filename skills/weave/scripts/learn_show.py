"""learn_show: `weave status learned`, what past work shows (v0.34, section 3): the numbers of learn.py by model and kind
of work. It only looks. Standard library only."""
from __future__ import annotations

import statistics

import learn
import names

ENOUGH = 10       # finished Tickets of a kind before weave judges a model
LEAD = 20         # percentage points another model must be ahead, the first time round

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
    out, advice = [], []
    for kind, models in sorted(kinds.items()):
        out.append(kind)
        for (model, agent), some in sorted(models.items()):
            right = sum(r["right"] for r in some)
            usual = _usually([r["seconds"] for r in some if r["seconds"] is not None])
            early = f", too early to judge (under {ENOUGH})" if len(some) < ENOUGH else ""
            out.append(f"  {model} ({agent}): {len(some)} finished, {right} right the first time ({right / len(some):.0%}), {usual}{early}")
        advice += _suggestions(kind, models)
    return out + advice


def _suggestions(kind: str, models: dict[tuple[str, str], list[dict]]) -> list[str]:
    """For each model with enough Tickets of this kind, the best one of the same agent that is well ahead of it."""
    judged = {who: (sum(r["right"] for r in some), len(some)) for who, some in models.items() if len(some) >= ENOUGH}
    out = []
    for (model, agent), (right, n) in sorted(judged.items()):
        ahead = [(other_right / other_n, other, other_right, other_n) for (other, by), (other_right, other_n) in judged.items()
                 if by == agent and 100 * (other_right * n - right * other_n) >= LEAD * n * other_n]     # whole numbers: exact
        if ahead:
            share, other, other_right, other_n = max(ahead)
            out += [f"Consider {other} for {kind} work: it was right the first time {share:.0%} of the time "
                    f"({other_right} of {other_n}), {model} {right / n:.0%} ({right} of {n}).",
                    f"  To use it wherever you use {model} now: weave settings model {agent} {model} {other}"]
    return out


def command(loom, args: list[str]) -> None:
    print("\n".join(_table(learn.rows(loom.root if loom else None))))
