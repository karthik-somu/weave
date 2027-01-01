"""phone: the user's own Telegram bot: its token, sending a message and reading new ones (v0.34, docs/proposals/v0-34.md, section 1).

  send(chat, text)       one message to a chat, by its number. "" when Telegram took it, else why not
  read(after=0)          ([update, …], why): the updates after the one with that number, as Telegram gives them
  command(loom, args)    `weave settings phone`, `… on`, `… test` and `… off`
  choices(), choose()    how the news reads and when it comes, as the user set it
  why_not(loom)          why nothing is sent or read here, such as in a Test copy

send and read never raise, and end within `LIMIT` seconds whatever hangs. The token is kept in Keychain or Credential Manager, else in
`~/.weave/phone/token`. Whoever changes this keeps to the following:

- The token is given to a program only on its input, and to Telegram only in the path of a request. No text says it, and none quotes an
  exception or an answer of Telegram's, since both can hold the address, and the token is part of that.
- Requests go straight to `ADDRESS`: no proxy, no redirect, nothing from a variable or a file. Only Python code, a test, gives another.
- `state.json` beside the token says for which bot and since when. Its `store` is written before the store gets a token and goes only once
  the store has let go of it, so `off` never says that a token is gone while it may still be there.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import getpass
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import warnings
from pathlib import Path

import names as N
import news
import system
import textio as T
import workspace

ROWS = [("settings phone", "", "news on your phone through your own Telegram bot: is one set up, and which", N.MORE, False),
        ("settings phone on", "", "set the bot up: you type its token, which isn't shown, and link your account", N.MORE, True),
        ("settings phone test", "", "send one message to your phone, and say whether it arrived", N.MORE, True),
        ("settings phone off", "", "remove the bot's token from this computer", N.MORE, True)]

ADDRESS = "https://api.telegram.org"
ENTRY = "weave-telegram-bot"            # the token's name in Keychain or Credential Manager
ACCOUNT = "weave"
STORE = {"mac": "Keychain", "windows": "Credential Manager"}.get(system.NAME, "")
LIMIT = 17                              # seconds for all of one call: 20 are promised
STEP, STORE_WAIT = 6, 6                 # seconds for one step of the connection, and for the store within a call
PERSON_WAIT = 60                        # the same while the user sits there and may have to unlock the store
MOST = 16 * 1024 * 1024                 # bytes of an answer
TOKEN = re.compile(r"[0-9]{3,20}:[A-Za-z0-9_-]{20,200}")
ON, OFF, TEST = "weave settings phone on", "weave settings phone off", "weave settings phone test"
AGAIN = f"to type it again: {ON}"        # ends every reason for which a new token helps
LATE = "Telegram gave no answer in time"
CONNECTED = """weave is connected. From here you can:
- answer a question that waits: reply to its message, or put its number first, such as: #2 your answer
- hold weave, go on, or ask how things stand: send pause, resume or status"""


# ---------------------------------------------------------------- the system's own password store

def _security(timeout: float, *args: str, stdin: str | None = None) -> tuple[int | None, str]:
    """A Mac's `security`: (exit code, what it printed). None when it isn't there or didn't end in time."""
    if not (exe := shutil.which("security")):
        return None, ""
    try:
        r = subprocess.run([exe, *args], input=stdin or "", capture_output=True, timeout=timeout, **T.TEXT)
    except (OSError, subprocess.SubprocessError):
        return None, ""
    return r.returncode, r.stdout


def _credentials():
    """Windows' Credential Manager: (its library, the type of an entry)."""
    import ctypes
    import ctypes.wintypes as W

    class Credential(ctypes.Structure):
        _fields_ = [("Flags", W.DWORD), ("Type", W.DWORD), ("TargetName", W.LPWSTR), ("Comment", W.LPWSTR), ("LastWritten", W.FILETIME),
                    ("Size", W.DWORD), ("Blob", ctypes.c_void_p), ("Persist", W.DWORD), ("AttributeCount", W.DWORD),
                    ("Attributes", ctypes.c_void_p), ("TargetAlias", W.LPWSTR), ("UserName", W.LPWSTR)]
    lib = ctypes.WinDLL("advapi32", use_last_error=True)
    lib.CredWriteW.argtypes = [ctypes.POINTER(Credential), W.DWORD]
    lib.CredReadW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, ctypes.POINTER(ctypes.POINTER(Credential))]
    lib.CredDeleteW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD]
    lib.CredFree.argtypes, lib.CredFree.restype = [ctypes.c_void_p], None
    return lib, Credential


