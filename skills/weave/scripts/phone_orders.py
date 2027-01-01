"""phone_orders: who may write to the user's Telegram bot, and what they may order (v0.34, docs/proposals/v0-34.md, section 1).

  link()                 the user links their own account: a one-time code in their terminal, which that account sends to the bot
  account()              the linked account's number, None without one
  take(loom, api)        one look at what was written to the bot, and what follows from it: an answer, pause, resume or status
  questions(loom)        {number: Ticket} for the questions that wait, as news.py writes them

Whoever changes this keeps to the following:

- Only a message that the linked account typed itself, in its private chat with the bot, counts. Any other gets no reply.
- There are four orders and no fifth. What a message says is stored as an answer's text, and never becomes a command, an argument or a path.
- Each message counts once. Before an order changes anything, `orders.json` says that its message is dealt with and what is about to
  happen (`doing`). A step that breaks off leaves that there, and the next one compares it with the record: it does what is missing, or
  only writes down that it was done. Once `doing` holds what came of the order (`why` and `say`), the order itself isn't tried again.
  When another account is linked meanwhile (`replaced`), only what was already changed is finished, and nobody is told.
- `orders.json` and `numbers.json` lie beside the bot's token, outside of every project. The account's number is there and nowhere else: not
  in an event, a printed line or an error.
- One program at a time reads the bot's messages: while a linking waits for its code, `take` leaves them where they are.
"""
from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import re
import secrets
import time
from pathlib import Path

import news
import phone
import system
import textio as T
import unattended as U
import workspace

MINUTE, DAY = 60, 24 * 60 * 60
CODE_LASTS, TRIES = 10 * MINUTE, 5
LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ"        # without I and O, which look like 1 and 0. No digit, so that no code reads as `2 Yes`
PAGE, PAGES = 100, 10                       # updates Telegram gives at once, and how often one look asks for more
FRESH = 5 * DAY                             # after a week without news Telegram starts its numbers anew, anywhere
FROM_PHONE = "asked from the phone"         # the reason of a pause and of a resume, by which a broken-off one is found again
WORD = re.compile(r"/?(pause|resume|status)(?:@\w+)?", re.I)
NUMBERED = re.compile(r"#?([0-9]{1,9})(?:\s*:|\s|$)\s*(.*)", re.S)
ASKED = re.compile(r"(?:.*: )?question #([0-9]{1,9})")       # one piece of news up to its title, as news.py writes it


class _Busy(Exception):
    """Another program reads the bot's messages just now."""


# ---------------------------------------------------------------- what is kept on this computer

def _file() -> Path:
    return phone._folder() / "orders.json"


@contextlib.contextmanager
def _lock(name: str, wait: bool):
    phone._own_folder()
    with open(system.lock_file(phone._folder() / name), "a+", encoding="utf-8") as fh:
        if not system.lock(fh, wait):
            raise _Busy
        yield


def _load() -> dict:
    """What is known of the bot that is set up now. An account linked to another bot isn't linked to this one."""
    try:
        d = T.load_json(_file())
    except FileNotFoundError:
        d = {}
    d = d if isinstance(d, dict) else {}
    bot = phone._bot(phone._state())
    if not bot or d.get("bot") != bot:
        d = {k: d.get(k) or {} for k in ("doing", "others")}
    return {"account": None, "last": 0, "at": 0, "seen": {}, "kept": [], "doing": {}, "others": {}, **d, "bot": bot}


def _save(st: dict, now: float) -> None:
    st["seen"] = {i: at for i, at in st["seen"].items() if now - at < 2 * DAY}      # an older one isn't acted on anyway
    phone._own_folder()
    workspace.put(_file(), json.dumps(st) + "\n")


def _after(st: dict, now: float) -> int:
    return st["last"] if now - st["at"] < FRESH else 0


def _dealt_with(st: dict, number: int, now: float) -> None:
    st["seen"][str(number)] = now
    st["last"], st["at"] = number, now


def account() -> int | None:
    try:
        return _load()["account"]
    except T.BAD_FILE:
        return None


# ---------------------------------------------------------------- what a message is

def _is_number(x) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def _typed_by(update: dict) -> tuple[int, dict] | None:
    """(account, message) for what somebody typed to the bot in their private chat. None for groups, channels, what was forwarded or came
    through another bot, and later changes of a message."""
    m = update.get("message")
    if not isinstance(m, dict) or not isinstance(who := m.get("from"), dict) or not isinstance(chat := m.get("chat"), dict):
        return None
    if chat.get("type") != "private" or not _is_number(who.get("id")) or chat.get("id") != who["id"] or who.get("is_bot"):
        return None
    if any(k.startswith("forward_") or k in ("is_automatic_forward", "via_bot", "sender_chat") for k in m):
        return None
    return who["id"], m


