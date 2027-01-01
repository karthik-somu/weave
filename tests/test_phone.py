"""Telegram: the token and the bot (phone.py, v0.34, section 1). Run: python3 -m unittest discover -s tests -p "test_phone.py"

Nothing here reaches Telegram: `stand_in_telegram.py` answers in its place, and a name is looked up only by a stand-in too. The home
folder, the project and the Mac's `security` are throwaway ones, and the token is made up. What the tests ask of the module:

  send(chat, text, address=…)      one message to a chat, by its number. "" when Telegram took it, else why not
  read(after=0, address=…)         ([update, …], why): the updates after the one with that number, as Telegram gives them, and "" or why
                                   there are none to be had. Neither ever raises, and each ends within 20 seconds, whatever hangs: the
                                   connection, the look-up of a name or the system's password store. So does the program that called it
  command(loom, args, address=…)   `weave settings phone`, `… on` and `… off`, as names.py describes it; `loom` is None outside a project.
                                   It stops with a message by raising names.Problem
  ROWS                             those three, as names.py describes them
  ENTRY                            the name under which the token is in Keychain or Credential Manager, looked at when it is used. The
                                   tests give it another one, so that they never touch the entry of whoever runs them

`address` is Telegram's own, `https://api.telegram.org`, unless Python code gives another one. `on` first says what the user should know,
then asks for the token with `getpass.getpass` as its first question, and asks Telegram which bot it is (getMe). On a Mac the token
goes through `security`, found on PATH as `launchctl` is. `weave settings phone` shows the bot's name and the date as 2026-12-31.
"""
from __future__ import annotations

import base64
import builtins
import contextlib
import ctypes
import datetime as dt
import getpass
import importlib
import io
import json
import logging
import os
import re
import select
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import unittest
import urllib.request  # noqa: F401  (a test patches it)
import uuid
from pathlib import Path
from unittest import mock

import quick
import system
from stand_in_telegram import BOT, SECRET, STUCK, TOKEN, TROUBLES, USER, StandIn

import hubs  # noqa: E402  (quick put the scripts folder on sys.path)
import names  # noqa: E402
import spool  # noqa: E402

SCRIPTS = Path(system.__file__).resolve().parent
AGENTS = ("WEAVE_", "CLAUDECODE", "CLAUDE_", "CODEX_", "CURSOR_", "GROK_", "ANTIGRAVITY_", "PI_")      # what tells loom that an agent types
MAC = system.NAME == "mac"
LIMIT = 20                      # seconds that sending or reading may take
NAME = BOT["username"]
HOW = "weave settings phone on"
WORDS = ("settings phone", "settings phone on", "settings phone off")