def _store_put(token: str) -> bool | None:
    """True when the store has it, False when it refused, None when that isn't known."""
    if system.NAME == "mac":
        # on its input, since every program of this computer can see the arguments of another
        code, _ = _security(PERSON_WAIT, "-i", stdin=f"add-generic-password -U -a {ACCOUNT} -s {ENTRY} -X {token.encode().hex()}\n")
        if code:
            return False
    elif system.WINDOWS:
        import ctypes
        lib, credential = _credentials()
        blob = ctypes.create_string_buffer(token.encode(), len(token))
        entry = credential(Type=1, TargetName=ENTRY, UserName=ACCOUNT, Size=len(token), Blob=ctypes.addressof(blob),
                           Persist=2)          # a generic one, for this user on this computer
        if not lib.CredWriteW(ctypes.byref(entry), 0):
            return False
    else:
        return False
    return True if _store_get(PERSON_WAIT) == token else None


def _store_get(timeout: float) -> str:
    if system.NAME == "mac":
        code, out = _security(timeout, "find-generic-password", "-a", ACCOUNT, "-s", ENTRY, "-w")
        return "" if code != 0 else out.strip()
    if system.WINDOWS:
        import ctypes
        lib, credential = _credentials()
        got = ctypes.POINTER(credential)()
        if lib.CredReadW(ENTRY, 1, 0, ctypes.byref(got)):
            try:
                return ctypes.string_at(got.contents.Blob, got.contents.Size).decode("utf-8", "replace")
            finally:
                lib.CredFree(got)
    return ""


def _store_drop() -> bool:
    """Whether the store says that it has no token any more."""
    if system.NAME == "mac":
        code, _ = _security(PERSON_WAIT, "delete-generic-password", "-a", ACCOUNT, "-s", ENTRY)
        return code in (0, 44)                  # 44: there is none
    if system.WINDOWS:
        import ctypes
        lib, _ = _credentials()
        return bool(lib.CredDeleteW(ENTRY, 1, 0)) or ctypes.get_last_error() == 1168       # ERROR_NOT_FOUND
    return True


# ---------------------------------------------------------------- what is kept on this computer

def _folder() -> Path:
    return Path.home() / ".weave" / "phone"


def _file() -> Path:
    return _folder() / "token"


def _part() -> Path:
    """The token's file while it is written. One name, so that what a broken-off write left is found again."""
    return _folder() / "token.new"


def _state() -> dict:
    try:
        d = T.load_json(_folder() / "state.json")
    except T.BAD_FILE:
        return {}
    return d if isinstance(d, dict) else {}


def _bot(state: dict) -> str:
    """The bot that is set up, "" when none is."""
    bot = state.get("bot")
    return bot if isinstance(bot, str) and re.fullmatch(r"[A-Za-z0-9_]{1,64}", bot) else ""


def _put_state(state: dict) -> None:
    if state:
        _own_folder()
        workspace.put(_folder() / "state.json", json.dumps(state) + "\n")
    else:
        (_folder() / "state.json").unlink(missing_ok=True)


def _own_folder() -> None:
    """Only the user's account gets into it. Windows has no modes, but there Python makes a folder with 0o700 one that only the user
    and administrators may open (from 3.11.10, 3.12.4 and 3.13 on)."""
    _folder().parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(FileExistsError):
        os.mkdir(_folder(), 0o700)
    if not system.WINDOWS:
        os.chmod(_folder(), 0o700)


