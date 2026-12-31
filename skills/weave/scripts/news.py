"""news: which Telegram news is sent, and how it reads (v0.34). Standard library only.

Plain functions: from what a run has recorded, the time and the user's choices (`short` and `quiet`),
it works out which messages to send now. It sends nothing itself.
"""
from __future__ import annotations

import datetime as dt
import re

import redact
import system

MAX_LENGTH = 300
JOIN_SECONDS = 300
DEFAULT_QUIET = "22:00-07:00"
DEFAULT_SHORT = False
KINDS = ("needs_you", "stopped", "finished")

_QUIET_RE = re.compile(r"^(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})$")

_REDACTOR = redact.Redactor({})
_FENCED_CODE = re.compile(r"```.*?```", re.S)
_UNCLOSED_FENCE = re.compile(r"```.*", re.S)
_INLINE_CODE = re.compile(r"`[^`]*`")
_UNCLOSED_TICK = re.compile(r"`.*", re.S)
_BARE_DEF = re.compile(r"\b(?:async\s+)?(?:def|function)\s+[A-Za-z_]\w*\s*\(.*", re.S)
_BARE_ASSIGN_SUBSCRIPT = re.compile(r"\b[A-Za-z_]\w*\s*=\s*[A-Za-z_][\w.]*\[[^\]]*\].*", re.S)
_BARE_SUBSCRIPT = re.compile(r"\b[A-Za-z_][\w.]*\[[^\]]*\]")
_BARE_CALL_SEMI = re.compile(
    r"(?:\b[A-Za-z_][\w.]*\s*\([^)]*\)\s*;.*|;\s*[A-Za-z_][\w.]*\s*\([^)]*\).*)",
    re.S,
)
_TRACEBACK = re.compile(r"\bTraceback\s*\(most recent call last\).*", re.I | re.S)
_FILE_LINE = re.compile(r'\bFile\s+"[^"]+",\s*line\s+\d+(?:,\s*in\s+\S+)?', re.I)
_ERRNO_TEXT = re.compile(r"(?:\[\s*)?\bErrno\s+\d+\b.*", re.I | re.S)
_EXCEPTION_TEXT = re.compile(
    r"\b[A-Z][A-Za-z0-9_]+(?:Error|Exception|Warning)\b\s*(?::.*|[\"'(\[\{<].*)",
    re.S,
)
_TOOL_ERROR_PREFIX = (
    r"build|compile|compiler|syntax|parse|parser|link|linker|runtime|type|load|import|"
    r"git|npm|pip|cargo|go|make|cmake|gcc|clang|rustc|python|node|docker|ssh|curl|"
    r"sql|db|auth|tls|ssl|http|network|io|fs|os|system|internal|server|client"
)
_ERROR_PREFIX = re.compile(
    r"(?:^|[\r\n])\s*(?:(?:[a-z0-9_.-]+\s*:\s*)|(?:" + _TOOL_ERROR_PREFIX + r")\s+)?"
    r"(?:fatal|error|panic|exception)\s*:.*",
    re.I | re.S,
)
_SECRET_ASSIGN = re.compile(
    r"(?<![A-Za-z0-9_-])(?:[A-Za-z0-9_-]*?(?:password|passwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|"
    r"credential|passphrase)|[A-Z0-9_]+_(?:KEY|PASS|PWD|PAT|DSN|SALT))\s*(=>|[:=])\s*(\"[^\"]*\"|'[^']*'|\S+)",
    re.I,
)
_TOKEN_PREFIX = re.compile(
    r"(?<![A-Za-z0-9_-])(?:gh[pousr]_|github_pat_|glpat-|sk-|xox[a-z]-|AIza|AKIA|ASIA|npm_|pypi-|hf_|dop_v1_|eyJ)[A-Za-z0-9_.\-…]+",
)
_REDACTED_MARK = re.compile(r"\[redacted:[^\]]*\]", re.I)
_OPEN_TO_CLOSE = {'"': '"', "'": "'", "(": ")", "[": "]", "{": "}"}
_UNIX_ROOTS = (
    r"Users|home|etc|var|tmp|usr|opt|root|Volumes|private|Applications|Library|System|"
    r"mnt|media|srv|proc|sys|dev|bin|sbin|lib|boot|run"
)
_ABS_PATH_START = re.compile(
    r"(?:(?<![A-Za-z0-9_])[A-Za-z]:[\\/]"
    r"|(?<![A-Za-z0-9_:])(?:\\\\|//)[A-Za-z0-9_.-]+[\\/]"
    r"|%[A-Za-z_][A-Za-z0-9_]*%[\\/]"
    r"|(?<![A-Za-z0-9_])\$(?:[A-Za-z_][A-Za-z0-9_]*|\{[A-Za-z_][A-Za-z0-9_]*\})[\\/]"
    r"|(?<![A-Za-z0-9_./\\:-])(?:~[A-Za-z0-9_.-]*[\\/]|(?:\.\.?)[\\/]"
    r"|/(?:(?:" + _UNIX_ROOTS + r")\b|[^/\s\"'()\[\]{}]+/)))"
)
_REL_BACKSLASH_PATH = re.compile(r"\b[\w.\-]+\\[\w.\-]+(?:\\[\w.\-]+)*")
_REL_MULTI_PATH = re.compile(r"\b[\w.\-]+(?:/[\w.\-]+){2,}")
_REL_EXT_PATH = re.compile(r"\b[\w.\-]+(?:/[\w.\-]+)+\.[A-Za-z0-9]{1,8}\b")
_RARE_SOURCE_ROOTS = (
    r"src|tests|apps?|libs?|pkgs?|cmd|internal|configs|scripts|skills|bin|etc|var|tmp|"
    r"utils|helpers|include|dist|vendor|node_modules|migrations|fixtures|crates"
)
_COMMON_SOURCE_ROOTS = (
    r"test|config|docs?|home|users|public|static|assets|templates|views|models|controllers|"
    r"services|routes|components|pages|core|api|web|client|server|backend|frontend|packages|"
    r"modules|build|out|data|db|infra|deploy|ops|tools|examples|samples|bench(?:marks)?"
)
_RARE_SOURCE_ROOT_PATH = re.compile(r"\b(?:" + _RARE_SOURCE_ROOTS + r")/[\w.\-]+(?:/[\w.\-]+)*")
_COMMON_SOURCE_ROOT_PATH = re.compile(
    r"\b(?:" + _COMMON_SOURCE_ROOTS + r")/[\w.\-]+/[\w.\-]+(?:/[\w.\-]+)*"
)
_DOTFILE = re.compile(r"(?<!\w)\.[A-Za-z][A-Za-z0-9_.-]*\b")
_DOT_PRODUCT_NAMES = frozenset({".net"})
_BARE_FILE = re.compile(
    r"\b[\w\-]+\.(?:py|js|ts|tsx|jsx|go|rs|rb|java|kt|c|cc|cpp|h|hpp|cs|php|sh|bash|zsh|ps1|bat|cmd|sql|"
    r"html|css|scss|json|yaml|yml|toml|ini|cfg|conf|env|pem|key|crt|cer|pub|p12|pfx|jks|txt|log|md|xml|csv|db|sqlite|lock)\b",
    re.I,
)
_PRODUCT_NAMES = frozenset({
    "node.js", "next.js", "vue.js", "react.js", "express.js", "nuxt.js", "nest.js",
    "three.js", "d3.js", "chart.js", "ember.js", "alpine.js", "moment.js", "day.js",
    "p5.js", "reveal.js", "leaflet.js", "highlight.js", "anime.js", "marked.js",
    "svelte.js", "electron.js", "socket.io", "asp.net",
})
_SPACE = re.compile(r"\s+")