def _text(message: dict) -> str:
    """What it says, with the line ends that textio.read gives back: a broken-off answer is found again by its text."""
    x = message.get("text")
    return T.decode(x.encode("utf-8", "replace")).strip() if isinstance(x, str) else ""


def _replied_to(message: dict, title) -> int | None:
    """The question in the bot's message that this one replies to, when it names exactly one. A title comes after a dash and may hold
    anything, also what looks like the next piece of news. So a question that comes after a dash counts only with its own title behind it."""
    to = message.get("reply_to_message")
    if not isinstance(to, dict) or not isinstance(who := to.get("from"), dict) or who.get("is_bot") is not True:
        return None
    text, at, found = _text(to), 0, []
    for piece in text.split("; "):
        head = piece.partition(" — ")[0]
        if m := ASKED.fullmatch(head):
            found.append((int(m[1]), at, at + len(head)))
        at += len(piece) + 2
    if len(found) != 1:
        return None
    n, start, end = found[0]
    return n if " — " not in text[:start] or title is None or _has_title(text[end:], title(n)) else None


def _has_title(rest: str, title: str) -> bool:
    """Whether the news goes on with this title, whole or cut short."""
    if not title or not rest.startswith(" — "):
        return False
    ways = [title, *(news._cut(title, n) for n in range(news.MIN_TITLE, len(title)))]
    return any(rest[3:].startswith(x) and rest[3 + len(x):][:2] in ("", "; ") for x in ways)


def _meant(message: dict, title=None) -> tuple[str, int | None, str]:
    """(order, number of the question, the answer's text). `title` gives a waiting question's title by its number; without it a reply is
    taken at its word, which is enough to tell an order from other texts."""
    text = _text(message)
    if m := WORD.fullmatch(text):
        return m[1].lower(), None, ""
    if n := _replied_to(message, title):
        return "answer", n, text
    if m := NUMBERED.fullmatch(text):
        return "answer", int(m[1]), m[2]
    return "answer", None, text


# ---------------------------------------------------------------- the questions and their numbers

def _turn(events: list[dict], tid: str) -> list | None:
    """Which time a Ticket is blocked now, and since when: [2, "2027-01-01T…"]. None when its last move was another one."""
    n, last = 0, None
    for e in events:
        if e.get("ev") == "transition" and e.get("ticket") == tid:
            blocked = (e.get("data") or {}).get("to") == "BLOCKED"
            n, last = n + blocked, e if blocked else None
    return [n, last["ts"]] if last else None


def _waiting(loom) -> dict[str, dict]:
    """{what tells this question from every other: where it is} for the Parked Tickets of the project."""
    out = {}
    for rec in loom.top.every_record():
        asking = [t for t in rec.tickets().values() if t.state == "BLOCKED" and (p := U.parked(t)) and p[0] != "away"]    # that one waits for a computer
        events = rec.events()[0] if asking else []
        for t in asking:
            if turn := _turn(events, t.id):
                ticket, snag = rec.mark(t.id), t.get("snag")
                key = hashlib.sha256(json.dumps([ticket, turn, snag]).encode()).hexdigest()[:20]
                out[key] = {"ticket": ticket, "turn": turn, "snag": snag, "scope": t.scope}
    return out


def _numbered(loom) -> dict[int, dict]:
    """The questions that wait by their number. A number is given once on this computer, over all projects, since one bot serves them all."""
    at, root = phone._folder() / "numbers.json", str(loom.top.root)
    with _lock(".numbers.lock", True):
        waiting = _waiting(loom)
        try:
            d = T.load_json(at)
        except FileNotFoundError:
            d = {"last": 0, "projects": {}}
        had = d["projects"].get(root, {})
        mine = {k: had[k] for k in waiting if k in had}
        for k in waiting:
            if k not in mine:
                d["last"] += 1
                mine[k] = d["last"]
        if mine != had:
            d["projects"][root] = mine
            workspace.put(at, json.dumps({**d, "projects": {k: v for k, v in d["projects"].items() if v}}) + "\n")
    return {mine[k]: q for k, q in waiting.items()}


def _known(loom) -> dict[int, dict]:
    """Empty when the numbers can't be read: a guessed one could reach the wrong question, and pause has to work all the same."""
    try:
        return _numbered(loom)
    except (*T.BAD_FILE, KeyError, TypeError, AttributeError):
        return {}


