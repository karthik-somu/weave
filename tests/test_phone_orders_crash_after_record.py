"""Breaking test: crash after recording a refused pause must not execute it on recovery."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

import test_phone_orders as _base
from test_loom import L

SCRIPTS = Path(L.__file__).resolve().parent

CRASH_AFTER_RECORD = f"""import os, sys
from pathlib import Path
sys.path.insert(0, {str(SCRIPTS)!r})
import loom as L, phone_orders
project, address = sys.argv[1:]
orig = phone_orders._record
def boom(*a, **kw):
    got = orig(*a, **kw)
    os._exit(9)
phone_orders._record = boom
phone_orders.take(L.Loom(Path(project)), L, address=address)
"""


class BreakCrashAfterRecord(_base.PhoneOrderTests):
    def test_break_after_refused_pause_record_does_not_pause_later(self):
        telegram = self.telegram()
        self.linked(telegram)
        self.loom("tie")
        self.assertTrue(self.paused())

        telegram.write("pause")
        p = subprocess.run(
            [sys.executable, "-c", CRASH_AFTER_RECORD, str(self.repo), telegram.address],
            cwd=self.repo,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            timeout=120,
        )
        self.assertEqual(p.returncode, 9, p.stdout + p.stderr)
        self.assertEqual(self.record(), [("pause", False)])

        self.loom("rethread", "--resume")
        self.assertFalse(self.paused())

        self.take(telegram)
        self.assertFalse(self.paused(), "already-refused pause was applied after the user resumed")
        self.assertEqual(self.record(), [("pause", False)])


for _name in list(dir(_base.PhoneOrderTests)):
    if _name.startswith("test_"):
        setattr(BreakCrashAfterRecord, _name, None)

if __name__ == "__main__":
    unittest.main()
