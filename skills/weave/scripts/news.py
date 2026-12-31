"""news: which Telegram news is sent, and how it reads (v0.34). Standard library only.

Plain functions: from what a run has recorded, the time and the user's choices (`short` and `quiet`),
it works out which messages to send now. It sends nothing itself.
"""
from __future__ import annotations

import datetime as dt

MAX_LENGTH = 300
JOIN_SECONDS = 300
DEFAULT_QUIET = "22:00-07:00"
DEFAULT_SHORT = False
KINDS = ("needs_you", "stopped", "finished")

_KIND_ALIASES = {
    "needs_you": "needs_you",
    "needs": "needs_you",
    "question": "needs_you",
    "permission": "needs_you",
    "scope": "needs_you",
    "parked": "needs_you",
    "stopped": "stopped",
    "problem": "stopped",
    "fault": "stopped",
    "finished": "finished",
    "done": "finished",
}

_KIND_LABEL = {
    "needs_you": "needs you",
    "stopped": "stopped",
    "finished": "finished",
}

_STOPPED_WORDS = ("fail", "error", "problem", "crash", "couldn't", "broke", "missing", "stopped because")


def _timestamp(value, fallback: float = 0.0) -> float:
    if value is None or value == "":
        return fallback
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=dt.timezone.utc).timestamp()
        return value.timestamp()
    if isinstance(value, str):
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.timestamp()
    raise ValueError(f"unsupported time value: {value!r}")


def _classify(event: dict) -> str | None:
    raw_kind = str(event.get("kind") or "").strip().lower()
    if raw_kind:
        return _KIND_ALIASES.get(raw_kind)

    ev = str(event.get("ev") or "").strip().lower()
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    if ev == "transition":
        to_state = str(data.get("to") or "").upper()
        note = str(data.get("note") or "").lower()
        if to_state == "BLOCKED" and "parked" in note:
            return "needs_you"
        return None
    if ev == "queue-end":
        reason = str(data.get("reason") or "").lower()
        if any(word in reason for word in _STOPPED_WORDS):
            return "stopped"
        return "finished"
    return None


def _item_key(event: dict, kind: str, project: str, title: str) -> str:
    if event.get("id") is not None and str(event.get("id")).strip():
        return str(event["id"]).strip()
    ticket = str(event.get("ticket") or "").strip()
    return f"{kind}:{project}:{ticket or title}"


def _normalize(event: dict, default_at: float) -> dict | None:
    if not isinstance(event, dict):
        return None
    kind = _classify(event)
    if kind not in KINDS:
        return None
    project = str(event.get("project") or "weave").strip() or "weave"
    title = str(event.get("title") or "").strip()
    at = _timestamp(event.get("at", event.get("ts")), default_at)
    key = _item_key(event, kind, project, title)
    return {
        "id": key,
        "kind": kind,
        "project": project,
        "title": title,
        "at": at,
    }


def format_message(items: list[dict], *, short: bool = DEFAULT_SHORT) -> str:
    if not items:
        return ""
    item = items[0]
    label = _KIND_LABEL[item["kind"]]
    if item["title"]:
        return f"{item['project']}: {label} — {item['title']}"
    return f"{item['project']}: {label}"


def decide(
    events,
    now,
    *,
    state: dict | None = None,
    short: bool = DEFAULT_SHORT,
    quiet: str | bool | None = DEFAULT_QUIET,
    tz=None,
    settled=None,
    questions=None,
) -> tuple[list[str], dict]:
    """Work out which Telegram messages to send now from recorded run events."""
    now_ts = _timestamp(now)
    prev = state if isinstance(state, dict) else {}
    sent = list(prev.get("sent") or [])
    sent_set = set(sent)
    pending = list(prev.get("pending") or [])

    fresh: list[dict] = []
    seen_batch: set[str] = set()
    for raw in events or ():
        item = _normalize(raw, now_ts)
        if not item:
            continue
        if item["id"] in sent_set or item["id"] in seen_batch:
            continue
        seen_batch.add(item["id"])
        fresh.append(item)

    fresh.sort(key=lambda x: x["at"])
    messages = [format_message([item], short=short) for item in fresh]
    for item in fresh:
        sent.append(item["id"])
        sent_set.add(item["id"])

    return messages, {"sent": sent, "pending": pending}