_KIND_LABEL = {
    "needs_you": "needs you",
    "stopped": "stopped",
    "finished": "finished",
}

_FINISHED_REASON = "every ticket in the queue is done"
_STOPPED_WORDS = ("fail", "error", "problem", "crash", "couldn't", "could not", "broke", "missing", "stopped because")


def _resolve_tz(tz) -> dt.tzinfo:
    if tz is None:
        return dt.datetime.now().astimezone().tzinfo or dt.timezone.utc
    if isinstance(tz, dt.tzinfo):
        return tz
    if isinstance(tz, str):
        zone = system.zone(tz)
        if zone is None:
            raise ValueError(f"unknown time zone: {tz!r}")
        return zone
    raise ValueError(f"unsupported time zone: {tz!r}")


def _to_datetime(value, tz=None) -> dt.datetime:
    zone = _resolve_tz(tz) if tz is not None else None
    if isinstance(value, (int, float)):
        return dt.datetime.fromtimestamp(float(value), tz=zone or _resolve_tz(None))
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=zone or _resolve_tz(None))
        return value.astimezone(zone) if zone is not None else value
    if isinstance(value, str):
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=zone or _resolve_tz(None))
        return parsed.astimezone(zone) if zone is not None else parsed
    raise ValueError(f"unsupported time value: {value!r}")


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


