"""learn_show: `weave status learned`, what past work shows (v0.34, section 3): the numbers of learn.py by model and kind
of work, and what Features cost. It only looks. `weave settings model` is the one command a suggestion names: it puts
another model in the place of one in the project's config. Standard library only."""
from __future__ import annotations

import statistics
from pathlib import Path

import harness as H
import learn
import names
import settings
import system

ENOUGH = 10       # finished Tickets of a kind before weave judges a model
LEAD = 20         # percentage points another model must be ahead, the first time round

ROWS = [("status learned", "", "what past work shows about models, and what Features cost", names.MORE, False),
        ("settings model", "AGENT OLD NEW", "in this project, use the model NEW wherever the agent uses OLD", names.MORE, True)]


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
            out += [f"Consider {other} for {kind} work: {share:.0%} of its Tickets were right the first time ({other_right} of {other_n}), "
                    f"against {right / n:.0%} for {model} ({right} of {n}).",
                    f"  To use {other} for every kind of work where a project uses {model} now, run there: "
                    f"weave settings model {' '.join(map(system.quote, (agent, model, other)))}"]
    return out


def _dollars(values: list[float | None]) -> str:
    """The sum, or unknown when one Ticket has none: a part of a Feature's cost would look like all of it."""
    return "unknown" if None in values else f"${sum(values):.2f}"


def _features(loom, rows: list[dict]) -> list[str]:
    """The Features of this project, and in a group of repos of its other repos, that have finished Tickets."""
    out = []
    for record in [loom, *loom.others()]:
        folder = Path(record.root, ".orchestrator", "features")
        for feature in sorted(p.name for p in folder.glob("*") if p.is_dir()):
            key = learn.feature_key(record.root, feature)
            if some := [r for r in rows if r["feature"] == key]:
                name = f"{record.name}:{feature}" if record.name else feature
                out.append(f"  {name}: cost {_dollars([r['cost'] for r in some])}, estimate {_dollars([r['estimate'] for r in some])}"
                           f" ({len(some)} finished Ticket{'s' if len(some) > 1 else ''} so far)")
    return ["", "What each Feature cost:", *out] if out else []


def _names(cfg: dict, agent: str, model: str) -> tuple[str, dict] | None:
    """The table of `agent` in `cfg`, by the name it has there, and its models, when `model` is one of them."""
    for name, table in H.tables(cfg).items():
        models = table.get("models") if isinstance(table, dict) else None
        if H.canon(name) == H.canon(agent) and isinstance(models, dict) and model in models.values():
            return name, models
    return None


def _use(loom, words: list[str]) -> None:
    """Every use of the model OLD by one agent, in this project's config, becomes NEW."""
    if len(words) != 3 or not learn.NAME.fullmatch(words[2]):
        raise names.Problem("weave settings model takes the agent, the model it uses now and the new one. Nothing was changed")
    agent, old, new = words
    if not loom or not loom.warped:
        raise names.Problem("models belong to a project; run this in one that weave is set up in. Nothing was changed")
    if found := _names(loom.own_cfg, agent, old):
        name, models = found
        settings._write(settings._api(loom), loom, f"harness.{name}.models", {t: new if m == old else m for t, m in models.items()})
        return print(f"{agent} now uses {new} where it used {old}.")
    if loom.hub and _names(loom.hub.own_cfg, agent, old):
        raise names.Problem(f"the model {old} for {agent} is named in the group's config; run this in the group's folder, "
                            f"{system.quote(loom.hub.root)}. Nothing was changed")
    raise names.Problem(f"this project's config does not name the model {old} for {agent}. Nothing was changed")


def command(loom, args: list[str]) -> None:
    if args[:2] == ["settings", "model"]:
        return _use(loom, args[2:])
    if args[2:]:
        raise names.Problem(f"`weave status learned` takes nothing after it, and got: {' '.join(args[2:])}")
    loom = loom if loom and loom.warped else None
    rows = learn.rows(loom.root if loom else None)
    out = _table(rows) + (_features(loom, rows) if loom else [])
    none = (f"Finished Tickets: {len(rows)}, but none with a known model and kind of work, so there are no numbers by model."
            if rows else "No numbers yet: weave shows them once a Ticket is finished.")
    print("\n".join(out).lstrip("\n") or none)
