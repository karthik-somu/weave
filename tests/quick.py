"""What makes the tests quick without testing less: compiled files kept for one run, and starting repos copied from a
template instead of made again for every test. Nothing here is shared between two running tests except to read."""
from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Callable

RUN_LOOM = Path(__file__).resolve().parent / "run_loom.py"
_tmp: Path | None = None


def scratch() -> Path:
    """A folder for this process, removed when it ends."""
    global _tmp
    if _tmp is None:
        _tmp = Path(tempfile.mkdtemp(prefix="weave-tests-"))
        atexit.register(shutil.rmtree, _tmp, ignore_errors=True)
    return _tmp


def keep_compiled() -> None:
    """Every python3 a test starts reuses compiled files, kept outside the repo (tests/parallel.py shares one folder)."""
    os.environ.pop("PYTHONDONTWRITEBYTECODE", None)
    os.environ.setdefault("PYTHONPYCACHEPREFIX", str(scratch() / "pycache"))


def no_background_git() -> None:
    """git tidies a repo in a detached process after a commit or fetch, so files in it could change while a test looks."""
    n = int(os.environ.get("GIT_CONFIG_COUNT", 0))
    for i, (k, v) in enumerate((("maintenance.auto", "false"), ("gc.auto", "0")), n):
        os.environ.update({f"GIT_CONFIG_KEY_{i}": k, f"GIT_CONFIG_VALUE_{i}": v})
    os.environ["GIT_CONFIG_COUNT"] = str(n + 2)


def copy_of(dest: Path, make: Callable[[Path], None]) -> None:
    """`make` builds a folder once per process; `dest` becomes a copy of it, modification times included. The template
    has the same name as `dest`, since `loom warp` writes that name into its config."""
    home = scratch() / f"made-{dest.name}"
    if not home.exists():
        part = scratch() / f"part-{dest.name}"
        shutil.rmtree(part, ignore_errors=True)
        (part / dest.name).mkdir(parents=True)
        make(part / dest.name)
        part.rename(home)
    shutil.copytree(home / dest.name, dest, symlinks=True)


keep_compiled()
no_background_git()