def questions(loom) -> dict[int, str]:
    """{number: Ticket id as loom.mark gives it}"""
    return {n: q["ticket"] for n, q in _known(loom).items()}


def _title(top, number: int) -> str:
    """The title of the Ticket whose question has this number, on one line as news.py writes it. "" when none waits."""
    if not (q := _known(top).get(number)):
        return ""
    rec, tid = top.whose(q["ticket"])
    return " ".join(rec.ticket(tid).title.splitlines()).strip()


# ---------------------------------------------------------------- linking the user's account

def _new_code() -> str:
    return "".join(secrets.choice(LETTERS) for _ in range(8))


def link(address: str = "", now=time.time, sleep=time.sleep) -> str:
    """"" when an account is linked now, else why not. Here and in `take`, no address means Telegram's own."""
    import creel
    address = address or phone.ADDRESS
    if not creel.is_person():
        return "only the user links their account, in a terminal of their own. Nothing was changed"
    if not phone._bot(phone._state()):
        return f"no Telegram bot is set up; to set one up: {phone.ON}"
    for left in range(30, -1, -1):              # a step may be reading just now
        try:
            with _lock(".orders.lock", False):
                return _link(address, now, sleep)
        except _Busy:
            if left:
                sleep(1)
        except T.BAD_FILE as exc:
            return f"{T.explain(exc)}. Nothing was linked"
    return "weave reads the bot's messages just now, or another terminal waits for a code. Try again in a minute"


def _link(address: str, now, sleep) -> str:
    st, came = _load(), []          # the numbers of what came during this linking. It begins without one, wherever Telegram's numbers are now

    def look() -> tuple[list[tuple[int, dict]], str]:
        """What came since the last call. Orders of the account linked until now are kept for `take`, in case it stays the linked one."""
        got, why = phone.read(came[-1] if came else 0, address)
        new = []
        for u in got:
            if not _is_number(i := u.get("update_id")) or i in came:
                continue
            came.append(i)
            typed = _typed_by(u)
            if typed and typed[0] == st["account"] and _meant(typed[1])[:2] != ("answer", None):
                if str(i) not in st["seen"]:
                    st["kept"].append(u)
                    st["last"], st["at"] = i, now()
                continue
            _dealt_with(st, i, now())
            new += [typed] if typed else []
        if got:
            _save(st, now())
        return new, why

    for _ in range(PAGES):                      # what was written before there was a code is no try at it
        had = len(came)
        _, why = look()
        if why:
            return why
        if len(came) == had:
            break
    code, end, tries = _new_code(), now() + CODE_LASTS, 0
    print(f"In Telegram, open your bot @{st['bot']} and send it this code within {CODE_LASTS // MINUTE} minutes. The account that sends it is the only one\n"
          f"weave takes orders from.\n\n    {code}\n\nWaiting for it. To stop, press Ctrl+C.", flush=True)
    while now() < end:
        sleep(min(2, max(end - now(), 0.1)))
        new, why = look()
        if now() >= end:                        # it may have come while Telegram was slow
            break
        for who, message in new:
            text = _text(message)
            if text.lower() == "/start":        # Telegram's own button sends it
                continue
            if hmac.compare_digest(text.upper().encode(), code.encode()):
                if who != st["account"]:        # what the account before had begun is only put on record, see _finish
                    st["doing"] = {root: {**d, "replaced": True} for root, d in st["doing"].items()}
                st.update(account=who, kept=[], seen={str(i): now() for i in came})      # what was written before counts no more
                _save(st, now())
                return ""
            tries += 1
            if tries >= TRIES:
                return f"{TRIES} wrong codes came, so this code is no longer valid. Nothing was linked"
    return f"the code didn't come within {CODE_LASTS // MINUTE} minutes, so it is no longer valid. Nothing was linked" + (f" ({why})" if why else "")


# ---------------------------------------------------------------- the orders

def _many(numbers) -> str:
    n = sorted(numbers)
    return ", ".join(f"#{x}" for x in n[:20]) + (f" and {len(n) - 20} more" if len(n) > 20 else "")


def _which(waiting) -> str:
    if not waiting:
        return "No question is waiting for your answer. You can also send: pause, resume, status."
    return (f"Which question is that for? Put its number first, such as: #{min(waiting)} your answer. Or reply to the message that names it.\n"
            f"Waiting: {_many(waiting)}")


