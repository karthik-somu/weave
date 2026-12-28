"""textio: reading and writing text the same way on every system (v0.30, ADR-0041). Standard library only.

UTF-8 is always named, since Python before 3.15 takes the computer's own code page on Windows, and loom writes `\\n` ends.
A file that can't be read as asked raises the usual error with a note saying which file and line; `explain` turns any of
them into the one sentence a command ends with.
"""
from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import time
import tomllib
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl

BAD_FILE = (OSError, UnicodeDecodeError, json.JSONDecodeError, tomllib.TOMLDecodeError)
# for subprocess.run and Popen, in place of text=True: what a program prints is never a reason to stop
TEXT = {"encoding": "utf-8", "errors": "replace"}


def decode(raw: bytes, errors: str = "strict") -> str:
    """Text with `\\n` ends. A byte order mark, which some Windows editors and shells write, isn't part of it."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):          # what `>` writes in Windows PowerShell
        text = raw.decode("utf-16", errors if errors != "surrogateescape" else "replace")
    else:
        text = raw.removeprefix(b"\xef\xbb\xbf").decode("utf-8", errors)
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _bytes(path: Path) -> bytes:
    for left in range(20 if os.name == "nt" else 0, -1, -1):
        try:
            return path.read_bytes()
        except PermissionError:           # Windows refuses for the moment in which another process puts a new file there
            if not left or path.is_dir():
                raise
            time.sleep(0.02)
    return b""


def ask(argv: list[str], cwd: Path | str, stdin: str | None = None) -> subprocess.CompletedProcess:
    """Run a program and give it text as it is: in text mode Python would send `\\r\\n` on Windows."""
    r = subprocess.run(argv, cwd=cwd, capture_output=True, input=None if stdin is None else stdin.encode("utf-8", "surrogateescape"))
    r.stdout, r.stderr = (x.decode("utf-8", "replace").replace("\r\n", "\n") for x in (r.stdout, r.stderr))
    return r


def read(path: Path | str, errors: str = "strict") -> str:
    raw = _bytes(Path(path))
    try:
        return decode(raw, errors)
    except UnicodeDecodeError as exc:
        exc.add_note(f"{path}, line {1 + raw[:exc.start].count(10)}")
        raise


def load_json(path: Path | str):
    text = read(path)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        exc.add_note(f"{path}, line {exc.lineno}")
        raise


def load_toml(path: Path | str) -> dict:
    text = read(path)
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        exc.add_note(str(path))
        raise


def write(path: Path | str, text: str) -> None:
    """What was read with `surrogateescape` gets its own bytes back."""
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="\n") as f:
        f.write(text)


def append(path: Path | str, *lines: str) -> None:
    """Lines at the end, on lines of their own also when the last write broke off half-way. Several commands may do this
    at once, so each waits for its turn: on Windows they would write over each other, and on Linux one can see half of another's."""
    if not lines:
        return
    with open(path, "a+b") as f:
        if os.name != "nt":
            with contextlib.suppress(OSError):      # a disk without locks
                fcntl.flock(f, fcntl.LOCK_EX)
        while os.name == "nt":
            f.seek(0x7FFFFFF0)            # the byte locked: far past the end, since nobody can read a locked one
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                time.sleep(0.005)
        if f.seek(0, os.SEEK_END):
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                lines = ("", *lines)
        f.write("".join(x + "\n" for x in lines).encode("utf-8", "replace"))


def std() -> None:
    """What a command prints and is given on stdin is UTF-8 too, whatever the terminal says."""
    for f in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(f, "reconfigure"):
            f.reconfigure(encoding="utf-8", errors="replace")


def explain(exc: Exception) -> str:
    at = (getattr(exc, "__notes__", None) or [""])[0]
    if isinstance(exc, UnicodeDecodeError):
        return f"{at or 'a file'}: this isn't UTF-8 text; save it as UTF-8 and run this again"
    if isinstance(exc, json.JSONDecodeError):
        return f"{at or 'something loom read'}: not valid JSON ({exc.msg})"
    if isinstance(exc, tomllib.TOMLDecodeError):
        return f"there is a mistake in {at or 'a TOML file'}: {exc}"
    if isinstance(exc, OSError) and exc.filename is not None:
        return f"can't use {os.fsdecode(exc.filename) if isinstance(exc.filename, (str, bytes)) else exc.filename}: {exc.strerror or exc}"
    return str(exc) or type(exc).__name__
