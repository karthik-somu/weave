"""news: which Telegram news is sent, and how it reads (v0.34). Standard library only.

Plain functions: from what a run has recorded, the time and the user's choices (`short` and `quiet`),
it works out which messages to send now. It sends nothing itself.
"""
from __future__ import annotations

import datetime as dt
import re

import system

MAX_LENGTH = 300
JOIN_SECONDS = 300
MAX_PROJECT = 60  # so that a long project name leaves room for the number
MIN_TITLE = 4  # a title with less room than this is left out
DEFAULT_QUIET = "22:00-07:00"
DEFAULT_SHORT = False
KINDS = ("needs_you", "stopped", "finished")

_QUIET_RE = re.compile(r"^(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})$")

_KIND_LABEL = {
    "needs_you": "needs you",
    "stopped": "stopped",
    "finished": "finished",
}

_DASH = " — "
_FINISHED_REASON = "every ticket in the queue is done"
_STOPPED_WORDS = ("fail", "error", "problem", "crash", "couldn't", "could not", "broke", "missing", "stopped because")


def _resolve_tz(tz) -> dt.tzinfo | None:
    if tz is None or isinstance(tz, dt.tzinfo):
        return tz
    if isinstance(tz, str):
        zone = system.zone(tz)
        if zone is None:
            raise ValueError(f"unknown time zone: {tz!r}")
        return zone
    raise ValueError(f"unsupported time zone: {tz!r}")


def _to_datetime(value, tz=None) -> dt.datetime:
    """The moment in the zone `tz`. Without one it is this computer's own time, by the rules of that date, not of today."""
    zone = _resolve_tz(tz)
    if isinstance(value, (int, float)):
        moment = dt.datetime.fromtimestamp(float(value), tz=dt.timezone.utc)
    elif isinstance(value, dt.datetime):
        moment = value
    elif isinstance(value, str):
        moment = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        raise ValueError(f"unsupported time value: {value!r}")
    if moment.tzinfo is None and zone is not None:
        return moment.replace(tzinfo=zone)
    return moment.astimezone(zone)


def parse_quiet(quiet: str | bool | None) -> tuple[int, int] | None:
    """Parse a quiet-hours setting like '22:00-07:00' or 'off'."""
    if quiet is None or quiet is False:
        return None
    if isinstance(quiet, bool):
        raise ValueError("quiet takes 'HH:MM-HH:MM' or 'off'")
    text = str(quiet).strip().lower()
    if not text or text in ("off", "none", "false"):
        return None
    m = _QUIET_RE.match(text)
    if not m:
        raise ValueError(f"invalid quiet hours {quiet!r}; use HH:MM-HH:MM or off")
    sh, sm, eh, em = (int(x) for x in m.groups())
    if not (0 <= sh <= 23 and 0 <= sm <= 59 and 0 <= eh <= 23 and 0 <= em <= 59):
        raise ValueError(f"invalid quiet hours {quiet!r}; hours 00-23, minutes 00-59")
    start, end = sh * 60 + sm, eh * 60 + em
    return None if start == end else (start, end)


def in_quiet(now, quiet: str | bool | None = DEFAULT_QUIET, tz=None) -> bool:
    """True when `now` falls inside the quiet-hours window in local wall-clock time."""
    window = parse_quiet(quiet)
    if window is None:
        return False
    local = _to_datetime(now, tz=tz)
    cur = local.hour * 60 + local.minute
    start, end = window
    if start < end:
        return start <= cur < end
    return cur >= start or cur < end