def _status_text(top) -> str:
    """Counts and numbers only: Telegram can read it."""
    recs = top.every_record()
    states = [t.state for r in recs for t in r.tickets().values() if t.state != "CANCELLED"]
    out = [f"{top.root.name}: " + ("paused" if top.paused() else "partly paused" if any(r.paused() for r in recs) else "not paused")
           + (", an autorun is on" if U.active(top) else ", no autorun is on"),
           f"{states.count('INTEGRATED')} of {len(states)} Tickets done, {states.count('IN_PROGRESS') + states.count('AWAITING_VERIFICATION')} under way"]
    waiting = questions(top)
    return "\n".join(out + [f"Waiting for your answer: {_many(waiting)}" if waiting else "No question is waiting for your answer"])


def _since(top, d: dict, *kinds: str) -> list[dict]:
    """The events of these kinds since the order was begun."""
    return [e.get("data") or {} for e in top.events()[0][d["base"]:] if e.get("ev") in kinds]


def _status(top, api, d: dict, no: str) -> tuple[str, str]:
    return (no, "") if no else ("", _status_text(top))


def _pause(top, api, d: dict, no: str) -> tuple[str, str]:
    if not any(e.get("reason") == FROM_PHONE for e in _since(top, d, "pause")):
        if no:
            return no, ""
        if top.paused():
            return "already paused", "It is paused already. To go on, send: resume"
        api.start_pause(top, FROM_PHONE)
    return "", "Paused: nothing new starts, and what runs now finishes. To go on, send: resume"


def _resume(top, api, d: dict, no: str) -> tuple[str, str]:
    if not any(e.get("reason") == FROM_PHONE for e in _since(top, d, "resume")):
        if no:
            return no, ""
        if not (pause := top.paused()):
            return "not paused", "It isn't paused."
        found = len(api.resume_checks(top, pause))      # may ask other computers, so before the lock
        with top.lock():
            if not (pause := top.paused()):
                return "not paused", "It isn't paused."
            top.event("resume", None, reason=FROM_PHONE, paused_since=pause["ts"], findings=found)
            top.rebuild(promote=False)
    seen = [e.get("findings") for e in _since(top, d, "resume") if e.get("reason") == FROM_PHONE][:1]
    return "", "Going on." + (f" Changed during the pause: {seen[0]}. Look at it on the computer." if seen and seen[0] else "")


def _answer(top, api, d: dict, no: str) -> tuple[str, str]:
    q, number = d["question"], d["number"]
    gone = "not waiting", f"Question #{number} isn't waiting for an answer any more."
    rec, tid = top.whose(q["ticket"])
    with rec.lock():
        t = rec.ticket(tid)
        new = [p for p in rec.records("checkpoints", t) if p.name not in d["had"]]
        if _turn(rec.events()[0], t.id) == q["turn"]:           # nobody has moved it since
            if d["again"] and t.get("snag") in ("", q["snag"]):
                # The step before may have broken off within unattended.answer: back to how the question was, and once more from the start
                for p in new:
                    if not (text := T.read(p, "replace")).strip() or "## The user's answer" in text:
                        p.unlink()
                t.set_field("Snag", q["snag"])
                t.set_field("State", "BLOCKED")
            if t.state != "BLOCKED" or t.get("snag") != q["snag"]:
                return gone
            if no:
                return no, ""
            U.answer(rec, api, t, d["text"])
        else:
            body = f"## The user's answer\n\nAsked: {(U.PARKED.match(q['snag']) or {'text': ''})['text']}\n\n{d['text'].strip()}\n"
            mine = rec.clean(body, rec.ticket_worktree(t))
            if not d["again"] or not any(mine in T.read(p, "replace") for p in new):
                return gone                                     # answered at the computer
            run = U.active(rec)
            if run and q["ticket"] in run["tickets"] and t.scope == q["scope"] and not any(q["ticket"] in (e.get("tickets") or {}) for e in _since(top, d, "queue-add")):
                U.queue(rec, [t])                               # it broke off just before this
        rec.rebuild()
    return "", f"Your answer to question #{number} is stored, and its work goes on."


def _finish(top, api, st: dict, now: float, tell) -> None:
    """Carry out the order that `doing` holds for this project, put it on record and tell the user. With a reason not to (`no`), a change
    that a broken-off step has made stays and is put on record, and nothing is begun."""
    root = str(top.root)
    d = st["doing"][root]
    if "why" not in d:                          # else a step got this far and broke off: what came of it stays, whatever has changed since
        no = "its account is no longer the linked one" if d.get("replaced") else "older than a day" if now - d["date"] > DAY else ""
        try:
            d["why"], d["say"] = {"pause": _pause, "resume": _resume, "answer": _answer, "status": _status}[d["order"]](top, api, d, no)
        except api.LoomError as exc:            # its words may quote a file or a question, so Telegram doesn't get them
            d["why"], d["say"] = f"it didn't work: {exc}", "That didn't work. Look at it on the computer."
        _save(st, now)
    if not any(e.get("key") == d["key"] for e in _since(top, d, "phone-order")):
        _record(top, d["order"], d["why"], key=d["key"], **({"question": d["number"]} if "number" in d else {}))
    del st["doing"][root]
    _save(st, now)
    if d["say"] and not d.get("replaced"):
        tell(d["say"])