def _write_file(token: str) -> None:
    """A new file each time, which has its mode before it has the token: an old one may be open to others, or opened by them."""
    _own_folder()
    _part().unlink(missing_ok=True)
    fd = os.open(_part(), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(token.encode())
    os.replace(_part(), _file())


def _drop_files() -> None:
    for p in (_file(), _part()):
        p.unlink(missing_ok=True)


def _keep(token: str, bot: str) -> bool:
    """Keep the token of this bot from now on. Whether the system's store has it; else it is in the file."""
    old, known = _state(), False
    if STORE:
        _put_state({**old, "store": True})
        kept = _store_put(token)
        known = kept is True
        old["store"] = kept is not False or old.get("store") is True
    if known:
        _drop_files()
    else:
        _write_file(token)              # `_token` looks there first, so an older one in the store does no harm
    _put_state({"bot": bot, "since": dt.date.today().isoformat(), "store": old.get("store") is True})
    return known


def _token(timeout: float) -> tuple[str, str]:
    """(the token, "") or ("", why there is none)."""
    if not _bot(_state()):
        return "", f"no Telegram bot is set up; to set one up: {ON}"
    try:
        token = T.read(_file()).strip()
    except FileNotFoundError:
        token = _store_get(timeout) if STORE else ""
        where = STORE or "its file"
    except T.BAD_FILE:
        token, where = "", "its file"
    if TOKEN.fullmatch(token):
        return token, ""
    return "", f"{where} didn't give the bot's token; {AGAIN}"


# ---------------------------------------------------------------- what the user chose, and where nothing is sent

def choices() -> dict:
    """{"phone.short": …, "phone.quiet": …} as news.decide takes them. They go with the bot, so they hold for every project here."""
    out = {"phone.short": news.DEFAULT_SHORT, "phone.quiet": news.DEFAULT_QUIET}
    try:
        d = T.load_json(_folder() / "choices.json")
    except T.BAD_FILE:
        return out
    for key in out if isinstance(d, dict) else ():
        with contextlib.suppress(ValueError):       # a file that somebody edited stops no news
            out[key] = checked(key, d[key]) if key in d else out[key]
    return out


def checked(key: str, value):
    """The choice as it is kept, or ValueError."""
    if key == "phone.short":
        if not isinstance(value, bool):
            raise ValueError("on or off")
        return value
    return str(value).strip() if news.parse_quiet(value) else "off"


def choose(key: str, value) -> None:
    _own_folder()
    workspace.put(_folder() / "choices.json", json.dumps({**choices(), key: checked(key, value)}) + "\n")


def why_not(loom) -> str:
    """Why nothing is sent to the phone or read from it here, or "". `loom` is None outside a project."""
    import copies
    import helper
    import spool_far
    import switch
    if loom and (copies.test_copy(loom.top) or copies.unsure(loom.top)):
        return "this is a Test copy of the project, and only the Live copy sends to your phone and reads from it"
    main, pair = switch.mine().get("main"), spool_far.load(str(helper.pair_file()))
    if main == "no" or main != "yes" and pair and not pair.get("off"):       # it works for another computer
        return "this isn't the computer you mainly use, and only that one sends to your phone and reads from it. If it is: weave copies main yes"
    return ""


# ---------------------------------------------------------------- Telegram

class _Line:
    """One request's connection, which its caller can cut off from outside."""

    def __init__(self) -> None:
        self.over, self.conn = threading.Event(), None

    def cut(self) -> None:
        self.over.set()
        if sock := getattr(self.conn, "sock", None):
            with contextlib.suppress(OSError, ValueError):
                sock.shutdown(socket.SHUT_RDWR)


def _why(status: int) -> str:
    """What an error of Telegram's means. Its own words aren't shown: they may quote the address."""
    if status in (401, 404):
        return f"Telegram doesn't know this token; {AGAIN}"
    if status == 403:
        return "Telegram doesn't let the bot write there; write to the bot first"
    if status == 409:
        return "another program reads this bot's messages"
    if status == 429:
        return "Telegram asks for fewer messages; try again later"
    return f"Telegram refused it (error {status})"


def _request(line: _Line, token: str, method: str, args: dict, address: str) -> tuple[object, str]:
    # http.client by itself: urllib would take a proxy from a variable and follow a redirect, with the token in the address
    import http.client
    import ssl
    import urllib.parse
    try:
        to = urllib.parse.urlsplit(address)
        if to.scheme == "https":
            how = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)      # checks certificate and name. The usual context would also log keys for SSLKEYLOGFILE
            how.load_default_certs()
            line.conn = http.client.HTTPSConnection(to.hostname, to.port, timeout=STEP, context=how)
        else:
            line.conn = http.client.HTTPConnection(to.hostname, to.port, timeout=STEP)
        with contextlib.closing(line.conn) as conn:
            conn.connect()
            if line.over.is_set():              # the caller was told that it failed, so it isn't sent any more
                return None, LATE
            conn.request("POST", f"/bot{token}/{method}", json.dumps(args).encode(), {"Content-Type": "application/json"})
            r = conn.getresponse()
            raw = r.read(MOST)
        if r.status != 200:
            return None, _why(r.status)
        d = json.loads(raw)
        if d.get("ok") is not True:
            return None, _why(d["error_code"] if isinstance(d.get("error_code"), int) else 200)
        return d["result"], ""
    except TimeoutError:
        return None, LATE
    except ssl.SSLCertVerificationError:
        return None, "the connection to Telegram isn't safe: its certificate can't be checked on this computer"
    except OSError:
        return None, "Telegram can't be reached from this computer now"
    except Exception:       # noqa: BLE001  whatever it is, its text may hold the token
        return None, "what came back isn't an answer of Telegram's"


