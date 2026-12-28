"""mail: signed jobs and results between a main computer and its Helpers (v0.31, ADR-0043). Standard library only.

A pairing is one secret code that the user carries from one computer to the other. Two keys come from it, one for each
direction, and every message is signed with one of them, over its own name and place too. So a message that someone else
put in the shared folder or the repo, or moved, or changed, is refused before anything in it is read.

One message is one file. A job's commits travel inside it as a git bundle. Three ways carry it:
  Folder   a folder both computers see (Dropbox, a network drive), or `~/.weave/mail` on the Helper's own disk
  GitHub   hidden refs in the project's own private repo, `refs/weave/mail/…`; never a public one's
  There    the main computer's way into a Helper's `~/.weave/mail`, through herdr
"""
from __future__ import annotations

import base64
import binascii
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import machines as MA
import textio as T

JOBS, RESULTS = "to-helper", "to-main"
STATE = "state"
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,80}")
SLUG = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
MAX = 90_000_000            # bytes in one message: GitHub takes no file over 100 MB
SECONDS = 300
REFS = "refs/weave/mail"


class MailError(Exception):
    """A message couldn't be sent or read. Nothing was changed at the other end."""


class Refused(MailError):
    """A message that isn't from the paired computer."""


# ---------------------------------------------------------------- the code, and what is signed with it

def new_code() -> str:
    """128 random bits as the user types them, with two characters that show a typing mistake."""
    raw = base64.b32encode(secrets.token_bytes(16)).decode().rstrip("=")
    text = raw + _check(raw)
    return "-".join(text[i:i + 4] for i in range(0, len(text), 4))


def _check(raw: str) -> str:
    return base64.b32encode(hashlib.sha256(b"weave code " + raw.encode()).digest()).decode()[:2]


def read_code(text: str) -> str:
    """The code without its dashes, or MailError. Never says which part is wrong, and never repeats it."""
    code = re.sub(r"[\s-]", "", text).upper()
    if not re.fullmatch(r"[A-Z2-7]{28}", code) or _check(code[:26]) != code[26:]:
        raise MailError("that isn't a whole pairing code; copy it again from the other computer")
    return code


class Keys:
    """What both computers work out from the code."""

    def __init__(self, code: str):
        self._root = read_code(code).encode()
        self.pair = self._of("name of the pair").hex()[:16]

    def _of(self, what: str) -> bytes:
        return hmac.new(self._root, f"weave pairing 1: {what}".encode(), hashlib.sha256).digest()

    def _mac(self, box: str, name: str, body: str) -> str:
        return hmac.new(self._of(f"key for {box}"), "\0".join([self.pair, box, name, body]).encode(), hashlib.sha256).hexdigest()

    def seal(self, box: str, name: str, body: dict) -> bytes:
        text = json.dumps(body)
        data = json.dumps({"weave": 1, "mac": self._mac(box, name, text), "body": text}).encode()
        if len(data) > MAX:
            raise MailError(f"{name} would be {len(data) // 1_000_000} MB, over the {MAX // 1_000_000} MB that one message may have")
        return data

    def unseal(self, box: str, name: str, data: bytes) -> dict:
        try:
            d = json.loads(data)
            mac, text = d["mac"], d["body"]
            good = hmac.compare_digest(str(mac).encode(), self._mac(box, name, text).encode())
        except (ValueError, KeyError, TypeError, AttributeError, UnicodeError, RecursionError):       # whatever anyone may have put there
            good = False
        if not good:
            raise Refused(f"{name} isn't signed by the computer this one is paired with")
        return json.loads(text)


def job_id() -> str:
    return uuid.uuid4().hex[:20]


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def raw(text: str) -> bytes:
    try:
        return base64.b64decode(text or "", validate=True)
    except (binascii.Error, ValueError) as exc:
        raise MailError("a file in it can't be read") from exc