# A Mac's `security`, as far as weave can need it. Like the real one it takes commands on its input with `-i` and ends with the code of the
# last; asks at the terminal for a password when `-w` is the last word of `add-generic-password`, and on its input when there is none;
# answers 44 for what isn't there, 45 for what is there already and 36 when it may not ask the user, as over ssh.
SECURITY = r'''
import json, os, shlex, sys, time
here = os.path.dirname(os.path.abspath(__file__))
vault, trouble = os.path.join(here, "vault.json"), os.path.join(here, "trouble")
with open(os.path.join(here, "calls.jsonl"), "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
how = open(trouble).read() if os.path.exists(trouble) else ""
if how == "hangs":
    time.sleep(90)

def fail(code, text):
    print("security: " + text, file=sys.stderr)
    return code

def typed():
    try:
        tty = open("/dev/tty")
    except OSError:
        tty = sys.stdin
    print("password data for new item: \nretype password for new item: ", file=sys.stderr, flush=True)
    a, b = tty.readline(), tty.readline()
    return a.rstrip("\n") if a == b or not b else None

def do(argv):
    if not argv:
        return 0
    verb, rest, opts = argv[0], argv[1:], {}
    if verb not in ("add-generic-password", "find-generic-password", "delete-generic-password"):
        return fail(1, f'unknown command "{verb}"')
    adding = verb.startswith("add")
    while rest:
        k = rest.pop(0)
        if k in ("-U", "-A", "-g") or k == "-w" and not adding:
            opts[k] = True
        elif k == "-w" and not rest:
            opts[k] = typed()
        elif k.startswith("-") and rest:
            opts[k] = rest.pop(0)
        else:
            return fail(2, "usage")
    if how == "refuses":
        return fail(36, "SecKeychainItemCreateFromContent (<default>): User interaction is not allowed.")
    have = json.load(open(vault)) if os.path.exists(vault) else []
    same = [x for x in have if x["s"] == opts.get("-s", x["s"]) and x["a"] == opts.get("-a", x["a"])]
    if adding:
        word = bytes.fromhex(opts["-X"]).decode() if "-X" in opts else opts.get("-w", opts.get("-p", ""))
        if word is None or "-s" not in opts or "-a" not in opts:
            return fail(2, "usage")
        if same and "-U" not in opts:
            return fail(45, "SecKeychainItemCreateFromContent (<default>): The specified item already exists in the keychain.")
        have = [x for x in have if x not in same] + [{"s": opts["-s"], "a": opts["-a"], "w": word}]
    elif not same:
        return fail(44, "SecKeychainSearchCopyNext: The specified item could not be found in the keychain.")
    elif verb.startswith("find"):
        if "-w" in opts:
            print(same[0]["w"])
        elif "-g" in opts:
            print('password: "' + same[0]["w"] + '"', file=sys.stderr)
        return 0
    else:
        have.remove(same[0])
    with open(vault, "w") as f:
        json.dump(have, f)
    return 0

if sys.argv[1:2] != ["-i"]:
    sys.exit(do(sys.argv[1:]))
code = 0
for line in sys.stdin:
    words = shlex.split(line)
    code = do(words)
    if code:
        print(f"{words[0]}: returned {code}", file=sys.stderr)
sys.exit(code)
'''

# loom.py as `weave` starts it, in a program that finds no address by its name: what a test types here can't get to Telegram
OFFLINE = ("import runpy, socket, sys\ndef none(*a, **k): raise socket.gaierror(8, 'no network in a test')\nsocket.getaddrinfo = none\n"
           "sys.argv = sys.argv[1:]\nrunpy.run_path(sys.argv[0], run_name='__main__')")
# The module's own command in a program of its own, as the user: (address, the entry's name, the words)
ASKED = (f"import sys\nsys.path.insert(0, {str(SCRIPTS)!r})\nimport hubs, phone\nhubs.above = lambda: []\nphone.ENTRY = sys.argv[2]\n"
         "phone.command(None, sys.argv[3:], address=sys.argv[1])")
# A caller that ends once it has its answer, where looking up a name takes a minute and a half: (send | read, the entry's name)
CALLER = (f"import json, socket, sys, time\nsys.path.insert(0, {str(SCRIPTS)!r})\nimport phone\nphone.ENTRY = sys.argv[2]\n"
          "def slow(*a, **k):\n    time.sleep(90)\n    raise socket.gaierror(8, 'no such name')\nsocket.getaddrinfo = slow\n"
          "since, where = time.monotonic(), 'http://no-such-host.invalid'\n"
          "why = phone.send(1, 'hello', address=where) if sys.argv[1] == 'send' else phone.read(address=where)[1]\n"
          "print(json.dumps([time.monotonic() - since, bool(why)]), flush=True)")

_started: list[str] | None = None        # what programs were started with, while a test looks


def _watch(event: str, args: tuple) -> None:
    if _started is not None and event in ("subprocess.Popen", "os.exec", "os.posix_spawn", "os.spawn", "os.system"):
        _started.append(repr(args))


sys.addaudithook(_watch)


@contextlib.contextmanager
def programs():
    """Every program this one starts meanwhile, with its arguments and the environment it is given."""
    global _started
    _started = got = []
    try:
        yield got
    finally:
        _started = None


