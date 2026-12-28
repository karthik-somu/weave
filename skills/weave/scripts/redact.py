"""redact: keep secrets out of what loom writes and prints (ADR-0016).

Two sources: values this machine knows to be secret (the repo's .env files, secret-named shell variables),
and text shaped like a secret (token prefixes, private keys, `API_KEY=...`). What is found becomes
`[redacted: NAME]`. This is a safety net, not a boundary: a secret printed in some other form gets through.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from urllib.parse import quote

import textio as T

# left alone: they appear everywhere, and hiding them would wreck a test log
COMMON = set("""true false none null undefined yes no on off enabled disabled default localhost 127.0.0.1 0.0.0.0
development production staging testing test example sample changeme change-me placeholder password passwd secret token
username postgres mysql redis mongodb admin administrator root guest user missing required invalid expected unset empty
optional hidden masked redacted unknown string number boolean object value values bearer basic""".split())
MIN = 6
PRUNE = {".git", "node_modules", "__pycache__", ".venv", "venv", "site-packages", ".tox", ".orchestrator"}
NOT_REAL = (".example", ".sample", ".template", ".dist", ".ts", ".md")
MAX_FILE = 1_000_000

SECRET_NAME = re.compile(r"(?:^|_)(?:API)?(?:KEY|SECRET|TOKEN|PASS|PASSWORD|PASSWD|PWD|PASSPHRASE|CREDENTIAL|PRIVATE|"
                         r"DSN|SALT|PAT|WEBHOOK)S?(?:_|$)")
WORDS = re.compile(r"[A-Za-z]+(?:[-_. @/:]+[A-Za-z]+)*")
NUMBERS = re.compile(r"[\d.:,_/ +-]+")
PLAIN_URL = re.compile(r"\w+://[^/@?#\s]+(?:/[\w.-]{0,15})*/?")  # no login, query or long path part (a webhook has one)
ENV_LINE = re.compile(r"""^[ \t]*(?:export[ \t]+)?(?P<k>[A-Za-z_][\w.-]*)[ \t]*=[ \t]*
                          (?:"(?P<d>(?:\\.|[^"\\])*)"|'(?P<s>[^']*)'|(?P<p>[^\n]*))""", re.M | re.X | re.S)


def secret_name(name: str) -> bool:
    return bool(SECRET_NAME.search(re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).replace("-", "_").upper()))


def common(v: str) -> bool:
    return len(v) < MIN or v.lower() in COMMON


def parse_env(text: str) -> dict[str, str]:
    out = {}
    for m in ENV_LINE.finditer(text):
        if m["d"] is not None:
            v = re.sub(r"\\(.)", lambda e: {"n": "\n", "r": "\r", "t": "\t"}.get(e[1], e[1]), m["d"], flags=re.S)
        elif m["s"] is not None:
            v = m["s"]
        else:
            v = re.split(r"\s#", m["p"], maxsplit=1)[0].strip()
        out[m["k"]] = v
    return out


def env_values(*dirs: Path) -> list[tuple[str, str]]:
    """Every NAME, value pair in the .env-style files under these folders."""
    out = []
    for top in dirs:
        for d, subs, files in os.walk(top):
            subs[:] = [] if "pyvenv.cfg" in files else [s for s in subs if s not in PRUNE]
            for f in files:
                if not (f.startswith(".env") or f.endswith(".env")) or f.endswith(NOT_REAL):
                    continue
                p = Path(d) / f
                try:
                    if p.is_file() and p.stat().st_size <= MAX_FILE:
                        out += parse_env(T.read(p, "replace")).items()
                except OSError:
                    continue  # unreadable for loom is unreadable for the commands it runs
    return out


def _worth_hiding(name: str, v: str) -> bool:
    if common(v) or v.startswith("$"):
        return False
    if v[0] in "/~." and len(v) < 1024 and os.path.exists(os.path.expanduser(v)):
        return False  # a folder or file on this machine
    named = secret_name(name)
    if v.isdigit():
        return named and len(v) >= 8
    return named or (len(v) >= 8 and not any(p.fullmatch(v) for p in (WORDS, NUMBERS, PLAIN_URL)))


def _forms(name: str, value: str):
    """The strings to look for: the value, its login part and long lines, each also as a URL or JSON would carry it."""
    parts = [value]
    if m := re.search(r"://[^:/@\s]*:(.+)@", value):
        parts.append(m[1])
    if "\n" in value:
        parts += [line for line in value.splitlines() if len(line) >= 12]
    for p in parts:
        if not common(p):
            yield from {p, quote(p, safe=""), quote(p), json.dumps(p)[1:-1]}