def _met_quiet(at: float, now_ts: float, quiet: str | bool | None, tz=None) -> bool:
    """True when quiet hours held at `at`, or began between then and now."""
    window = parse_quiet(quiet)
    if window is None:
        return False
    if in_quiet(at, quiet=quiet, tz=tz):
        return True
    since, until = (_to_datetime(t, tz=tz).replace(tzinfo=None) for t in (at, now_ts))
    begins = since.replace(hour=window[0] // 60, minute=window[0] % 60, second=0, microsecond=0)
    if begins < since:
        begins += dt.timedelta(days=1)
    return begins <= until


def _timestamp(value, fallback: float = 0.0, tz=None) -> float:
    if value is None or value == "":
        return fallback
    return _to_datetime(value, tz=tz).timestamp()


def _recorded_at(event: dict):
    """The event's own time as it was written, or None."""
    return next((event[name] for name in ("at", "ts") if event.get(name) not in (None, "")), None)


def _classify(event: dict) -> str | None:
    raw_kind = str(event.get("kind") or "").strip().lower()
    if raw_kind:
        return raw_kind if raw_kind in KINDS else None

    ev = str(event.get("ev") or "").strip().lower()
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    if ev == "transition":
        to_state = str(data.get("to") or "").upper()
        detail = str(data.get("reason") or data.get("note") or "").lower()
        if to_state == "BLOCKED" and ("parked" in detail or "rework limit reached" in detail):
            return "needs_you"
        return None
    if ev == "queue-end":
        reason = str(data.get("reason") or "").strip().lower()
        if reason == _FINISHED_REASON:
            return "finished"
        if any(word in reason for word in _STOPPED_WORDS):
            return "stopped"
        return None
    return None


def _item_key(event: dict, kind: str, project: str, title: str, at: float) -> str:
    """What makes this news the same news. An event with neither an id nor a time is one piece of news, whenever it is told."""
    if event.get("id") is not None and str(event.get("id")).strip():
        return str(event["id"]).strip()
    ev = str(event.get("ev") or kind).strip().lower()
    ticket = str(event.get("ticket") or "").strip()
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    detail = str(data.get("reason") or data.get("note") or event.get("reason") or "").strip()
    moment = "" if _recorded_at(event) is None else f"{at:.6f}"
    return f"{kind}:{ev}:{moment}:{project}:{ticket}:{detail or title}"


def _one_line(text) -> str:
    """The words as they are, with each line break as a space."""
    return " ".join(str(text or "").splitlines()).strip()


def _cut(text: str, limit: int) -> str:
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    if limit == 1:
        return "…"
    return text[: limit - 1].rstrip() + "…"


def _target(value) -> tuple[str, str] | str:
    """What a caller points at: `(project, ticket)`, or a bare Ticket or event id."""
    if isinstance(value, (tuple, list)) and len(value) == 2:
        return _one_line(value[0]) or "weave", str(value[1] or "").strip()
    return str(value or "").strip()


def _question_index(questions: dict[int, object] | None) -> dict[object, int | None]:
    """Turn {number: target} into {target: number}. A target with two numbers has None: nobody can tell which is meant."""
    out: dict[object, int | None] = {}
    for num, value in (questions or {}).items():
        target = _target(value)
        if _is_number(num) and target:
            out[target] = None if target in out else num
    return out


def _is_number(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _look_up(table: dict, item: dict, projects: dict[str, set[str]], default_project: str):
    """What `table` says about the item: by (project, ticket), by its id, or by the bare Ticket id.

    The same Ticket id can be in two repos. A bare one then means the caller's own project, and nothing for any other."""
    ticket = item["ticket"]
    for target in ((item["project"], ticket), item["id"]):
        if target in table:
            return table[target]
    if ticket and (item["project"] == default_project or projects.get(ticket, set()) <= {item["project"]}):
        return table.get(ticket)
    return None


def _normalize(event: dict, default_at: float, *, tz=None, default_project: str = "weave") -> dict | None:
    if not isinstance(event, dict):
        return None
    kind = _classify(event)
    if kind not in KINDS:
        return None
    project = _one_line(event.get("project")) or default_project
    title = _one_line(event.get("title"))
    at = _timestamp(_recorded_at(event), default_at, tz=tz)
    number = event.get("number") if kind == "needs_you" and _is_number(event.get("number")) else None
    return {
        "id": _item_key(event, kind, project, title, at),
        "kind": kind,
        "project": project,
        "title": title,
        "ticket": str(event.get("ticket") or "").strip(),
        "at": at,
        "number": number,
        "own": [name for name, value in (("title", title), ("number", number)) if value],
        "settled": bool(event.get("settled")),
    }


def _short_part(kind: str, count: int) -> str:
    if kind == "needs_you":
        return f"{count} question waits" if count == 1 else f"{count} questions wait"
    if kind == "stopped":
        return f"{count} run stopped" if count == 1 else f"{count} runs stopped"
    return f"{count} run finished" if count == 1 else f"{count} runs finished"


def _group_within_window(items: list[dict]) -> list[list[dict]]:
    if not items:
        return []
    groups: list[list[dict]] = [[items[0]]]
    start = items[0]["at"]
    for item in items[1:]:
        if item["at"] - start <= JOIN_SECONDS:
            groups[-1].append(item)
        else:
            groups.append([item])
            start = item["at"]
    return groups


def _label(item: dict) -> str:
    if item["kind"] == "needs_you" and item.get("number"):
        return f"question #{item['number']}"
    return _KIND_LABEL[item["kind"]]


def _share_room(titles: list[str], room: int) -> list[str]:
    """The titles, each with its dash, in `room` characters: short ones stay whole and the long ones share what is left."""
    out = [""] * len(titles)
    todo = sorted((i for i, title in enumerate(titles) if title), key=lambda i: len(titles[i]))
    while todo:
        share = room // len(todo) - len(_DASH)
        i = todo.pop(0)
        if share >= min(len(titles[i]), MIN_TITLE):
            out[i] = _DASH + _cut(titles[i], share)
            room -= len(out[i])
    return out


def _compose(items: list[dict], *, short: bool = DEFAULT_SHORT) -> tuple[str, int]:
    """One message about the items, and how many of them it tells about, counted from the first.

    Titles are shortened before an item is left out. What is left out is counted in the message and not yet told."""
    if short:
        parts = [_short_part(k, n) for k in KINDS if (n := sum(item["kind"] == k for item in items))]
        return "weave: " + "; ".join(parts), len(items)

    projects = [_cut(item["project"], MAX_PROJECT) for item in items]
    if len({item["project"] for item in items}) == 1:
        prefix, heads = f"{projects[0]}: ", [_label(item) for item in items]
    else:
        prefix, heads = "", [f"{name}: {_label(item)}" for name, item in zip(projects, items)]

    for count in range(len(items), 0, -1):
        left = len(items) - count
        tail = f"; +{left} more" if left else ""
        room = MAX_LENGTH - len(prefix + "; ".join(heads[:count]) + tail)
        if room >= 0:
            break
    titles = _share_room([item["title"] for item in items[:count]], room)
    return prefix + "; ".join(head + title for head, title in zip(heads, titles)) + tail, count


def _unparked_times(
    events,
    default_at: float,
    *,
    tz=None,
    default_project: str = "weave",
) -> dict[tuple[str, str], float]:
    """Return latest timestamp per (project, Ticket) for recorded transitions leaving BLOCKED."""
    out: dict[tuple[str, str], float] = {}
    for raw in events or ():
        if not isinstance(raw, dict):
            continue
        if str(raw.get("ev") or "").strip().lower() != "transition":
            continue
        data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
        if str(data.get("frm") or "").upper() != "BLOCKED":
            continue
        if str(data.get("to") or "").upper() == "BLOCKED":
            continue
        ticket = str(raw.get("ticket") or "").strip()
        if not ticket:
            continue
        project = _one_line(raw.get("project")) or default_project
        at = _timestamp(_recorded_at(raw), default_at, tz=tz)
        key = (project, ticket)
        if key not in out or at > out[key]:
            out[key] = at
    return out


def decide(
    events,
    now,
    *,
    state: dict | None = None,
    short: bool = DEFAULT_SHORT,
    quiet: str | bool | None = DEFAULT_QUIET,
    tz=None,
    settled=None,
    questions: dict[int, object] | None = None,
    project: str | None = None,
    titles: dict[object, str] | None = None,
    most: int | None = None,
) -> tuple[list[str], dict]:
    """Work out which Telegram messages to send now from recorded run events.

    Returns the messages and the state for the next call. News that waits is in `state["pending"]`: held for the quiet hours
    or for what may join it, or because one message had no room for it. Go on calling until that list is empty.
    `most` is how many messages to give at once; the rest waits. Who sends them one by one keeps each state only once its
    message has arrived, so that nothing is lost while Telegram is away.

    `project` is for events that don't name theirs. `questions` ({number: target}), `titles` ({target: title}) and `settled`
    (targets) point at a Ticket as `(project, ticket)`. A bare Ticket id does where only one project has it.
    An event with neither an `id` nor a time is told once ever: give a time to what can happen again."""
    now_ts = _timestamp(now, tz=tz)
    prev = state if isinstance(state, dict) else {}
    sent = list(prev.get("sent") or [])
    sent_set = set(sent)
    home = _one_line(project) or "weave"
    settled_at = dict.fromkeys(map(_target, settled or ()), True)
    event_list = [event for event in events or () if isinstance(event, dict)]
    unparked_at = _unparked_times(event_list, now_ts, tz=tz, default_project=home)

    def _mark_sent(item_id: str) -> None:
        if item_id not in sent_set:
            sent.append(item_id)
            sent_set.add(item_id)

    # Index any pending items from previous calls (quiet hours or 5-minute join window).
    pending_map: dict[str, dict] = {}
    for p in prev.get("pending") or ():
        if isinstance(p, dict) and p.get("id") and p["id"] not in sent_set:
            pending_map[p["id"]] = dict(p)

    # Which projects have a Ticket with this id, and which have a question waiting on one.
    having: dict[str, set[str]] = {}
    asking: dict[str, set[str]] = {}
    for raw in event_list:
        having.setdefault(str(raw.get("ticket") or "").strip(), set()).add(_one_line(raw.get("project")) or home)
    for item in pending_map.values():
        having.setdefault(item["ticket"], set()).add(item["project"])

    def _is_settled(item: dict) -> bool:
        if item["settled"] or _look_up(settled_at, item, having, home):
            return True
        answered = unparked_at.get((item["project"], item["ticket"]))
        return item["kind"] == "needs_you" and answered is not None and answered >= item["at"]

    seen = dict(pending_map)
    for raw in event_list:
        item = _normalize(raw, now_ts, tz=tz, default_project=home)
        if not item:
            continue
        held = pending_map.get(item["id"], {})
        if held and _recorded_at(raw) is None:
            item["at"] = held["at"]
        item["from_quiet"] = bool(held.get("from_quiet"))
        for name in ("title", "number"):
            item[name] = item[name] or held.get(name)
        seen[item["id"]] = item

    for item in seen.values():
        if _is_settled(item):
            pending_map.pop(item["id"], None)
            _mark_sent(item["id"])
            continue
        if item["kind"] == "needs_you":
            asking.setdefault(item["ticket"], set()).add(item["project"])
        if item["id"] not in sent_set:
            pending_map[item["id"]] = item

    title_of = {_target(key): _one_line(title) for key, title in (titles or {}).items()}
    number_of = _question_index(questions)
    for item in pending_map.values():
        if "title" not in item["own"]:
            item["title"] = _look_up(title_of, item, having, home) or item["title"] or ""
        # The numbers may have changed since the last call, so an old one is only kept when the caller gives none.
        if item["kind"] == "needs_you" and "number" not in item["own"] and questions is not None:
            item["number"] = _look_up(number_of, item, asking, home)
        item["from_quiet"] = item["from_quiet"] or _met_quiet(item["at"], now_ts, quiet, tz)

    waiting = sorted(pending_map.values(), key=lambda x: x["at"])
    if in_quiet(now, quiet=quiet, tz=tz):
        return [], {"sent": sent, "pending": waiting}

    messages: list[str] = []
    left: list[dict] = []

    def _tell(items: list[dict]) -> None:
        if most is not None and len(messages) >= most:
            left.extend(items)
            return
        text, count = _compose(items, short=short)
        messages.append(text)
        for item in items[:count]:
            _mark_sent(item["id"])
        left.extend(items[count:])

    # One message for all that met quiet hours, with what came within five minutes after it.
    night_end = max((item["at"] for item in waiting if item["from_quiet"]), default=None)
    night, day = [], []
    for item in waiting:
        joins = item["from_quiet"] or (night_end is not None and item["at"] - night_end <= JOIN_SECONDS)
        (night if joins else day).append(item)

    if night:
        _tell(night)
    for group in _group_within_window(day):
        if now_ts - group[0]["at"] >= JOIN_SECONDS:
            _tell(group)
        else:
            left.extend(group)

    return messages, {"sent": sent, "pending": left}