def credential(name: str) -> bytes | None:
    """What Windows' Credential Manager has under a name."""
    import ctypes.wintypes as W

    class Credential(ctypes.Structure):
        _fields_ = [("Flags", W.DWORD), ("Type", W.DWORD), ("TargetName", W.LPWSTR), ("Comment", W.LPWSTR), ("LastWritten", W.FILETIME),
                    ("Size", W.DWORD), ("Blob", ctypes.POINTER(ctypes.c_char)), ("Persist", W.DWORD), ("AttributeCount", W.DWORD),
                    ("Attributes", W.LPVOID), ("TargetAlias", W.LPWSTR), ("UserName", W.LPWSTR)]
    lib = ctypes.WinDLL("advapi32")
    lib.CredFree.argtypes = [W.LPVOID]
    got = ctypes.POINTER(Credential)()
    if not lib.CredReadW(W.LPCWSTR(name), 1, 0, ctypes.byref(got)):
        return None
    try:
        return ctypes.string_at(got.contents.Blob, got.contents.Size)
    finally:
        lib.CredFree(got)


class PhoneTests(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.home, self.project, self.mac = (self.dir / n for n in ("home", "project", "mac"))
        for d in (self.home, self.project, self.mac):
            d.mkdir()
        self.entry = f"weave-test-{uuid.uuid4().hex}"
        env = {k: v for k, v in os.environ.items() if not k.startswith(AGENTS) and not k.lower().endswith("_proxy")}
        env.update(quick.isolated_path(self.dir), **quick.home(self.home))
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        if MAC:
            (self.mac / "security.py").write_text(SECURITY, encoding="utf-8")
            quick.fake_bin(quick.bin_of(env), "security", f'exec {system.quote(sys.executable)} {system.quote(self.mac / "security.py")} "$@"')
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.project)
        self._phone = None
        # the ones that other test files hold, which come back after each test; with `phone`, those that keep a hold of it
        held = {n: sys.modules.get(n) for n in ("phone", "phone_orders", "settings")}
        self.addCleanup(lambda: [sys.modules.pop(n, None) if m is None else sys.modules.update({n: m}) for n, m in held.items()])

    @property
    def phone(self):
        """The module, as a program that has just started has it."""
        if not self._phone:
            sys.modules.pop("phone", None)
            self._phone = importlib.import_module("phone")
            for p in (mock.patch.object(self._phone, "ENTRY", self.entry), mock.patch.object(spool, "terminal", lambda: True),
                      mock.patch.object(hubs, "above", lambda: [])):
                p.start()
                self.addCleanup(p.stop)
            if system.WINDOWS:              # its Credential Manager is the real one
                self.addCleanup(self.try_, "off")
        return self._phone

    def telegram(self, **kw) -> StandIn:
        return self.enterContext(StandIn(**kw))

    # ------------------------------------------------ what a test does

    def weave(self, *words, address: str | None = None, loom=None, token: str = TOKEN) -> str:
        """`weave settings phone …` as the user, who types `token` when asked. What it printed; `self.before` is what they had read by then."""
        out, self.before, phone = io.StringIO(), None, self.phone

        def asked(prompt="", *_, **__):
            self.before = out.getvalue() + str(prompt)
            return token
        with mock.patch.object(getpass, "getpass", asked), mock.patch.object(sys, "stdin", io.StringIO()), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                phone.command(loom, ["settings", "phone", *words], **({"address": address} if address else {}))
            except names.Problem as exc:
                exc.add_note(out.getvalue())
                raise
        return out.getvalue()

    def try_(self, *words, **kw) -> str:
        """The same where it may stop with a message: all that a person or a log could get to see."""
        try:
            return self.weave(*words, **kw)
        except names.Problem as exc:
            return f"{exc}\n" + "".join(traceback.format_exception(exc))

    def set_up(self, telegram: StandIn, **kw) -> str:
        out = self.weave("on", address=telegram.address, **kw)
        self.assertIsNotNone(self.before, "it should ask for the token")
        return out

    def trouble(self, how: str) -> None:
        """What a Mac's password store does from now on: "", "refuses" or "hangs"."""
        (self.mac / "trouble").write_text(how)

    def typed_as(self, *words, given: str | None = None, **env) -> subprocess.CompletedProcess:
        """`weave …` through loom.py, without a terminal unless `env` says so. `given`: what a pipe brings."""
        return subprocess.run([sys.executable, "-c", OFFLINE, str(quick.RUN_LOOM), *words], cwd=self.project, env={**os.environ, **env}, capture_output=True,
                              encoding="utf-8", timeout=60, **({"stdin": subprocess.DEVNULL} if given is None else {"input": given}))

    def at_a_terminal(self, *argv, token: str | None = None, **env) -> tuple[int | None, str]:
        """Run Python in a terminal of its own. Once the terminal shows nothing of what is typed, type the token, or with None end it there.
        Gives the exit code, None when it was ended there, and all that the terminal showed."""
        import pty
        import termios
        own = "import fcntl, os, sys, termios\nos.setsid()\nfcntl.ioctl(0, termios.TIOCSCTTY, 0)\nos.execv(sys.executable, [sys.executable, *sys.argv[1:]])"
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        p = subprocess.Popen([sys.executable, "-c", own, *map(str, argv)], cwd=self.project, env={**os.environ, **env}, stdin=slave, stdout=slave, stderr=slave)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        out, end, asked = b"", time.monotonic() + 60, False
        while time.monotonic() < end:
            if select.select([master], [], [], 0.05)[0]:
                try:
                    out += (got := os.read(master, 65536))
                except OSError:
                    got = b""
                if got:
                    continue
            if p.poll() is not None:
                return p.returncode, out.decode(errors="replace")
            with contextlib.suppress(termios.error):
                if not asked and not termios.tcgetattr(slave)[3] & termios.ECHO:
                    if token is None:
                        return None, out.decode(errors="replace")
                    asked = True
                    os.write(master, token.encode() + b"\n")
        self.fail(f"it neither ended nor asked for the token without showing it:\n{out.decode(errors='replace')}")

    # ------------------------------------------------ what a test looks at

    def vault(self) -> list[str]:
        """The passwords in the stand-in for a Mac's Keychain."""
        p = self.mac / "vault.json"
        return [x["w"] for x in json.loads(p.read_text())] if p.exists() else []

    def in_store(self) -> bool:
        """Whether the system's own password store has the token."""
        if system.WINDOWS:
            got = credential(self.entry) or b""
            return TOKEN.encode() in got or TOKEN.encode("utf-16-le") in got
        return TOKEN in self.vault()

    def holders(self, secret: str = SECRET) -> list[Path]:
        """Every file in the home folder and the project with the token in it."""
        return [p for top in (self.home, self.project) for p in sorted(top.rglob("*")) if p.is_file() and self.told(p.read_bytes().decode("latin-1"), secret)]

    @staticmethod
    def told(text: str, secret: str = SECRET) -> bool:
        """Whether a text gives the token away, also written in another way."""
        whole = TOKEN.encode()
        ways = [secret, secret.encode().hex(), "\0".join(secret), *(base64.b64encode(whole[i:]).decode()[:32] for i in range(3))]
        return any(w in text for w in ways)

    def assertUntold(self, text, where: str) -> None:
        self.assertFalse(self.told(str(text)), f"the token is in {where}:\n{text}")

    def assertPrivate(self, p: Path) -> None:
        self.assertTrue(p.is_relative_to(self.home / ".weave"), p)
        if not system.WINDOWS:              # its files have no such modes
            self.assertEqual(oct(stat.S_IMODE(p.stat().st_mode)), "0o600", p)

    def calls(self, telegram: StandIn) -> list[tuple[str, object]]:
        """Send and read once. What each said, and a failure that got out of it is one of the test."""
        got = []
        for name, call in (("send", lambda: self.phone.send(USER, "hello", address=telegram.address)), ("read", lambda: self.phone.read(address=telegram.address))):
            try:
                got.append((name, call()))
            except Exception:       # noqa: BLE001
                self.assertUntold(traceback.format_exc(), "an exception")
                self.fail(f"{name} stopped its caller:\n{traceback.format_exc()}")
        return got

    # ------------------------------------------------ the Test contract

    def test_only_a_person_types_the_token(self):
        loom = [str(quick.RUN_LOOM), "settings", "phone", "on"]
        tries = {"a pipe": lambda: self.typed_as(*loom[1:], given=TOKEN + "\n", TEST_PERSON="1"),
                 "a timer": lambda: self.typed_as(*loom[1:], TEST_PERSON="1"),
                 "an agent with a terminal": lambda: self.typed_as(*loom[1:], given=TOKEN + "\n", TEST_PERSON="1", TEST_TERMINAL="1", CLAUDE_CODE_SESSION_ID="s1")}
        for who, run in tries.items():
            with self.subTest(who):
                r = run()
                self.assertNotEqual(r.returncode, 0, r.stdout)
                self.assertIn("in a terminal of their own", r.stderr)
                self.assertUntold(r.stdout + r.stderr, "what it says")
                self.assertEqual((self.vault(), self.holders()), ([], []))
        if system.WINDOWS:
            return                          # a test can't have a terminal of its own there
        with self.subTest("an agent in a real terminal"):
            code, text = self.at_a_terminal("-c", OFFLINE, *loom, TEST_PERSON="1", CODEX_THREAD_ID="t1")
            self.assertTrue(code, text)
            self.assertIn("in a terminal of their own", text)
        with self.subTest("a person is asked, and what they type isn't shown"):
            code, text = self.at_a_terminal("-c", OFFLINE, *loom, TEST_PERSON="1")
            self.assertIsNone(code, f"it should wait for the token:\n{text}")
            telegram = self.telegram()
            code, text = self.at_a_terminal("-c", ASKED, telegram.address, self.entry, "settings", "phone", "on", token=TOKEN)
            self.assertEqual(code, 0, text)
            self.assertUntold(text, "the terminal")
            self.assertEqual(self.phone.send(USER, "hello", address=telegram.address), "")       # another program finds the token
            self.assertEqual(telegram.sent, [{"chat": USER, "text": "hello"}])

    def test_kept_in_the_systems_store(self):
        telegram = self.telegram()
        with self.subTest("the system's own store"):
            self.set_up(telegram)
            if MAC:
                self.assertEqual(self.vault(), [TOKEN])
                self.assertEqual(self.holders(), [])
                self.assertUntold((self.mac / "calls.jsonl").read_text(), "the arguments of `security`")
            elif system.WINDOWS and not self.holders():         # over ssh Windows has no such store to give
                self.assertTrue(self.in_store())
            else:
                self.assertEqual(len(self.holders()), 1)
            self.assertEqual(self.phone.send(USER, "hello", address=telegram.address), "")
            self.weave("off")
            self.assertEqual((self.in_store(), self.holders()), (False, []))
        if system.WINDOWS:
            return
        self.trouble("refuses")
        with self.subTest("a private file where there is none, or it refuses"):
            modes, held, top = {}, set(), self.home / ".weave"

            def look(_frame, event, _arg):
                """After every call that Python makes: which modes each file has had, and which held the token."""
                if event not in ("return", "c_return"):
                    return
                for d, _, files in os.walk(top):
                    for f in files:
                        with contextlib.suppress(OSError):
                            p = Path(d, f)
                            st = p.stat()
                            modes.setdefault(st.st_ino, set()).add(stat.S_IMODE(st.st_mode))
                            if SECRET.encode() in p.read_bytes():
                                held.add(st.st_ino)
            umask = os.umask(0)             # so that a file made without a mode of its own is open to everyone
            threading.setprofile(look)
            sys.setprofile(look)
            try:
                self.set_up(telegram)
            finally:
                sys.setprofile(None)
                threading.setprofile(None)
                os.umask(umask)
            (kept,) = self.holders()
            self.assertPrivate(kept)
            self.assertIn(kept.stat().st_ino, held)
            for i in held:                  # whoever opened it while it was open to them goes on reading it
                self.assertEqual({oct(m) for m in modes[i]}, {"0o600"}, "a file that gets the token was open to others before")
            self.assertEqual(self.phone.send(USER, "from the file", address=telegram.address), "")
        with self.subTest("a file that was open to others is private again"):
            for p in self.holders():
                p.chmod(0o644)
            self.set_up(telegram)
            (kept,) = self.holders()
            self.assertPrivate(kept)
        if MAC:
            with self.subTest("the file goes once the store takes the token"):
                self.trouble("")
                self.set_up(telegram)
                self.assertEqual((self.vault(), self.holders()), ([TOKEN], []))

    def test_token_is_nowhere_else(self):
        self.assertEqual(self.typed_as("warp").returncode, 2)       # not a git repo yet
        quick.sh("git init -q -b main && git config user.email t@t && git config user.name t && echo hi > README.md && git add . && git commit -qm init", self.project)
        r = self.typed_as("warp", WEAVE_ROLE="orchestrator", WEAVE_HOSTS="", WEAVE_MODELS_OFFLINE="1", WEAVE_FIBRE_OFFLINE="1")
        self.assertEqual(r.returncode, 0, r.stderr)
        import loom as L
        loom, elsewhere = L.Loom(self.project), self.telegram()
        telegram = self.telegram(elsewhere=elsewhere.address)
        self.phone
        log = io.StringIO()
        handler, root = logging.StreamHandler(log), logging.getLogger()
        level = root.level
        root.addHandler(handler)
        root.setLevel(logging.DEBUG)
        self.addCleanup(root.setLevel, level)
        self.addCleanup(root.removeHandler, handler)

        def look(said, started):
            self.assertUntold(said, "what it says")
            self.assertUntold(started, "the arguments or the environment of a program")
            self.assertUntold(dict(os.environ), "the environment")
            self.assertUntold(log.getvalue(), "a log")
            kept = self.holders()
            self.assertLessEqual(len(kept), 0 if MAC else 1, kept)
            for p in kept:
                self.assertPrivate(p)
            if MAC:
                self.assertUntold((self.mac / "calls.jsonl").read_text(), "the arguments of `security`")

        with programs() as started:
            said = self.set_up(telegram, loom=loom) + self.weave(loom=loom)
        look(said, started)
        for how in TROUBLES:
            with self.subTest(how):
                telegram.trouble = how
                out = io.StringIO()
                with programs() as started, contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                    (_, why), (_, (updates, no_news)) = got = self.calls(telegram)
                    said = [self.try_("on", address=telegram.address, loom=loom), self.try_(loom=loom)]
                look([got, said, out.getvalue()], started)
                self.assertTrue(why and isinstance(why, str), "send should say why it failed")
                self.assertTrue(no_news and isinstance(no_news, str), "read should say why it failed")
                self.assertEqual(updates, [])
        self.assertEqual(elsewhere.connections, 0, "an answer that names another address isn't followed")
        telegram.trouble = ""
        for what, wrong in (("a token with a space in it", TOKEN[:20] + " " + TOKEN[20:]), ("a token with a control sign", TOKEN[:20] + "\x7f" + TOKEN[20:]),
                            ("a token with other letters", TOKEN + "é"), ("another bot's token", TOKEN[:-1] + "R")):
            with self.subTest(what):
                with programs() as started:
                    said = self.try_("on", address=telegram.address, loom=loom, token=wrong)
                for part in (wrong, wrong[11:20], wrong[21:40]):
                    self.assertNotIn(part, said + "".join(started) + log.getvalue())
        with self.subTest("no network"):
            with mock.patch("socket.getaddrinfo", side_effect=socket.gaierror(8, "no network in a test")), programs() as started:
                said = [self.phone.send(USER, "hello"), self.phone.read(), self.try_("on", loom=loom)]
            look(said, started)

    def test_only_telegrams_address(self):
        telegram, elsewhere = self.telegram(), self.telegram()
        self.set_up(telegram)
        bad = elsewhere.address
        variables = {k: bad for k in ("TELEGRAM_API_URL", "TELEGRAM_API_BASE", "TELEGRAM_API", "TELEGRAM_URL", "TELEGRAM_ADDRESS", "TELEGRAM_HOST", "WEAVE_TELEGRAM",
                                      "WEAVE_TELEGRAM_URL", "WEAVE_TELEGRAM_ADDRESS", "WEAVE_PHONE", "WEAVE_PHONE_URL", "WEAVE_PHONE_ADDRESS",
                                      "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")}
        keys = ("address", "url", "api", "host", "server", "base", "base_url", "telegram", "proxy")
        (self.project / ".orchestrator").mkdir()
        lines = "".join(f'{k} = "{bad}"\n' for k in keys)
        (self.project / ".orchestrator" / "config.toml").write_text(f"[phone]\n{lines}[telegram]\n{lines}")
        for p in (self.home / ".weave").rglob("*.json"):        # what weave itself wrote there, with an address put in
            d = json.loads(p.read_text())
            if isinstance(d, dict):
                p.write_text(json.dumps({**d, **dict.fromkeys(keys, bad)}))
        asked = []

        def looked_up(host, port, *_, **__):
            asked.append((host.decode() if isinstance(host, bytes) else host, int(port or 0)))
            raise socket.gaierror(8, "no network in a test")
        # urllib remembers the proxies it found at its first request, which a program that starts now has not made
        with mock.patch.dict(os.environ, variables), mock.patch("urllib.request._opener", None):
            sys.modules.pop("phone")
            phone = self._phone = importlib.import_module("phone")          # a program that starts with these variables
            with mock.patch.object(phone, "ENTRY", self.entry):
                for name, call in (("send", lambda: phone.send(USER, "hello")), ("read", lambda: phone.read()[1]), ("set-up", lambda: self.try_("on"))):
                    with self.subTest(name), mock.patch("socket.getaddrinfo", looked_up):
                        asked.clear()
                        self.assertTrue(call())
                        self.assertEqual(set(asked), {("api.telegram.org", 443)})
                with self.subTest("an address that Python code gives"):
                    self.set_up(telegram)
                    before = len(telegram.sent)
                    self.assertEqual(phone.send(USER, "hello", address=telegram.address), "")
                    self.assertEqual(phone.read(address=telegram.address), ([], ""))
                    self.assertEqual(len(telegram.sent), before + 1)
        self.assertEqual(elsewhere.connections, 0)

    def test_state_without_the_token(self):
        telegram = self.telegram()
        without = self.weave()
        self.assertIn(HOW, without)
        self.assertNotIn(NAME, without)
        days = [dt.date.today().isoformat()]
        shown = self.set_up(telegram)
        days.append(dt.date.today().isoformat())
        state = self.weave()
        self.assertUntold(shown + state, "what it says")
        self.assertNotIn(TOKEN.partition(":")[0], shown + state)        # the token's first half is the bot's number
        self.assertIn(NAME, state)
        self.assertTrue(any(d in state for d in days), f"since when? {state}")
        self.assertUntold(self.weave("off"), "what it says")
        self.assertEqual((self.in_store(), self.holders()), (False, []))
        self.assertEqual(self.weave(), without)
        before = telegram.connections
        (_, why), (_, (updates, no_news)) = self.calls(telegram)
        self.assertTrue(why and no_news and updates == [], (why, updates, no_news))
        self.assertEqual(telegram.connections, before, "without a token there is nothing to ask")
        self.assertUntold(self.weave("off"), "what it says")            # a second time does no harm
        if system.WINDOWS:
            return
        with self.subTest("a token in the file"):
            self.trouble("refuses")
            self.set_up(telegram)
            self.assertIn(NAME, self.weave())
            self.assertUntold(self.try_("off"), "what it says")
            self.assertEqual(self.holders(), [])
        if MAC:
            with self.subTest("a store that keeps it"):
                self.trouble("")
                self.set_up(telegram)
                self.trouble("refuses")
                with self.assertRaises(names.Problem) as said:          # it isn't removed, so it doesn't say so
                    self.weave("off")
                self.assertUntold(said.exception, "what it says")
                self.assertEqual(self.vault(), [TOKEN])
            with self.subTest("and weave can't read what it noted"):
                (self.home / ".weave/phone/state.json").write_text("{")
                with self.assertRaises(names.Problem):
                    self.weave("off")
                with self.assertRaises(names.Problem):                  # also the next time
                    self.weave("off")
                self.trouble("")
                self.weave("off")
                self.assertEqual((self.vault(), self.holders()), ([], []))

    def test_no_network(self):
        telegram = self.telegram()
        self.set_up(telegram)
        with self.subTest("with a network both work"):
            self.assertEqual(self.phone.read(address=telegram.address), ([], ""))
            self.assertEqual(self.phone.send(USER, "Sälty — ok? & 100%", address=telegram.address), "")
            self.assertEqual(telegram.sent, [{"chat": USER, "text": "Sälty — ok? & 100%"}])
            first = telegram.write("yes")
            telegram.write("no")
            updates, why = self.phone.read(address=telegram.address)
            self.assertEqual(([u["message"]["text"] for u in updates], why), (["yes", "no"], ""))
            self.assertEqual((updates[0]["update_id"], updates[0]["message"]["from"]["id"]), (first, USER))
            updates, why = self.phone.read(first, address=telegram.address)
            self.assertEqual(([u["message"]["text"] for u in updates], why), (["no"], ""))

        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            closed = f"http://127.0.0.1:{s.getsockname()[1]}"            # nobody listens there
        got = {}

        def timed(what, call):
            since = time.monotonic()
            try:
                why = call()
            except Exception:       # noqa: BLE001
                why = None
                traceback.print_exc()
            got[what] = (time.monotonic() - since, why)

        def together(places: dict[str, str]) -> None:
            got.clear()
            todo = [threading.Thread(target=timed, args=x, daemon=True) for where, a in places.items() for x in (
                (f"send: {where}", lambda a=a: self.phone.send(USER, "hello", address=a)), (f"read: {where}", lambda a=a: self.phone.read(address=a)[1]))]
            for t in todo:
                t.start()
            end = time.monotonic() + LIMIT + 10
            for t in todo:
                t.join(max(0, end - time.monotonic()))
            self.assertEqual(len(got), len(todo), f"some never ended; these did: {sorted(got)}")
            for what, (seconds, why) in got.items():
                with self.subTest(what):
                    self.assertLessEqual(seconds, LIMIT)
                    self.assertTrue(why and isinstance(why, str), f"it should say why it failed, not {why!r}")

        callers = {}
        for do in ("send", "read"):         # a name that nothing answers for
            callers[do] = (time.monotonic(), subprocess.Popen([sys.executable, "-c", CALLER, do, self.entry], cwd=self.project, stdout=subprocess.PIPE,
                                                              stderr=subprocess.PIPE, encoding="utf-8"))
            self.addCleanup(callers[do][1].communicate)
            self.addCleanup(callers[do][1].kill)
        together({"no one there": closed, **{how: self.telegram(trouble=how).address for how in STUCK}})
        for do, (since, p) in callers.items():
            with self.subTest(f"{do}: the name isn't found"):
                try:
                    out, err = p.communicate(timeout=max(1, since + LIMIT + 15 - time.monotonic()))
                except subprocess.TimeoutExpired:
                    self.fail("the program that called it can't end")
                self.assertEqual(p.returncode, 0, err)
                seconds, failed = json.loads(out)
                self.assertLessEqual(seconds, LIMIT)
                self.assertTrue(failed)
        if MAC:                             # Keychain can open a window and wait for the user
            self.trouble("hangs")
            together({"the password store hangs": telegram.address})

    def test_words_reach_it(self):
        r = self.typed_as("settings", "phone")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(HOW, r.stdout)
        whole = self.typed_as("help", "--all").stdout
        for words in WORDS:
            self.assertRegex(whole, rf"(?m)^ +weave {words}\b")
        self.assertRegex(whole, rf"(?m)^ +{HOW} .*only you, in your own terminal")
        if not system.WINDOWS:              # there it would look at the entry of whoever runs the tests
            off = self.typed_as("settings", "phone", "off", TEST_PERSON="1", TEST_TERMINAL="1")
            self.assertEqual(off.returncode, 0, off.stderr)
        self.assertEqual({r[0] for r in self.phone.ROWS} & set(WORDS), set(WORDS))

    def test_set_up_says_what_telegram_sees(self):
        with mock.patch.object(builtins, "input", side_effect=AssertionError("the token is the first thing it asks for")):
            self.set_up(self.telegram())
        said = [" ".join(x.split()) for x in re.split(r"(?<=[.:!?])\s|\n\s*\n", self.before)]       # what they read before they typed it
        self.assertTrue([x for x in said if re.search(r"Telegram can read\b", x)], said)
        self.assertTrue([x for x in said if re.search(r"\bprogram", x) and re.search(r"\btoken\b", x)], said)


if __name__ == "__main__":
    unittest.main()