def save(path: Path, d: dict) -> None:
    """A file only this user reads, whole or not at all."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".new-")        # made 0600
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(d, f, indent=1)
        _into_place(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def load(path: Path) -> dict:
    with contextlib.suppress(FileNotFoundError):
        d = T.load_json(path)
        return d if isinstance(d, dict) else {}
    return {}


def _into_place(tmp: str, path: Path) -> None:
    for left in range(10 if os.name == "nt" else 0, -1, -1):      # Windows refuses while someone reads the old one
        try:
            return os.replace(tmp, path)
        except PermissionError:
            if not left:
                raise
            time.sleep(0.05)


# ---------------------------------------------------------------- the ways

class Folder:
    """`<folder>/weave-mail/<pair>/<box>/<name>`. Only packed messages are in it: nobody works there."""
    slow = False

    def __init__(self, place: str, pair: str):
        self.place, self.top = Path(place).expanduser(), Path(place).expanduser() / "weave-mail" / pair

    def __str__(self) -> str:
        return f"the folder {self.place}"

    def missing(self) -> str:
        return "" if self.place.is_dir() else f"the folder {self.place} isn't there now"

    def names(self, box: str) -> list[str]:
        if why := self.missing():
            raise MailError(why)
        try:
            return sorted(x for x in os.listdir(self.top / box) if NAME.fullmatch(x))
        except FileNotFoundError:
            return []
        except OSError as exc:
            raise MailError(f"can't read {self.place}: {exc.strerror}") from exc

    def read(self, box: str, name: str) -> bytes | None:
        try:
            p = self.top / box / name
            return None if p.is_symlink() or p.stat().st_size > 2 * MAX else p.read_bytes()
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise MailError(f"can't read {self.place}: {exc.strerror}") from exc

    def write(self, box: str, name: str, data: bytes) -> None:
        if why := self.missing():
            raise MailError(why)
        d = self.top / box
        try:
            d.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=d, prefix=".new-")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
                _into_place(tmp, d / name)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(tmp)
                raise
        except OSError as exc:
            raise MailError(f"can't write to {self.place}: {exc.strerror}") from exc

    def delete(self, box: str, name: str) -> None:
        try:
            (self.top / box / name).unlink(missing_ok=True)
        except OSError as exc:
            raise MailError(f"can't delete in {self.place}: {exc.strerror}") from exc


GH_LOGIN = ("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential")


def github_url(slug: str) -> str:
    return f"https://github.com/{slug}.git"


def quiet_git(*args: str, cwd: Path, stdin: bytes | None = None) -> subprocess.CompletedProcess:
    """git with the user's `gh` sign-in, which never stops to ask."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GH_PROMPT_DISABLED": "1"}
    for who in ("AUTHOR", "COMMITTER"):      # the message's own commit says nothing about the user
        env |= {f"GIT_{who}_NAME": "weave", f"GIT_{who}_EMAIL": "weave@localhost"}
    try:
        return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, timeout=SECONDS,
                              **({"stdin": subprocess.DEVNULL} if stdin is None else {"input": stdin}))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise MailError(f"git {args[0]} didn't finish: {exc}") from exc


def visibility(slug: str) -> str:
    """"public", "private" or "internal", as GitHub says now. MailError when it can't be asked: then nothing is sent."""
    try:
        r = subprocess.run(["gh", "repo", "view", slug, "--json", "visibility"], capture_output=True, **T.TEXT, timeout=60,
                           stdin=subprocess.DEVNULL, env={**os.environ, "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"})
        if r.returncode == 0:
            return str(json.loads(r.stdout)["visibility"]).lower()
        why = r.stderr.strip()[-200:]
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError) as exc:
        why = str(exc)
    raise MailError(f"GitHub can't be asked whether {slug} is private ({why}), so nothing goes through it")


class GitHub:
    """`refs/weave/mail/<pair>/<box>/<name>` in one private repo: refs that show in no branch list and start no Actions.
    Each is one commit without a parent, so a message that is deleted leaves nothing in the repo's history."""
    slow = True          # every look is a call to GitHub, so a beat goes less often

    def __init__(self, slug: str, pair: str, scratch: Path):
        if not SLUG.fullmatch(slug):
            raise MailError(f"{slug!r} isn't an owner/name on GitHub")
        self.slug, self.refs, self.dir = slug, f"{REFS}/{pair}", scratch
        self._private = False

    def __str__(self) -> str:
        return f"GitHub ({self.slug})"

    def _git(self, *args: str, stdin: bytes | None = None) -> bytes:
        if not (self.dir / "HEAD").exists():
            self.dir.mkdir(parents=True, exist_ok=True)
            quiet_git("init", "--quiet", "--bare", ".", cwd=self.dir)
        r = quiet_git(*args, cwd=self.dir, stdin=stdin)
        if r.returncode != 0:
            raise MailError(f"{self}: {r.stderr.decode(errors='replace').strip()[-300:]}")
        return r.stdout

    def private(self) -> None:
        """Asked before every write: a repo can be made public between two of them."""
        self._private = False
        if (v := visibility(self.slug)) != "private":
            raise MailError(f"{self.slug} is {v} on GitHub, and a public project's jobs and results never go there, only a private one's. "
                            "Pair through a shared folder or herdr instead")
        self._private = True

    def names(self, box: str) -> list[str]:
        out = self._git(*GH_LOGIN, "ls-remote", github_url(self.slug), f"{self.refs}/{box}/*").decode(errors="replace")
        return sorted(n for x in out.splitlines() if NAME.fullmatch(n := x.rpartition("/")[2]))

    def read(self, box: str, name: str) -> bytes | None:
        ref, here = f"{self.refs}/{box}/{name}", f"refs/read/{box}/{name}"
        try:
            self._git(*GH_LOGIN, "fetch", "--quiet", "--no-tags", "--depth=1", github_url(self.slug), f"+{ref}:{here}")
        except MailError as exc:
            if "couldn't find remote ref" in str(exc):
                return None
            raise
        data = self._git("cat-file", "blob", f"{here}:message")
        self._git("update-ref", "-d", here)
        return data

    def write(self, box: str, name: str, data: bytes) -> None:
        self.private()
        blob = self._git("hash-object", "-w", "--stdin", stdin=data).decode().strip()
        tree = self._git("mktree", stdin=f"100644 blob {blob}\tmessage\n".encode()).decode().strip()
        commit = self._git("commit-tree", tree, "-m", "weave").decode().strip()
        self._git(*GH_LOGIN, "push", "--quiet", "--no-verify", github_url(self.slug), f"+{commit}:{self.refs}/{box}/{name}")

    def delete(self, box: str, name: str) -> None:
        try:
            self._git(*GH_LOGIN, "push", "--quiet", "--no-verify", github_url(self.slug), f":{self.refs}/{box}/{name}")
        except MailError as exc:
            if "remote ref does not exist" not in str(exc):
                raise
        with contextlib.suppress(MailError):         # what was read stays no longer than this, or the disk fills up
            self._git("prune", "--expire=1.hour.ago")