def _strip_abs_paths(text: str) -> str:
    """Strip absolute/UNC/tilde/dot-relative paths, stopping at a matching closer only if opened by it."""
    out: list[str] = []
    pos = 0
    n = len(text)
    while pos < n:
        m = _ABS_PATH_START.search(text, pos)
        if not m:
            out.append(text[pos:])
            break
        start = m.start()
        opener = text[start - 1] if start > pos and text[start - 1] in _OPEN_TO_CLOSE else None
        closer = _OPEN_TO_CLOSE[opener] if opener else None
        line_end = n
        for nl in ("\r", "\n"):
            idx = text.find(nl, m.end())
            if idx != -1 and idx < line_end:
                line_end = idx
        if closer is None:
            out.append(text[pos:start])
            out.append(" ")
            pos = line_end
            continue
        if opener == closer:
            close_idx = text.find(closer, m.end(), line_end)
        else:
            depth = 1
            close_idx = -1
            for i in range(m.end(), line_end):
                ch = text[i]
                if ch == opener:
                    depth += 1
                elif ch == closer:
                    depth -= 1
                    if depth == 0:
                        close_idx = i
                        break
        out.append(text[pos : start - 1])
        out.append(" ")
        pos = close_idx + 1 if close_idx != -1 else line_end
    return "".join(out)


def _replace_secret_assign(m: re.Match[str]) -> str:
    sep, val = m.group(1), m.group(2)
    if sep != ":":
        return " "
    if val[0] in "\"'":
        return " "
    core = val.rstrip(",.;)")
    if core and len(core) < 16 and core.isalpha():
        return m.group(0)
    return " "


def _replace_rel_multi_path(m: re.Match[str]) -> str:
    parts = m.group(0).split("/")
    if len(parts) == 3 and all(p.isalpha() for p in parts):
        return m.group(0)
    return " "


