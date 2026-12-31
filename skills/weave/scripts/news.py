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


def _timestamp(value, fallback: float = 0.0, tz=None) -> float:
    if value is None or value == "":
        return fallback
    return _to_datetime(value, tz=tz).timestamp()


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
    if event.get("id") is not None and str(event.get("id")).strip():
        return str(event["id"]).strip()
    ev = str(event.get("ev") or kind).strip().lower()
    ticket = str(event.get("ticket") or "").strip()
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    detail = str(data.get("reason") or data.get("note") or event.get("reason") or "").strip()
    return f"{kind}:{ev}:{at:.6f}:{project}:{ticket}:{detail or title}"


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


def _question_index(questions: dict[int, str] | None) -> dict[str, int]:
    """Invert {number: ticket_or_event_id} to {ticket_or_event_id: number}."""
    out: dict[str, int] = {}
    if not isinstance(questions, dict):
        return out
    for num, target in questions.items():
        if isinstance(num, int) and not isinstance(num, bool) and num > 0 and target:
            out[str(target).strip()] = num
    return out


def _question_number(event: dict, qmap: dict[str, int], key: str, ticket: str) -> int | None:
    val = event.get("number")
    if isinstance(val, int) and not isinstance(val, bool) and val > 0:
        return val
    for candidate in (ticket, key):
        if candidate and candidate in qmap:
            return qmap[candidate]
    return None


def _normalize(
    event: dict,
    default_at: float,
    *,
    tz=None,
    qmap: dict[str, int] | None = None,
    default_project: str | None = None,
    titles: dict[str, str] | None = None,
) -> dict | None:
    if not isinstance(event, dict):
        return None
    kind = _classify(event)
    if kind not in KINDS:
        return None
    raw_project = event.get("project") if event.get("project") else default_project
    project = _one_line(raw_project) or "weave"
    ticket = str(event.get("ticket") or "").strip()
    raw_title = event.get("title")
    if not raw_title and ticket and isinstance(titles, dict):
        raw_title = titles.get(ticket)
    title = _one_line(raw_title)
    at = _timestamp(event.get("at", event.get("ts")), default_at, tz=tz)
    key = _item_key(event, kind, project, title, at)
    number = _question_number(event, qmap or {}, key, ticket) if kind == "needs_you" else None
    return {
        "id": key,
        "kind": kind,
        "project": project,
        "title": title,
        "ticket": ticket,
        "at": at,
        "number": number,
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
    default_project: str | None = None,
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
        raw_project = raw.get("project") if raw.get("project") else default_project
        project = _one_line(raw_project) or "weave"
        at = _timestamp(raw.get("at", raw.get("ts")), default_at, tz=tz)
        key = (project, ticket)
        if key not in out or at > out[key]:
            out[key] = at
    return out


def _is_settled(
    item: dict,
    settled_set: set[str],
    unparked_at: dict[tuple[str, str], float] | None = None,
    settled_pairs: set[tuple[str, str]] | None = None,
) -> bool:
    if item.get("settled"):
        return True
    if item["id"] in settled_set:
        return True
    ticket = item.get("ticket") or ""
    project = item.get("project") or ""
    if ticket and ticket in settled_set:
        return True
    if ticket and settled_pairs and (project, ticket) in settled_pairs:
        return True
    if item.get("kind") == "needs_you" and ticket and unparked_at:
        key = (project, ticket)
        if key in unparked_at:
            return unparked_at[key] >= item["at"]
    return False


def decide(
    events,
    now,
    *,
    state: dict | None = None,
    short: bool = DEFAULT_SHORT,
    quiet: str | bool | None = DEFAULT_QUIET,
    tz=None,
    settled=None,
    questions: dict[int, str] | None = None,
    project: str | None = None,
    titles: dict[str, str] | None = None,
) -> tuple[list[str], dict]:
    """Work out which Telegram messages to send now from recorded run events.

    Returns the messages and the state for the next call. News that waits is in `state["pending"]`: held for the quiet hours
    or for what may join it, or because one message had no room for it. Go on calling until that list is empty."""
    now_ts = _timestamp(now, tz=tz)
    prev = state if isinstance(state, dict) else {}
    sent = list(prev.get("sent") or [])
    sent_set = set(sent)
    settled_set: set[str] = set()
    settled_pairs: set[tuple[str, str]] = set()
    for entry in settled or ():
        if isinstance(entry, tuple) and len(entry) == 2:
            p = _one_line(entry[0]) or "weave"
            t = str(entry[1] or "").strip()
            if t:
                settled_pairs.add((p, t))
        elif str(entry).strip():
            settled_set.add(str(entry).strip())
    qmap = _question_index(questions)
    event_list = list(events or ())
    unparked_at = _unparked_times(event_list, now_ts, tz=tz, default_project=project)

    def _mark_sent(item_id: str) -> None:
        if item_id not in sent_set:
            sent.append(item_id)
            sent_set.add(item_id)

    # Index any pending items from previous calls (quiet hours or 5-minute join window).
    pending_map: dict[str, dict] = {}
    for p in prev.get("pending") or ():
        if isinstance(p, dict) and p.get("id") and p["id"] not in sent_set:
            entry = dict(p)
            if entry.get("kind") == "needs_you":
                matched = qmap.get(str(entry.get("ticket") or "")) or qmap.get(entry["id"])
                if matched:
                    entry["number"] = matched
            pending_map[entry["id"]] = entry

    seen_batch: set[str] = set()
    for raw in event_list:
        item = _normalize(raw, now_ts, tz=tz, qmap=qmap, default_project=project, titles=titles)
        if not item:
            continue
        if item["id"] in sent_set or item["id"] in seen_batch:
            continue
        seen_batch.add(item["id"])
        if _is_settled(item, settled_set, unparked_at, settled_pairs):
            pending_map.pop(item["id"], None)
            _mark_sent(item["id"])
            continue
        was_quiet = bool(pending_map.get(item["id"], {}).get("from_quiet"))
        item["from_quiet"] = was_quiet or in_quiet(item["at"], quiet=quiet, tz=tz)
        pending_map[item["id"]] = item

    # Drop any pending items that have now been settled.
    for pid in list(pending_map):
        if _is_settled(pending_map[pid], settled_set, unparked_at, settled_pairs):
            pending_map.pop(pid)
            _mark_sent(pid)

    if in_quiet(now, quiet=quiet, tz=tz):
        for entry in pending_map.values():
            entry["from_quiet"] = True
        new_pending = sorted(pending_map.values(), key=lambda x: x["at"])
        return [], {"sent": sent, "pending": new_pending}

    messages: list[str] = []
    left: list[dict] = []

    def _tell(items: list[dict]) -> None:
        text, count = _compose(items, short=short)
        messages.append(text)
        for item in items[:count]:
            _mark_sent(item["id"])
        left.extend(items[count:])

    quiet_items = sorted((x for x in pending_map.values() if x.get("from_quiet")), key=lambda x: x["at"])
    awake_items = sorted((x for x in pending_map.values() if not x.get("from_quiet")), key=lambda x: x["at"])

    if quiet_items:
        _tell(quiet_items)
    for group in _group_within_window(awake_items):
        if now_ts - group[0]["at"] >= JOIN_SECONDS:
            _tell(group)
        else:
            left.extend(group)

    return messages, {"sent": sent, "pending": left}
