"""Phone news trial through the local Telegram stand-in (no real Telegram traffic).

Uses the plan: none (runs no agent; uses a local loopback stand-in for Telegram).
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

import common  # noqa: E402
import phone  # noqa: E402
import projects  # noqa: E402
from stand_in_telegram import BOT, TOKEN, USER, StandIn  # noqa: E402


def setup(root: Path) -> tuple[Path, Path]:
    """Create a throwaway home and project for the phone trial."""
    home = root / "home"
    home.mkdir(parents=True, exist_ok=True)
    repo = projects.project(root / "app")
    return repo, home


def _run_stand_in(home: Path) -> int:
    prev = {k: os.environ.get(k) for k in ("HOME", "USERPROFILE")}
    try:
        os.environ["HOME"] = str(home)
        os.environ["USERPROFILE"] = str(home)
        with (
            mock.patch.object(phone, "_store_put", lambda _token: False),
            mock.patch.object(phone, "_store_get", lambda _timeout: ""),
            mock.patch.object(phone, "_store_drop", lambda: True),
            StandIn() as telegram,
        ):
            phone._keep(TOKEN, BOT["username"])
            err = phone.send(USER, "trial-app: finished 1/1 Tickets.", address=telegram.address)
            if err:
                print(f"phone_trial.py: send failed: {err}", file=sys.stderr)
                return 1
            telegram.write("status")
            updates, err = phone.read(address=telegram.address)
            if err:
                print(f"phone_trial.py: read failed: {err}", file=sys.stderr)
                return 1
            print(f"Sent {len(telegram.sent)} message(s) and received {len(updates)} update(s) via stand-in.", flush=True)
            return 0
    finally:
        for k, v in prev.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="phone_trial.py",
        description=(
            "Try sending and reading phone news through the local Telegram stand-in. "
            "Uses the plan: none (runs no agent and makes no outside network calls)."
        ),
    )
    ap.add_argument("--set-up-only", action="store_true", help="make the throwaway project and start no agent")
    ap.add_argument("--keep", action="store_true", help="keep the throwaway folder instead of clearing it")
    a = ap.parse_args(argv)

    common.interruptible()
    try:
        with common.workspace(keep=a.keep) as root:
            repo, home = setup(root)
            print(f"Set up phone trial in {repo}", flush=True)
            if a.set_up_only:
                return 0
            return _run_stand_in(home)
    except common.TrialError as exc:
        print(f"phone_trial.py: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