def _call(method: str, args: dict, address: str, token: str = "") -> tuple[object, str]:
    """(result, "") or (None, why). In a thread, since nothing else ends a look-up of a name; it doesn't keep the program from ending."""
    line, got = _Line(), []

    def work() -> None:
        try:
            mine, why = (token, "") if token else _token(STORE_WAIT)
            got.append((None, why) if why else _request(line, mine, method, args, address))
        except Exception:       # noqa: BLE001
            got.append((None, "the bot's token can't be read on this computer"))
    try:
        t = threading.Thread(target=work, daemon=True)
        t.start()
        t.join(LIMIT)
    except RuntimeError:
        return None, "this computer can't start anything more now"
    if got:
        return got[0]
    line.cut()
    return None, LATE


def send(chat: int, text: str, address: str = ADDRESS) -> str:
    return _call("sendMessage", {"chat_id": chat, "text": text}, address)[1]


def read(after: int = 0, address: str = ADDRESS) -> tuple[list[dict], str]:
    got, why = _call("getUpdates", {"timeout": 0, **({"offset": after + 1} if after else {})}, address)
    if why:
        return [], why
    if not isinstance(got, list) or not all(isinstance(u, dict) for u in got):
        return [], "what came back isn't an answer of Telegram's"
    return got, ""


# ---------------------------------------------------------------- the command

def _intro() -> str:
    where = f"in {STORE}" if STORE else "in a file that only your account can read"
    return f"""weave can send news to your phone through a Telegram bot of your own.

1. In Telegram, write /newbot to @BotFather and answer its questions.
2. It gives you a token, which is the bot's password. Type it here and nowhere else, also not in a chat with an agent.
3. weave shows a code. Send it to the bot, so that weave knows which account is yours.

Before you do:
- Telegram can read everything the bot sends and everything you write to it.
- The token is kept {where}. A program that runs as you, an agent too, could ask for the token there.
"""


def _on(address: str, link: bool) -> None:
    if not (link and _has_token(address)):
        _ask_token(address)
    if link:
        _link(address)


def _has_token(address: str) -> bool:
    """Whether a set-up that stopped before an account was linked can go on without the token being typed again."""
    import phone_orders
    if not (bot := _bot(_state())) or phone_orders.account() is not None:
        return False
    _, why = _call("getMe", {}, address)
    if why.endswith(AGAIN):
        return False
    if why:
        raise N.Problem(f"{why}. Nothing was changed")
    print(f"The bot @{bot} is set up already, so its token isn't asked for again. To take another bot: {OFF}, then {ON}\n")
    return True


def _link(address: str) -> None:
    import phone_orders
    before = phone_orders.account()
    print()
    try:
        why = phone_orders.link(address)
    except KeyboardInterrupt:
        why = "you stopped it"
    if why:
        raise N.Problem(f"{why}.\n" + ("The account that was linked before stays linked" if before is not None else "The bot is set up, but nothing can be answered from your phone yet")
                        + f". To link an account: {ON}")
    print("Your account is linked. weave takes orders from no other.")
    if why := send(phone_orders.account(), CONNECTED, address):
        print(f"The first message to you didn't arrive: {why}\nThe link stays. To try again: {TEST}")
    else:
        print("A first message to you has arrived in Telegram. It says what you can do from there.")


def _test(address: str) -> None:
    import phone_orders
    if not _bot(_state()) or (to := phone_orders.account()) is None:
        raise N.Problem(f"no account of yours is linked to a bot here, so nothing was sent. To set that up: {ON}")
    if why := send(to, "weave: this is the test message you asked for.", address):
        raise N.Problem(f"the message didn't arrive: {why}")
    print("The message has arrived in Telegram.")


