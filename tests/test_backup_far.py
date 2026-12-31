"""v0.34: a backup on another computer (docs/proposals/v0-34.md, section 2). The other computer is a second home folder behind
the stand-in `ssh` of test_spool.py. Every secret here is made up.
Run: python3 -m unittest discover -s tests -p "test_backup_far.py"
"""
from __future__ import annotations

import contextlib
import io
import os
import shutil
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

import quick
from quick import system
from test_loom import L, sh
from test_spool import FAKE_SSH, SpoolCase

import backup  # noqa: E402  (quick put the scripts folder on sys.path)
import backup_far  # noqa: E402
import spool  # noqa: E402

VALUE = "madeup-51c0ffee77"


class FarCase(SpoolCase):
    def setUp(self):
        super().setUp()
        (self.repo / ".git" / "info" / "exclude").write_text(".env\n")
        (self.repo / ".env").write_text(f"API_TOKEN={VALUE}\n")
        (self.repo / "not committed.txt").write_text("work under way\n")
        self.disk, self.there_at = self.base / "disk", self.far / "backups"
        for d in (self.disk, self.there_at):
            d.mkdir()
        self.patched = mock.patch.dict(os.environ, self.env, clear=True)
        self.patched.start()
        self.addCleanup(self.patched.stop)

    def make(self, place, **kw):
        with contextlib.redirect_stdout(io.StringIO()):
            return backup_far.make(L.Loom(root=str(self.repo)), place, **kw)

    def names(self, folder: Path) -> list[str]:
        return sorted(os.listdir(folder))


def facts(b):
    return b.project, b.size, b.chosen, b.left_out, b.in_commits, b.uncertain, b.missed


class SameTests(FarCase):
    def test_same_three_ways_in(self):
        with mock.patch.object(backup, "_is_user", lambda: True):
            first = [self.make(p, add=[".env"]) for p in (str(self.disk), "mini:backups")]
        self.assertEqual(facts(first[0]), facts(first[1]))
        self.assertEqual(first[1].chosen, (".env",))
        second = [self.make(p) for p in (self.disk, "mini:backups")]
        self.assertEqual(second[1].chosen, (".env",), "what was chosen is read from the newest backup there")
        got = [backup_far.listed(p) for p in (str(self.disk), "mini:backups")]
        self.assertEqual([x.id for x in got[0]], [second[0].id, first[0].id])
        self.assertEqual([x.id for x in got[1]], [second[1].id, first[1].id])
        self.assertEqual(list(map(facts, got[0])), list(map(facts, got[1])))
        self.assertEqual(got[1][0].folder, second[1].folder)
        for x in got[1]:            # it is an ordinary backup on the computer that has it
            self.assertEqual(backup.listed(self.there_at)[got[1].index(x)].id, x.id)
        backup_far.drop(str(self.disk), got[0][1])
        backup_far.drop("mini:backups", got[1][1])
        self.assertEqual([x.id for x in backup_far.listed("mini:backups")], [second[1].id])
        backup_far.drop("mini:backups", got[1][0].folder)           # by its folder too
        self.assertEqual(self.names(self.there_at), [])
        self.assertEqual(len(backup_far.listed(str(self.disk))), 1)
        self.assertEqual(self.names(self.base / ".weave" / "backup-staging"), [], "nothing is left on this computer")
        for place in (str(self.base / "no such disk"), "mini:no such disk"):
            for act in (lambda: self.make(place), lambda: backup_far.listed(place)):
                with self.assertRaisesRegex(backup.BackupError, "there is no folder"):
                    act()
        with self.assertRaisesRegex(backup.BackupError, "Nothing was deleted"):
            backup_far.drop("mini:backups", "elsewhere")


