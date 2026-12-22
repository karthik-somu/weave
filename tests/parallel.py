"""Run every test, several at once: python3 tests/parallel.py [-j N] [-k PART]

The same tests as `python3 -m unittest discover -s tests`, which still works. Each worker is its own process and runs one
test at a time; every test makes its own folder, so none can see another's files."""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import multiprocessing as mp
import os
import shutil
import sys
import tempfile
import time
import traceback
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def every(suite) -> list[unittest.TestCase]:
    return [t for x in suite for t in (every(x) if isinstance(x, unittest.TestSuite) else [x])]


def run_one(test_id: str) -> dict:
    """In a worker: run one test and say how it went."""
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    began = time.time()
    suite = unittest.defaultTestLoader.loadTestsFromName(test_id)
    r = unittest.TestResult()
    suite.run(r)
    bad = [("ERROR", str(t), text) for t, text in r.errors] + [("FAIL", str(t), text) for t, text in r.failures]
    bad += [("UNEXPECTED SUCCESS", str(t), "") for t in r.unexpectedSuccesses]
    return {"id": test_id, "ran": r.testsRun, "bad": bad, "skipped": [(str(t), why) for t, why in r.skipped],
            "seconds": time.time() - began}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-j", type=int, default=0, help="tests at once (default: one per CPU, at least 2)")
    ap.add_argument("-k", default="", help="only tests whose name contains this")
    ap.add_argument("--slowest", type=int, default=0, help="also list the N slowest tests")
    a = ap.parse_args()
    jobs = a.j or max(2, os.cpu_count() or 2)
    pycache = tempfile.mkdtemp(prefix="weave-pycache-")   # before anything imports loom: every worker shares it
    os.environ["PYTHONPYCACHEPREFIX"] = pycache
    sys.pycache_prefix, sys.dont_write_bytecode = pycache, False
    os.environ.pop("PYTHONDONTWRITEBYTECODE", None)
    began = time.time()
    try:
        # importing here also shows a file that can't be imported, as unittest does, and fills the shared cache
        loader = unittest.TestLoader()
        ids = [t.id() for t in every(loader.discover(str(HERE))) if a.k in t.id()]
        bad, skipped, times, ran = [("ERROR", "import", x) for x in loader.errors], [], [], 0
        with cf.ProcessPoolExecutor(jobs, mp_context=mp.get_context("spawn")) as pool:
            waiting = {pool.submit(run_one, i): i for i in ids}
            for f in cf.as_completed(waiting):
                i = waiting[f]
                try:
                    r = f.result()
                except Exception:   # a worker died: that is a failure of the run, never a test left out
                    r = {"ran": 0, "bad": [("ERROR", i, traceback.format_exc())], "skipped": [], "seconds": 0.0}
                ran += r["ran"]
                bad += r["bad"]
                skipped += r["skipped"]
                times.append((r["seconds"], i))
                word = "/".join(sorted({b[0] for b in r["bad"]})) or ("skipped" if r["skipped"] else "ok")
                print(f"{i} ... {word} ({r['seconds']:.1f}s)", flush=True)
    finally:
        shutil.rmtree(pycache, ignore_errors=True)
    for kind, name, text in bad:
        print(f"\n{'=' * 70}\n{kind}: {name}\n{'-' * 70}\n{text}")
    for name, why in skipped:
        print(f"skipped {name}: {why}")
    for s, i in sorted(times, reverse=True)[:a.slowest]:
        print(f"{s:6.1f}s  {i}")
    print(f"\nRan {ran} of {len(ids)} tests in {time.time() - began:.0f}s, {jobs} at once")
    ok = not bad and ran == len(ids) and ran > 0
    print("OK" + (f" (skipped={len(skipped)})" if skipped else "") if ok else f"FAILED ({len(bad)} failures or errors)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