def _ask_token(address: str) -> None:
    print(_intro())
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)      # it would go on and show what is typed
            token = getpass.getpass("The bot's token (it isn't shown): ").strip()
    except (EOFError, getpass.GetPassWarning):
        token = None
    if token is None:
        raise N.Problem("the token can't be typed here without being shown, or none was typed. Nothing was changed")
    if not TOKEN.fullmatch(token):
        raise N.Problem("that isn't a bot's token: it is a number, a colon and a row of letters. Nothing was changed")
    me, why = _call("getMe", {}, address, token)
    bot = _bot({"bot": me.get("username")}) if isinstance(me, dict) else ""
    if not bot:
        raise N.Problem(f"{why or 'Telegram did not say which bot this is'}. Nothing was changed")
    in_store = _keep(token, bot)
    print(f"The bot @{bot} is set up.")
    if STORE and not in_store:
        print(f"{STORE} didn't take the token, so it is in a file that only your account can read: {_file()}")
    print(f"To remove the token: {OFF}")


def _by_hand() -> str:
    return f"remove the entry {ENTRY} in {'Keychain Access' if system.NAME == 'mac' else STORE} yourself"


def _drop(ask: bool) -> bool:
    """Take the token off this computer: False when the system's store may still have it. `ask`: also ask a store that, as far as weave
    knows, never had it."""
    state = _state()
    perhaps = bool(STORE) and (state.get("store") is True or not state and os.path.lexists(_folder() / "state.json"))      # a damaged file tells nothing
    _put_state({"store": True} if perhaps else {})       # from here on nothing is sent, whatever the store does
    _drop_files()
    if STORE and (ask or perhaps) and not _store_drop() and perhaps:
        return False
    _put_state({})
    return True


def leave() -> str:
    """weave is being removed from this computer, and the token with it: "" or what the user still has to do."""
    return "" if not _folder().is_dir() or _drop(False) else f"{STORE} didn't remove the token of your Telegram bot, so {_by_hand()}"


def _off() -> None:
    if not _drop(True):
        raise N.Problem(f"weave sends nothing to your phone any more, but {STORE} didn't remove the token. Try again: {OFF}\nOr {_by_hand()}")
    print("There is no bot's token on this computer now. The bot itself is still in Telegram: @BotFather can delete it, or make its token invalid.")


def _show(loom) -> None:
    import phone_orders
    import settings
    state = _state()
    if not (bot := _bot(state)):
        print(f"No Telegram bot is set up, so weave sends nothing to your phone. To set one up: {ON}")
        if state.get("store") is True:
            print(f"An older token may still be in {STORE}. To remove it: {OFF}")
    else:
        since = state.get("since")
        print(f"The Telegram bot @{bot} is set up" + (f", since {since}." if isinstance(since, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", since) else "."))
        if why := _token(STORE_WAIT)[1]:
            print(f"But it can't be used now: {why}")
        elif phone_orders.account() is None:
            print(f"No account is linked to it, so nothing is sent to your phone, and nothing can be answered from it yet. To go on: {ON}")
        else:
            print(f"Your account is linked: you can answer questions from your phone, and send pause, resume or status. To try it: {TEST}")
        if why := why_not(loom):
            print(f"Nothing is sent from here: {why}")
        print(f"To remove its token: {OFF}")
    print("\n" + settings.listing(settings.every(loom, "phone")))


def command(loom, args: list[str], address: str = "") -> None:
    """Python code that gives an address sets up only the token with `on`, and links the account itself with phone_orders.link."""
    to = address or ADDRESS
    do = {(): lambda: _show(loom), ("on",): lambda: _on(to, not address), ("test",): lambda: _test(to), ("off",): _off}.get(tuple(args[2:]))
    if not do:
        raise N.Problem("`weave settings phone` takes only `on`, `test` or `off` after it. The token is asked for, never typed in the command")
    if args[2:]:
        import creel
        if not creel.is_person():
            raise N.Problem(f"only the user does this, in a terminal of their own, and nothing was changed: weave {' '.join(args)}")
        if args[2] != "off" and (why := why_not(loom)):
            raise N.Problem(f"{why}. Nothing was sent or changed")
    do()