class BreakTests(FarCase):
    def test_a_broken_connection(self):
        (self.repo / "big.bin").write_bytes(os.urandom(2_000_000))
        old = self.make("mini:backups")
        was = self.names(self.there_at)
        code = len(backup_far._far_code())
        steps = [("look", "before", 0), ("list", "before", 0), ("put", "before", 0), ("put", "half", code // 2),
                 ("put", "half", code + 40), ("put", "half", code + 1_000_000)]
        for op, how, at in steps:
            with self.subTest(op=op, how=how, at=at), mock.patch.dict(os.environ, SSH_HALF=str(at)):
                self.trouble(op, how)
                with self.assertRaises(backup.BackupError):
                    self.make("mini:backups")
                self.assertFalse(self.plan_file.exists(), "the break never happened")
                self.assertEqual([x.id for x in backup_far.listed("mini:backups")], [old.id])
                self.assertEqual(self.names(self.there_at), was)
        # the other computer lost its power half-way: what it left is never listed, and the next backup clears it away
        left = self.there_at / ".weave-unfinished-0123456789ab"
        (left / "files").mkdir(parents=True)
        (left / ".unfinished").write_text("x")
        os.utime(left, (time.time() - 3600,) * 2)
        self.assertEqual([x.id for x in backup_far.listed("mini:backups")], [old.id])
        new = self.make("mini:backups")
        self.assertEqual([x.id for x in backup_far.listed("mini:backups")], [new.id, old.id])
        self.assertFalse(left.exists())
        # the answer is lost after it all arrived: the backup is whole, and the message doesn't say there is none
        self.trouble("put", "after")
        with self.assertRaisesRegex(backup.BackupError, "may not be there"):
            self.make("mini:backups")
        last, *rest = backup_far.listed("mini:backups")
        self.assertEqual(([x.id for x in rest], last.size > 2_000_000), ([new.id, old.id], True))
        backup_far.drop("mini:backups", last)
        for how in ("before", "after"):
            self.trouble("drop", how)
            with self.assertRaises(backup.BackupError):
                backup_far.drop("mini:backups", old)
        self.assertEqual([x.id for x in backup_far.listed("mini:backups")], [new.id])


FLIP = '''if want == op and how == "flip":
    os.unlink(plan)
    data = sys.stdin.buffer.read()          # the last byte of the last file
    data = data[:-1] + bytes([data[-1] ^ 1])
    p = start(command, stdin=subprocess.PIPE)
    p.communicate(data); sys.exit(p.returncode)
'''


class CheckedTests(FarCase):
    def test_checked_there(self):
        self.program("ssh", FAKE_SSH.replace('far = os.environ.get("FAR_SYSTEM")', FLIP + 'far = os.environ.get("FAR_SYSTEM")'))
        old = self.make("mini:backups")
        was = self.names(self.there_at)
        self.trouble("put", "flip")
        with self.assertRaisesRegex(backup.BackupError, "mini.*isn't what was sent"):
            self.make("mini:backups")
        self.assertEqual(self.names(self.there_at), was)
        self.assertEqual([x.id for x in backup_far.listed("mini:backups")], [old.id])


class NobodyTests(FarCase):
    def test_nobody_there(self):
        self.program("ssh", FAKE_SSH.replace('if target == "down"', 'if target == "silent":\n    import time; time.sleep(8); sys.exit(255)\nif target == "down"'))
        self.assertLessEqual(backup_far.REACH, 25)
        ways = {"make": self.make, "listed": backup_far.listed, "drop": lambda place: backup_far.drop(place, "gone")}
        for target, why in (("locked-out", "couldn't sign in"), ("silent", "didn't answer")):
            for way, act in ways.items():       # no person, whatever terminal the tests run in
                began = time.monotonic()
                with self.subTest(target, way=way), mock.patch.object(spool, "person", lambda: False), \
                        mock.patch.object(backup_far, "REACH", 2), self.assertRaisesRegex(backup.BackupError, why) as said:
                    act(f"{target}:backups")
                self.assertLess(time.monotonic() - began, 7)
                self.assertNotRegex(str(said.exception), r"[.?!]\s|\n")             # one sentence
                self.assertNotIn("madeup", str(said.exception))
        for stream in ("stdin", "stdout"):      # none at all, as under pythonw.exe: nobody is there
            with self.subTest(no=stream), mock.patch.object(sys, stream, None), \
                    self.assertRaisesRegex(backup.BackupError, "couldn't sign in"):
                backup_far.listed("locked-out:backups")


WINDOWS_LOOK = '''if command.startswith("powershell "):
    print("Windows\\n" + sys.executable); sys.exit(0)
'''


class SpaceTests(FarCase):
    def test_names_with_spaces(self):
        self.program("ssh", FAKE_SSH.replace('if os.environ.get("FAR_PATH")', WINDOWS_LOOK + 'if os.environ.get("FAR_PATH")'))
        folder = "my backups/it's 100% $HOME & more"
        (self.far / folder).mkdir(parents=True)
        for far_system in ("Linux", "Darwin", "Windows"):           # the last gets the command as cmd and PowerShell read it
            with self.subTest(far_system), mock.patch.dict(os.environ, FAR_SYSTEM=far_system):
                made = self.make(f"mini:{folder}")
                self.assertEqual(backup_far.listed(f"mini:~/{folder}")[0].id, made.id)
                backup_far.drop(f"mini:{folder}", made)
                self.assertEqual(self.names(self.far / folder), [])
        here = self.base / "a disk" / "my backups"
        here.mkdir(parents=True)
        self.assertEqual(self.make(str(here)).id, backup_far.listed(str(here))[0].id)
        for place in ("./a:b", str(self.base / "a:b"), Path("x:y")):
            self.assertIsNone(backup_far._elsewhere(place))
        with mock.patch.object(system, "WINDOWS", True):
            self.assertIsNone(backup_far._elsewhere(r"D:\my backups"))
        for bad in ("-oProxyCommand=x:y", "mi ni:y", "mini:"):
            with self.assertRaises(backup.BackupError):
                backup_far.listed(bad)


class CloudTests(FarCase):
    def test_cloud_folders(self):
        folders = ["Dropbox/b", "OneDrive - Example Co/b", "Google Drive/b", "GDrive/My Drive", "Library/Mobile Documents/b",
                   "Library/CloudStorage/Box-Box", "Nextcloud", "marked/b", "synced/b"]
        for top in (self.base, self.far):
            for f in folders:
                (top / f).mkdir(parents=True)
            (top / "marked" / ".dropbox.cache").mkdir()
            (top / "synced" / ".sync_0a1b2c.db").write_text("")
        for f in folders:
            for place, at in ((str(self.base / f), self.base / f), (f"mini:{f}", self.far / f)):
                with self.subTest(place), self.assertRaisesRegex(backup.BackupError, "cloud service syncs"):
                    self.make(place)
                self.assertEqual(self.names(at), [])
        (self.far / ".dropbox").mkdir()             # the program's own settings in the home folder mark nothing
        self.make("mini:backups")
        with mock.patch.dict(os.environ, OneDrive=str(self.disk)), self.assertRaisesRegex(backup.BackupError, "cloud service"):
            self.make(str(self.disk))


if __name__ == "__main__":
    unittest.main()