def _clean_text(text: str, *, strip_filenames: bool) -> str:
    if not text:
        return ""
    s = str(text)
    s = _FENCED_CODE.sub(" ", s)
    s = _UNCLOSED_FENCE.sub(" ", s)
    s = _INLINE_CODE.sub(" ", s)
    s = _UNCLOSED_TICK.sub(" ", s)
    s = _BARE_DEF.sub(" ", s)
    s = _BARE_ASSIGN_SUBSCRIPT.sub(" ", s)
    s = _BARE_SUBSCRIPT.sub(" ", s)
    s = _BARE_CALL_SEMI.sub(" ", s)
    s = _TRACEBACK.sub(" ", s)
    s = _FILE_LINE.sub(" ", s)
    s = _ERRNO_TEXT.sub(" ", s)
    s = _EXCEPTION_TEXT.sub(" ", s)
    s = _ERROR_PREFIX.sub(" ", s)
    s = _SECRET_ASSIGN.sub(_replace_secret_assign, s)
    s = _REDACTOR.clean(s)
    s = _TOKEN_PREFIX.sub(" ", s)
    s = _REDACTED_MARK.sub(" ", s)
    s = _strip_abs_paths(s)
    s = _REL_BACKSLASH_PATH.sub(" ", s)
    s = _REL_EXT_PATH.sub(" ", s)
    s = _RARE_SOURCE_ROOT_PATH.sub(" ", s)
    s = _COMMON_SOURCE_ROOT_PATH.sub(" ", s)
    s = _REL_MULTI_PATH.sub(_replace_rel_multi_path, s)
    if strip_filenames:
        s = _DOTFILE.sub(lambda m: m.group(0) if m.group(0).lower() in _DOT_PRODUCT_NAMES else " ", s)
        s = _BARE_FILE.sub(lambda m: m.group(0) if m.group(0).lower() in _PRODUCT_NAMES else " ", s)
    s = _SPACE.sub(" ", s).strip(" \t\r\n-:;,")
    return s


def clean_title(text: str) -> str:
    """Strip code, secrets, file paths, and error text from a Ticket title."""
    return _clean_text(text, strip_filenames=True)


def _clean_project(text: str) -> str:
    """Strip real paths, code, and secrets from a project name without stripping bare file-like names."""
    return _clean_text(text, strip_filenames=False)


def _cut(text: str, limit: int) -> str:
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    if limit == 1:
        return "…"
    return text[: limit - 1].rstrip(" ,;:-") + "…"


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
    project = _clean_project(str(raw_project or "")) or "weave"
    ticket = str(event.get("ticket") or "").strip()
    raw_title = event.get("title")
    if not raw_title and ticket and isinstance(titles, dict):
        raw_title = titles.get(ticket)
    title = clean_title(str(raw_title or ""))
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


def _format_item(item: dict, *, include_project: bool = True) -> str:
    if item["kind"] == "needs_you" and item.get("number"):
        label = f"question #{item['number']}"
    else:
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
        candidate = "; ".join([*out, part]) + tail
        if len(candidate) <= budget:
            out.append(part)
            continue
        if not out:
            return _cut(prefix + _cut(part, budget - len(tail)) + tail, MAX_LENGTH)
        return _cut(prefix + "; ".join(out) + f"; +{len(parts) - idx} more", MAX_LENGTH)
    return _cut(prefix + "; ".join(out), MAX_LENGTH)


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
        project = _clean_project(str(raw_project or "")) or "weave"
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
    """Work out which Telegram messages to send now from recorded run events."""
    now_ts = _timestamp(now, tz=tz)
    prev = state if isinstance(state, dict) else {}
    sent = list(prev.get("sent") or [])
    sent_set = set(sent)
    settled_set: set[str] = set()
    settled_pairs: set[tuple[str, str]] = set()
    for entry in settled or ():
        if isinstance(entry, tuple) and len(entry) == 2:
            p = _clean_project(str(entry[0] or "")) or "weave"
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
    quiet_items = sorted((x for x in pending_map.values() if x.get("from_quiet")), key=lambda x: x["at"])
    awake_items = sorted((x for x in pending_map.values() if not x.get("from_quiet")), key=lambda x: x["at"])

    if quiet_items:
        messages.append(format_message(quiet_items, short=short))
        for item in quiet_items:
            _mark_sent(item["id"])

    remaining_pending: list[dict] = []
    for group in _group_within_window(awake_items):
        if now_ts - group[0]["at"] >= JOIN_SECONDS:
            messages.append(format_message(group, short=short))
            for item in group:
                _mark_sent(item["id"])
        else:
            remaining_pending.extend(group)

    return messages, {"sent": sent, "pending": remaining_pending}