_N = r"(?<![A-Za-z0-9_-])"
SHAPES = [
    ("private key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|\Z)", re.S)),
    ("GitHub token", re.compile(_N + r"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")),
    ("GitLab token", re.compile(_N + r"glpat-[A-Za-z0-9_-]{16,}")),
    ("AWS key", re.compile(_N + r"(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Z0-9])")),
    ("Google key", re.compile(_N + r"(?:AIza[A-Za-z0-9_-]{35}|ya29\.[A-Za-z0-9_-]{20,}|GOCSPX-[A-Za-z0-9_-]{20,})")),
    ("Slack token", re.compile(_N + r"xox[a-z]-[A-Za-z0-9-]{10,}|(?<=hooks\.slack\.com/services/)[A-Za-z0-9/]+")),
    ("API key", re.compile(_N + r"(?:sk-[A-Za-z0-9_-]{20,}|[sr]k_(?:live|test)_[A-Za-z0-9]{10,}|npm_[A-Za-z0-9]{36}|"
                           r"pypi-[A-Za-z0-9_-]{40,}|hf_[A-Za-z0-9]{30,}|dop_v1_[a-f0-9]{40,}|SG\.[\w-]{16,}\.[\w-]{16,})")),
    ("JWT", re.compile(_N + r"eyJ[A-Za-z0-9_-]{6,}\.eyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]+")),
    ("authorization", re.compile(r"(?i)(?<=\bbearer )[A-Za-z0-9._~+/=-]{8,}|(?<=authorization: basic )[A-Za-z0-9+/=]{8,}")),
]
URL_LOGIN = re.compile(r"(?P<pre>\b[a-z][a-z0-9+.-]{1,20}://[^\s:/@]{0,80}:)(?P<v>[^\s@/]+)(?=@)", re.I)
FLAG = re.compile(r"(?P<pre>(?<!\S)--?(?:password|passwd|token|secret|api-?key)[ =])(?P<v>[^\s\-\[$<][^\s]{5,})", re.I)
ASSIGN = re.compile(
    _N + r"(?P<name>(?:[A-Za-z0-9_-]{0,60}?(?:secret|token|passwd|password|passphrase|api[_-]?key|access[_-]?key|private[_-]?key|"
         r"credential)[A-Za-z0-9_-]{0,40}|(?-i:[A-Z0-9_]{1,60}_(?:KEY|PASS|PWD|PAT|DSN|SALT))))"
         r"(?P<sep>[\"']?[ \t]*(?:=>|[:=])[ \t]*)(?:\"(?P<d>[^\"\n]+)\"|'(?P<s>[^'\n]+)'|(?P<p>[^\s\"',;)}\]]+))", re.I)


def _assigned(m: re.Match) -> str | None:
    """The value of a `NAME=value` match, when it looks like a real one."""
    v = next(x for x in (m["d"], m["s"], m["p"]) if x is not None)
    if common(v.strip()) or v[0] in "$<[{(*%" or (v.isdigit() and len(v) < 8):
        return None
    if m["p"] is not None:
        if "(" in v:
            return None  # code: token = get_token()
        tight = m["sep"] == "="
        if not tight and not any(c.isdigit() for c in v):
            return None  # prose: "token: expected identifier"
    return v


def _plain(v) -> bool:
    return isinstance(v, str) or (isinstance(v, list) and all(isinstance(x, str) for x in v))


class Redactor:
    def __init__(self, values):
        """`values`: {NAME: value}, or (NAME, value) pairs."""
        self.names: dict[str, str] = {}
        for name, value in (values.items() if isinstance(values, dict) else values):
            if _worth_hiding(name, value):
                for form in _forms(name, value):
                    self.names.setdefault(form, name)
        alts = []
        for v in sorted(self.names, key=len, reverse=True):
            e = re.escape(v)
            # a short or wordy value must stand alone, so it can't blank out part of some other word
            alts.append(rf"(?<![A-Za-z0-9]){e}(?![A-Za-z0-9])" if len(v) < 8 or WORDS.fullmatch(v) else e)
        self.known = re.compile("|".join(alts)) if alts else None

    def scan(self, text: str) -> tuple[str, list[str]]:
        """The text with secrets replaced, and what was replaced (names or kinds, never values)."""
        hit: set[str] = set()

        def mark(name: str) -> str:
            hit.add(name)
            return f"[redacted: {name}]"

        if self.known:
            text = self.known.sub(lambda m: mark(self.names[m[0]]), text)
        for kind, rx in SHAPES:
            text = rx.sub(lambda m: mark(kind), text)
        for kind, rx in (("URL password", URL_LOGIN), ("password option", FLAG)):
            text = rx.sub(lambda m: m[0] if common(m["v"]) or m["v"][0] in "$[<{" else m["pre"] + mark(kind), text)

        def assign(m: re.Match) -> str:
            v = _assigned(m)
            if v is None:
                return m[0]
            at = m.end("sep") - m.start() + (m["p"] is None)
            return m[0][:at] + mark(m["name"]) + m[0][at + len(v):]

        return ASSIGN.sub(assign, text), sorted(hit)

    def clean(self, text: str) -> str:
        return self.scan(text)[0]

    def clean_obj(self, obj, skip: frozenset[str] = frozenset()):
        """Every string inside dicts and lists. Dict keys stay as they are, and so do plain strings under `skip` keys."""
        if isinstance(obj, str):
            return self.clean(obj)
        if isinstance(obj, list):
            return [self.clean_obj(x, skip) for x in obj]
        if isinstance(obj, dict):
            return {k: v if k in skip and _plain(v) else self.clean_obj(v, skip) for k, v in obj.items()}
        return obj