class There:
    """A Helper's own `~/.weave/mail`, from the main computer through herdr (`hc`), with herdr's sign-in as a second proof."""
    slow = False

    def __init__(self, m: MA.Machine, pair: str, ls):
        self.m, self.pair, self.ls, self._home = m, pair, ls, ""

    def __str__(self) -> str:
        return f"herdr ({self.m.hc})"

    def _at(self, box: str, name: str = "") -> str:
        self._home = self._home or MA.home_of(self.m)
        return f"{self._home}/{MA.HOME_DIR}/mail/weave-mail/{self.pair}/{box}" + (f"/{name}" if name else "")

    def _do(self, fn, *args, **kw):
        if why := MA.line_down(self.m, self.ls()):
            raise MailError(why)
        try:
            return fn(self.m, *args, **kw)
        except MA.MachineError as exc:
            raise MailError(str(exc)) from exc

    def names(self, box: str) -> list[str]:
        out = self._do(lambda m: MA.must(m, "sh", "-c", 'ls "$1" 2>/dev/null || true', "sh", self._at(box)))
        return sorted(x for x in out.split() if NAME.fullmatch(x))

    def read(self, box: str, name: str) -> bytes | None:
        def get(m):
            p = self._at(box, name)
            return MA.get(m, p) if MA.exec_(m, "test", "-f", p).code == 0 else None
        return self._do(get)

    def write(self, box: str, name: str, data: bytes) -> None:
        def put(m):
            MA.must(m, "mkdir", "-p", self._at(box))
            tmp = self._at(box, f".new-{uuid.uuid4().hex[:12]}")
            MA.put(m, tmp, data)
            MA.must(m, "mv", "-f", tmp, self._at(box, name))
        self._do(put)

    def delete(self, box: str, name: str) -> None:
        self._do(lambda m: MA.must(m, "rm", "-f", self._at(box, name)))


# ---------------------------------------------------------------- commits inside a message

def pack_for(repo: Path, refs: dict[str, str], has: list[str]) -> dict:
    """What `unpack` needs to make each ref point at its commit where `has` is there already."""
    known = [f"^{x}" for x in dict.fromkeys(has) if re.fullmatch(r"[0-9a-f]{40,64}", x) and MA.has_here(repo, x)][:100]
    data, names = MA.pack(repo, refs, known)
    return {"refs": refs, "bundle": b64(data), "in": names}


def unpack(repo: Path, d: dict) -> None:
    """Put a message's commits into `repo`. git checks that nothing is missing before a ref moves."""
    refs, names = d.get("refs") or {}, d.get("in") or {}
    for ref in refs:
        if not re.fullmatch(r"refs/[A-Za-z0-9][\w./@+-]*", ref) or ".." in ref:
            raise MailError(f"{ref!r} isn't a ref that weave uses")
    if names:
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "bundle"
            f.write_bytes(raw(d["bundle"]))
            r = MA.git_here(repo, "fetch", "--quiet", "--no-tags", "--no-auto-maintenance", str(f), *[f"+{names[x]}:{x}" for x in names])
            if r.returncode != 0:
                raise MailError(f"its commits can't be unpacked: {r.stderr.strip()[-300:]}")
    for ref, sha in refs.items():
        if ref not in names and MA.git_here(repo, "update-ref", ref, sha).returncode != 0:
            raise MailError(f"commit {sha[:9]} isn't here, though the sender thought so")
        if MA.git_here(repo, "rev-parse", "--verify", "--quiet", ref).stdout.strip() != sha:
            raise MailError(f"{ref} didn't arrive as it was sent")
