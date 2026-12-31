"""news: which Telegram news is sent, and how it reads (v0.34). Standard library only.

Plain functions: from what a run has recorded, the time and the user's choices (`short` and `quiet`),
it works out which messages to send now. It sends nothing itself.
"""
from __future__ import annotations

import datetime as dt
import re

MAX_LENGTH = 300
JOIN_SECONDS = 300
DEFAULT_QUIET = "22:00-07:00"
DEFAULT_SHORT = False
KINDS = ("needs_you", "stopped", "finished")

_FENCED_CODE = re.compile(r"```.*?```", re.S)
_INLINE_CODE = re.compile(r"`[^`]*`")
_TRACEBACK = re.compile(r"\bTraceback\s*\(most recent call last\).*", re.I | re.S)
_ERROR_TEXT = re.compile(r"\b[A-Za-z_]*?(?:Error|Exception|Warning)\s*:.*", re.S)
_WIN_PATH = re.compile(r"(?:[A-Za-z]:\\|\\\\)[^\s,;)\"']+")
_UNIX_PATH = re.compile(r"(?<!\w)(?:~|\.\.?|)/(?:[\w.\-]+/)*[\w.\-]+")
_REL_PATH = re.compile(r"\b[\w.\-]+(?:/[\w.\-]+)+")
_SPACE = re.compile(r"\s+")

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


def clean_title(text: str) -> str:
    """Strip code, file paths, and error text from a Ticket title or project name."""
    if not text:
        return ""
    s = str(text)
    s = _FENCED_CODE.sub(" ", s)
    s = _INLINE_CODE.sub(" ", s)
    s = _TRACEBACK.sub(" ", s)
    s = _ERROR_TEXT.sub(" ", s)
    s = _WIN_PATH.sub(" ", s)
    s = _UNIX_PATH.sub(" ", s)
    s = _REL_PATH.sub(" ", s)
    s = _SPACE.sub(" ", s).strip(" \t\r\n-:;,")
    return s


def _cut(text: str, limit: int) -> str:
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    if limit == 1:
        return "…"
    return text[: limit - 1].rstrip(" ,;:-") + "…"


def _normalize(event: dict, default_at: float) -> dict | None:
    if not isinstance(event, dict):
        return None
    kind = _classify(event)
    if kind not in KINDS:
        return None
    project = clean_title(str(event.get("project") or "")) or "weave"
    title = clean_title(str(event.get("title") or ""))
    at = _timestamp(event.get("at", event.get("ts")), default_at)
    key = _item_key(event, kind, project, title)
    return {
        "id": key,
        "kind": kind,
        "project": project,
        "title": title,
        "at": at,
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


def _format_item(item: dict, *, include_project: bool = True) -> str:
    label = _KIND_LABEL[item["kind"]]
    head = f"{item['project']}: {label}" if include_project else label
    if item["title"]:
        return f"{head} — {item['title']}"
    return head


def format_message(items: list[dict], *, short: bool = DEFAULT_SHORT) -> str:
    if not items:
        return ""
    if short:
        counts = {k: 0 for k in KINDS}
        for item in items:
            counts[item["kind"]] += 1
        parts = [_short_part(k, counts[k]) for k in KINDS if counts[k]]
        return _cut("weave: " + "; ".join(parts), MAX_LENGTH)

    if len(items) == 1:
        return _cut(_format_item(items[0], include_project=True), MAX_LENGTH)

    projects = {item["project"] for item in items}
    if len(projects) == 1:
        prefix = f"{items[0]['project']}: "
        parts = [_format_item(item, include_project=False) for item in items]
    else:
        prefix = ""
        parts = [_format_item(item, include_project=True) for item in items]

    joined = prefix + "; ".join(parts)
    if len(joined) <= MAX_LENGTH:
        return joined

    # Fit as many items as possible within MAX_LENGTH, summarizing any overflow.
    budget = MAX_LENGTH - len(prefix)
    out: list[str] = []
    for idx, part in enumerate(parts):
        remaining = len(parts) - idx - 1
        tail = f"; +{remaining} more" if remaining > 0 else ""
        candidate = ("; ".join([*out, part])) + tail
        if len(candidate) <= budget:
            out.append(part)
        elif not out:
            out.append(_cut(part, budget - len(tail)))
            if remaining > 0:
                return prefix + out[0] + tail
            return _cut(prefix + out[0], MAX_LENGTH)
        else:
            left = len(parts) - idx
            return _cut(prefix + "; ".join(out) + f"; +{left} more", MAX_LENGTH)
    return _cut(prefix + "; ".join(out), MAX_LENGTH)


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
    messages = [format_message(group, short=short) for group in _group_within_window(fresh)]
    for item in fresh:
        sent.append(item["id"])
        sent_set.add(item["id"])

    return messages, {"sent": sent, "pending": pending}