def _record_others(top, st: dict, now: float) -> None:
    """Put on record what others wrote to the bot: together, so that nobody can fill the record that way."""
    if not (o := st["others"].get(str(top.root))):
        return
    had = [e.get("order") for e in _since(top, o, "phone-order") if e.get("key") == o["key"]]
    for order, n in o["orders"].items():
        if order not in had:
            _record(top, order, "not typed by the linked account in its private chat", key=o["key"], count=n)
    del st["others"][str(top.root)]
    _save(st, now)


def _record(top, order: str, why: str, **more) -> None:
    top.event("phone-order", None, order=order, taken=not why, **({"why": why} if why else {}), **more)


def _one(top, api, st: dict, number: int, message: dict, now: float, tell) -> None:
    """One message of the linked account."""
    order, n, text = _meant(message, lambda number: _title(top, number))
    date = message.get("date")
    old = not _is_number(date) or abs(now - date) > DAY         # far in the future: one of the clocks is wrong, so its age isn't known
    waiting = _known(top) if order == "answer" and not old else {}
    d = {"order": order, "key": secrets.token_hex(6), "date": date, "base": len(top.events()[0]), "again": True}
    why = say = ""
    if old:
        why, say = "older than a day", "That came more than a day ago, so nothing was done. Send it again if it still holds."
    elif order == "answer" and n is None:
        why, say = "no question named", _which(waiting) if text else "weave reads only text."
    elif order == "answer" and n not in waiting:
        why, say = "not waiting", f"No question #{n} is waiting.\n{_which(waiting)}"
    elif order == "answer" and not text:
        why, say = "no answer", f"There is no answer after the number. Such as: #{n} your answer"
    elif order == "answer":
        rec, tid = top.whose(waiting[n]["ticket"])
        d.update(number=n, text=text, question=waiting[n], had=[p.name for p in rec.records("checkpoints", rec.ticket(tid))])
    if why:                                     # nothing is left to do but to say so
        d.update(why=why, say=say)
    root = str(top.root)
    st["doing"][root] = d
    _dealt_with(st, number, now)
    _save(st, now)                              # from here on the message counts, and only once
    st["doing"][root] = {**d, "again": False}
    _finish(top, api, st, now, tell)


def take(loom, api, address: str = "", now=time.time) -> str:
    """"" when it looked, else why it couldn't, or not to the end; what is left comes with the next look."""
    if account() is None:
        return "no account is linked"
    try:
        with _lock(".orders.lock", False):
            return _take(loom.top, api, address or phone.ADDRESS, now)
    except _Busy:
        return "another step reads the bot's messages just now"
    except T.BAD_FILE as exc:
        return T.explain(exc)


def _take(top, api, address: str, now) -> str:
    st, mute = _load(), []

    def tell(text: str) -> None:
        if not mute and phone.send(st["account"], text, address):       # when Telegram is away, one wait is enough
            mute.append(True)

    if st["account"] is None:
        return "no account is linked"
    if str(top.root) in st["doing"]:
        _finish(top, api, st, now(), tell)
    _record_others(top, st, now())
    why, got = "", st["kept"]
    for page in range(PAGES + 1):               # first what a linking left for this
        if page:
            got, why = phone.read(_after(st, now()), address)
        for u in got:
            if not _is_number(i := u.get("update_id")) or str(i) in st["seen"]:
                continue
            typed = _typed_by(u)
            if typed and typed[0] == st["account"]:
                _one(top, api, st, i, typed[1], now(), tell)
                continue
            _dealt_with(st, i, now())
            if isinstance(m := u.get("message"), dict):
                o = st["others"].setdefault(str(top.root), {"key": secrets.token_hex(6), "base": len(top.events()[0]), "orders": {}})
                order = _meant(m)[0]
                o["orders"][order] = o["orders"].get(order, 0) + 1
        if got:                                 # before the next read, which lets Telegram forget these
            st["kept"] = []
            _save(st, now())
        if page and len(got) < PAGE:
            break
    _record_others(top, st, now())
    return why
