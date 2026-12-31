"""What the trial scripts share: the private list of computers, folders that are cleared again, and throwaway homes."""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills" / "weave" / "scripts"))
import textio as T  # noqa: E402

# Made up. The real names, addresses and folders are only in the private file
EXAMPLE = """\
[computers.made-up-linux]
ssh = "made-up-linux"        # a name from your ssh settings, or what you give ssh
system = "linux"             # linux or windows

[computers.made-up-windows]
ssh = "made-up-windows"
system = "windows"
folder = "D:/made-up/trials" # optional: where temporary folders are made there
python = "python"            # optional

[computers.made-up-wsl]
ssh = "made-up-windows"      # WSL, when only Windows answers
system = "linux"
wsl = "Ubuntu"
"""


class TrialError(Exception):
    pass


def private_file() -> Path:
    return Path.home() / ".weave" / "trials.toml"


def computer(name: str) -> dict:
    """What the private file says of one computer."""
    f = private_file()
    how = f"Put each computer in {f}, such as:\n\n{EXAMPLE}"
    try:
        known = T.load_toml(f).get("computers", {}) if f.exists() else {}
    except T.BAD_FILE as exc:
        raise TrialError(T.explain(exc)) from None
    if name not in known:
        raise TrialError(f"there is no computer called {name!r} ({'it is not in' if f.exists() else 'there is no file'} {f}). {how}")
    c = known[name]
    if not isinstance(c, dict) or not isinstance(c.get("ssh"), str) or c["ssh"].startswith("-") or c.get("system") not in ("linux", "windows"):
        raise TrialError(f"[computers.{name}] in {f} needs `ssh` and `system`. {how}")
    if not re.fullmatch(r"[\w.-]*", c.get("wsl", "")) or re.search(r"[\"'$`%]", c.get("python", "")):
        raise TrialError(f"[computers.{name}] in {f}: `wsl` is a distribution's name and `python` a program, both without quotes. {how}")
    return c
