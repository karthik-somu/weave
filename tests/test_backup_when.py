"""v0.34: when a backup is made, and the last seven (docs/proposals/v0-34.md, section 2).
Run: python3 -m unittest discover -s tests -p "test_backup_when.py"
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

import quick  # noqa: F401  (puts skills/weave/scripts on sys.path and gives an empty home)
from test_loom import LoomTestCase

import backup  # noqa: E402
import loom as L  # noqa: E402


class BackupWhenTests(LoomTestCase):
    def setUp(self):
        super().setUp()
        self.base = Path(os.path.realpath(self.base))
        self.repo = self.base / "proj"
        self.place = self.base / "disk"
        self.place.mkdir()
        self.home_dir = self.base / "home"
        self.home_dir.mkdir()
        self.env = {**self.env, **quick.home(self.home_dir), "GIT_ALLOW_PROTOCOL": "file"}
        self.enterContext(mock.patch.dict(os.environ, self.env, clear=True))

    def put(self, rel: str, text: str) -> Path:
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def set_place(self, place: Path | str) -> None:
        cfg = self.repo / ".orchestrator" / "config.toml"
        escaped = str(place).replace("\\", "\\\\").replace('"', '\\"')
        cfg.write_text(cfg.read_text(encoding="utf-8").rstrip() + f'\n\n[backup]\nplace = "{escaped}"\n', encoding="utf-8")

    def test_occasions(self):
        """Once a place is chosen, one is due at the end of an autorun, at a pause, and at most once an hour while work goes on. Without a place nothing happens."""
        import backup_when as W

        lm = L.Loom(root=self.repo)
        t0 = 1_800_000_000.0

        # Without a place configured or passed: nothing is due and nothing happens
        for occ in (W.END, W.PAUSE, W.WORK):
            self.assertFalse(W.due(lm, occ, now=t0))
            out = W.run(lm, occ, now=t0)
            self.assertEqual(out.status, "none")
            self.assertIsNone(out.backup)
        self.assertEqual(backup.listed(self.place), [])

        # Choose a place in project config
        self.set_place(self.place)
        lm = L.Loom(root=self.repo)

        # While work goes on: first one is due and makes a backup
        self.assertTrue(W.due(lm, W.WORK, now=t0))
        out = W.run(lm, W.WORK, now=t0)
        self.assertEqual(out.status, "made")
        self.assertIsNotNone(out.backup)
        self.assertEqual(len(backup.listed(self.place)), 1)

        # Within the hour: another WORK occasion is not due and does nothing
        self.put("a.txt", "changed within the hour\n")
        self.assertFalse(W.due(lm, W.WORK, now=t0 + W.HOUR - 1))
        out = W.run(lm, W.WORK, now=t0 + W.HOUR - 1)
        self.assertEqual(out.status, "skipped")
        self.assertEqual(len(backup.listed(self.place)), 1)

        # After an hour: WORK is due again and makes a backup
        self.assertTrue(W.due(lm, W.WORK, now=t0 + W.HOUR))
        out = W.run(lm, W.WORK, now=t0 + W.HOUR)
        self.assertEqual(out.status, "made")
        self.assertEqual(len(backup.listed(self.place)), 2)

        # At a pause: due even immediately within the hour
        self.put("b.txt", "changed before pause\n")
        self.assertTrue(W.due(lm, W.PAUSE, now=t0 + W.HOUR + 10))
        out = W.run(lm, W.PAUSE, now=t0 + W.HOUR + 10)
        self.assertEqual(out.status, "made")
        self.assertEqual(len(backup.listed(self.place)), 3)

        # At the end of an autorun: due even immediately within the hour
        self.put("c.txt", "changed before end\n")
        self.assertTrue(W.due(lm, W.END, now=t0 + W.HOUR + 20))
        out = W.run(lm, W.END, now=t0 + W.HOUR + 20)
        self.assertEqual(out.status, "made")
        self.assertEqual(len(backup.listed(self.place)), 4)

    def test_nothing_changed(self):
        """When nothing changed since the last one, no new one is made and the last one's date of checking is renewed."""
        import backup_when as W

        self.set_place(self.place)
        lm = L.Loom(root=self.repo)
        t0 = 1_800_000_000.0

        first = W.run(lm, W.END, now=t0)
        self.assertEqual(first.status, "made")
        self.assertEqual(len(backup.listed(self.place)), 1)
        b1 = first.backup
        self.assertEqual(W.checked_at(b1), first.checked_at)

        # Nothing changed -> no new backup, and the last one's date of checking moves forward
        t1 = t0 + 1800.0
        second = W.run(lm, W.PAUSE, now=t1)
        self.assertEqual(second.status, "unchanged")
        self.assertEqual(second.backup.id, b1.id)
        self.assertEqual(len(backup.listed(self.place)), 1)
        self.assertGreater(second.checked_at, first.checked_at)
        self.assertEqual(W.checked_at(b1), second.checked_at)
        self.assertEqual(W.state(lm)["checked_at"], second.checked_at)

        # Renewed check date also resets the hourly work window
        self.assertFalse(W.due(lm, W.WORK, now=t1 + W.HOUR - 10))

        # Once a file changes, a new backup is made
        self.put("edited.txt", "real change\n")
        t2 = t1 + 60.0
        third = W.run(lm, W.END, now=t2)
        self.assertEqual(third.status, "made")
        self.assertNotEqual(third.backup.id, b1.id)
        self.assertEqual(len(backup.listed(self.place)), 2)

        # If backups are gone from the place, a new one is made even if nothing changed in the repo
        for b in backup.listed(self.place):
            backup.drop(self.place, b)
        fourth = W.run(lm, W.END, now=t2 + 60.0)
        self.assertEqual(fourth.status, "made")
        self.assertEqual(len(backup.listed(self.place)), 1)

    def test_last_seven(self):
        """The newest seven complete ones are kept. An old one goes only after the new one is complete, and an incomplete one never counts as one of the seven."""
        import backup_when as W

        self.set_place(self.place)
        lm = L.Loom(root=self.repo)
        t0 = 1_800_000_000.0

        made = []
        for i in range(7):
            self.put("step.txt", f"step {i}\n")
            out = W.run(lm, W.END, now=t0 + i * 60.0)
            self.assertEqual(out.status, "made")
            self.assertEqual(out.dropped, ())
            made.append(out.backup)

        self.assertEqual(len(backup.listed(self.place)), 7)

        # Add two incomplete folders: neither should count toward the seven
        unfinished = self.place / ".weave-unfinished-abcdef012345"
        unfinished.mkdir()
        (unfinished / ".unfinished").write_text("partial\n", encoding="utf-8")
        broken = self.place / "proj-20260101-000000-fedcba987654"
        broken.mkdir()
        (broken / "backup.json").write_text("{}\n", encoding="utf-8")

        # On the 8th backup, record the order of events: old ones must still exist while make runs,
        # and removals must go through backup.drop only after make completes.
        events = []
        count_during_make = []

        def spy_make(loom_obj, place_obj):
            count_during_make.append(len(backup.listed(place_obj)))
            events.append("make:start")
            res = backup.make(loom_obj, place_obj)
            events.append("make:done")
            return res

        def spy_drop(place_obj, b):
            events.append(f"drop:{b.id}")
            return backup.drop(place_obj, b)

        self.put("step.txt", "step 7\n")
        eighth = W.run(lm, W.END, now=t0 + 7 * 60.0, make=spy_make, drop=spy_drop)
        self.assertEqual(eighth.status, "made")
        self.assertEqual(count_during_make, [7])
        self.assertEqual(events, ["make:start", "make:done", f"drop:{made[0].id}"])
        self.assertEqual(eighth.dropped, (made[0].folder,))
        self.assertFalse(made[0].folder.exists())

        remaining = backup.listed(self.place)
        self.assertEqual(len(remaining), 7)
        self.assertEqual({b.id for b in remaining}, {b.id for b in made[1:]} | {eighth.backup.id})

    def test_a_failure_is_said_once(self):
        """A failed backup never stops the work: it is tried again at the next occasion and said once, and again after a day."""
        import backup_when as W

        self.set_place(self.place)
        lm = L.Loom(root=self.repo)
        t0 = 1_800_000_000.0

        # Start with one complete backup, then change a file
        ok = W.run(lm, W.END, now=t0)
        self.assertEqual(ok.status, "made")
        self.put("work.txt", "unsaved change\n")

        attempts = []

        def fail_make(loom_obj, place_obj):
            attempts.append(1)
            raise backup.BackupError("disk full")

        # First failure: never raises, said once
        t1 = t0 + 60.0
        f1 = W.run(lm, W.PAUSE, now=t1, make=fail_make)
        self.assertEqual(f1.status, "failed")
        self.assertEqual(len(attempts), 1)
        self.assertIn("disk full", f1.note)
        self.assertEqual(len(backup.listed(self.place)), 1)

        # Next occasion (even WORK within the hour): tried again, NOT said again
        t2 = t1 + 60.0
        self.assertTrue(W.due(lm, W.WORK, now=t2))
        f2 = W.run(lm, W.WORK, now=t2, make=fail_make)
        self.assertEqual(f2.status, "failed")
        self.assertEqual(len(attempts), 2)
        self.assertEqual(f2.note, "")

        # Still just under a day later: tried again, still silent
        t3 = t1 + W.DAY - 1.0
        f3 = W.run(lm, W.END, now=t3, make=fail_make)
        self.assertEqual(f3.status, "failed")
        self.assertEqual(len(attempts), 3)
        self.assertEqual(f3.note, "")

        # After a full day: tried again and said again
        t4 = t1 + W.DAY
        f4 = W.run(lm, W.END, now=t4, make=fail_make)
        self.assertEqual(f4.status, "failed")
        self.assertEqual(len(attempts), 4)
        self.assertIn("disk full", f4.note)

        # Immediately after being said again: silent for the next day
        t5 = t4 + 60.0
        f5 = W.run(lm, W.PAUSE, now=t5, make=fail_make)
        self.assertEqual(f5.status, "failed")
        self.assertEqual(f5.note, "")

        # Once a backup succeeds, failure state clears so a new failure later is said once again
        t6 = t5 + 60.0
        recovered = W.run(lm, W.END, now=t6)
        self.assertEqual(recovered.status, "made")
        self.assertEqual(len(backup.listed(self.place)), 2)

        self.put("work.txt", "another change\n")
        t7 = t6 + 60.0
        f6 = W.run(lm, W.END, now=t7, make=fail_make)
        self.assertEqual(f6.status, "failed")
        self.assertIn("disk full", f6.note)

        # Missing/disconnected disk also fails gracefully without stopping work
        missing = W.run(lm, W.END, place=self.base / "not-connected", now=t7 + 60.0)
        self.assertEqual(missing.status, "failed")

    def test_one_at_a_time(self):
        """Two at the same time don't happen, also with a clock that jumped."""
        import backup_when as W

        self.set_place(self.place)
        lm = L.Loom(root=self.repo)
        t0, m0 = 1_800_000_000.0, 50_000.0

        entered = threading.Event()
        release = threading.Event()
        calls = []
        first_out = []

        def slow_make(loom_obj, place_obj):
            calls.append(1)
            entered.set()
            release.wait(timeout=5)
            return backup.make(loom_obj, place_obj)

        t = threading.Thread(target=lambda: first_out.append(W.run(lm, W.END, now=t0, mono=m0, make=slow_make)))
        t.start()
        self.assertTrue(entered.wait(timeout=5), "first backup never entered make")
        try:
            # A second start in-process changes nothing
            second = W.run(lm, W.END, now=t0 + 1.0, mono=m0 + 1.0)
            self.assertEqual(second.status, "busy")
            self.assertIsNone(second.backup)

            # A second start in a separate process also sees the lock and changes nothing
            scripts = str(Path(L.__file__).resolve().parent)
            code = (
                f"import sys; sys.path.insert(0, {scripts!r}); "
                f"import backup_when as W, loom as L; "
                f"out = W.run(L.Loom(root={str(self.repo)!r}), W.END, now={t0 + 2.0!r}); "
                f"print(out.status)"
            )
            proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=self.env, timeout=10)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout.strip(), "busy")
        finally:
            release.set()
            t.join(timeout=10)

        self.assertEqual(len(first_out), 1)
        self.assertEqual(first_out[0].status, "made")
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(backup.listed(self.place)), 1)
        state_before = W.state(lm)

        # Wall clock jumps backwards by 2 hours while work goes on: changes nothing
        self.put("later.txt", "change after clock jump\n")
        self.assertFalse(W.due(lm, W.WORK, now=t0 - 7200.0, mono=m0 + 10.0))
        back = W.run(lm, W.WORK, now=t0 - 7200.0, mono=m0 + 10.0)
        self.assertEqual(back.status, "skipped")
        self.assertEqual(len(backup.listed(self.place)), 1)
        self.assertEqual(W.state(lm), state_before)

        # Once a real monotonic hour passes despite the wall clock still being behind, WORK becomes due
        self.assertTrue(W.due(lm, W.WORK, now=t0 - 3600.0, mono=m0 + W.HOUR))
        after_hour = W.run(lm, W.WORK, now=t0 - 3600.0, mono=m0 + W.HOUR)
        self.assertEqual(after_hour.status, "made")
        self.assertEqual(len(backup.listed(self.place)), 2)

    def test_direct_backup_keeps_its_place(self):
        """A backup made outside the schedule counts among the seven by when it was made, and goes in its turn."""
        import backup_when as W

        self.set_place(self.place)
        lm = L.Loom(root=self.repo)

        def scheduled(text: str):
            self.put("step.txt", text)
            out = W.run(lm, W.END)
            self.assertEqual(out.status, "made")
            return out

        older = [scheduled(f"step {i}\n").backup for i in range(7)]
        self.put("step.txt", "by hand\n")
        direct = backup.make(lm, self.place)

        out = scheduled("after the one by hand\n")
        self.assertEqual(set(out.dropped), {older[0].folder, older[1].folder})
        self.assertIn(direct.id, {b.id for b in backup.listed(self.place)})

        # Five more: all older scheduled ones go first, then the one by hand is still the seventh
        for i in range(5):
            scheduled(f"later {i}\n")
        self.assertIn(direct.id, {b.id for b in backup.listed(self.place)})
        self.assertEqual(scheduled("last\n").dropped, (direct.folder,))

    def test_direct_backup_after_clock_correction(self):
        """A backup made by hand after the clock was set back is not taken for older than the ones dated ahead."""
        import datetime as dt
        import backup_when as W

        self.set_place(self.place)
        lm = L.Loom(root=self.repo)
        clock = [0.0]

        class FakeDateTime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return dt.datetime.fromtimestamp(clock[0], tz=tz)

        with mock.patch.object(backup.dt, "datetime", FakeDateTime):
            ahead = []
            for i in range(7):
                clock[0] = 1_900_000_000.0 + i * 60.0
                self.put("step.txt", f"ahead {i}\n")
                ahead.append(W.run(lm, W.END, now=clock[0]).backup)

            clock[0] = 1_800_000_000.0
            self.put("step.txt", "by hand\n")
            direct = backup.make(lm, self.place)

            clock[0] += 60.0
            self.put("step.txt", "scheduled\n")
            out = W.run(lm, W.END, now=clock[0])

        self.assertEqual(set(out.dropped), {ahead[0].folder, ahead[1].folder})
        self.assertIn(direct.id, {b.id for b in backup.listed(self.place)})

    def test_secret_added_by_hand_is_followed(self):
        """An edit of a secret file that the user added by hand is a change, and it goes along in the next backup."""
        import backup_when as W

        self.put(".gitignore", ".env\n")
        self.put(".env", "TOKEN=made-up-one\n")
        self.set_place(self.place)
        lm = L.Loom(root=self.repo)

        self.assertEqual(W.run(lm, W.END).status, "made")
        with mock.patch.object(backup, "_is_user", lambda: True):
            direct = backup.make(lm, self.place, add=[".env"])
        self.put(".env", "TOKEN=made-up-two\n")

        out = W.run(lm, W.END)
        self.assertEqual(out.status, "made")
        self.assertNotEqual(out.backup.id, direct.id)
        self.assertEqual(out.backup.chosen, (".env",))
        self.assertEqual(W.run(lm, W.END).status, "unchanged")

    def test_schedule_that_cannot_be_saved(self):
        """A complete backup is reported as made when only the schedule can't be saved, and it isn't made again."""
        import backup_when as W

        self.set_place(self.place)
        lm = L.Loom(root=self.repo)
        self.assertEqual(W.run(lm, W.END).status, "made")
        self.put("work.txt", "change\n")

        with mock.patch.object(W, "_save_state", side_effect=OSError("home disk full")):
            first = W.run(lm, W.END)
            second = W.run(lm, W.END)
        self.assertEqual(first.status, "made")
        self.assertIn("home disk full", first.note)
        self.assertNotIn("didn't finish", first.note)
        self.assertEqual(second.status, "unchanged")
        self.assertEqual(second.backup.id, first.backup.id)
        self.assertEqual(len(backup.listed(self.place)), 2)

        # Saved again once it can be
        third = W.run(lm, W.END)
        self.assertEqual((third.status, third.note), ("unchanged", ""))
        self.assertEqual(W.state(lm)["last_id"], first.backup.id)

    def test_failure_is_saved_under_the_lock(self):
        """While a failure is being saved, another start still finds the schedule taken."""
        import backup_when as W

        self.set_place(self.place)
        lm = L.Loom(root=self.repo)
        save = W._save_state
        others = []

        def watched_save(root, data):
            t = threading.Thread(target=lambda: others.append(W.run(lm, W.END, make=fail_make).status))
            if not others:
                others.append("starting")
                t.start()
                t.join(timeout=10)
            save(root, data)

        def fail_make(loom_obj, place_obj):
            raise backup.BackupError("disk full")

        with mock.patch.object(W, "_save_state", watched_save):
            self.assertEqual(W.run(lm, W.END, make=fail_make).status, "failed")
        self.assertEqual(others, ["starting", "busy"])

    def test_nested_untracked_repo_change_triggers_backup(self):
        """Edits in an untracked nested git repo (and a repo nested inside it) count as changes."""
        import backup_when as W

        def init_nested(folder: Path, filename: str, content: str) -> None:
            folder.mkdir(parents=True, exist_ok=True)
            for cmd in (
                ["git", "init", "-q"],
                ["git", "config", "user.name", "Test User"],
                ["git", "config", "user.email", "test@example.com"],
            ):
                subprocess.run(cmd, cwd=folder, check=True, env=self.env)
            (folder / filename).write_text(content, encoding="utf-8")
            subprocess.run(["git", "add", filename], cwd=folder, check=True, env=self.env)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=folder, check=True, env=self.env)

        vendor = self.repo / "vendor"
        init_nested(vendor, "f.txt", "v1\n")
        deep = vendor / "sub"
        init_nested(deep, "g.txt", "g1\n")

        self.set_place(self.place)
        lm = L.Loom(root=self.repo)
        t0 = 1_800_000_000.0

        first = W.run(lm, W.END, now=t0)
        self.assertEqual(first.status, "made")

        # Nothing changed yet
        still = W.run(lm, W.END, now=t0 + 60.0)
        self.assertEqual(still.status, "unchanged")

        # Edit inside the untracked nested repo
        (vendor / "f.txt").write_text("v2\n", encoding="utf-8")
        second = W.run(lm, W.END, now=t0 + 120.0)
        self.assertEqual(second.status, "made")
        self.assertEqual(len(backup.listed(self.place)), 2)

        # Edit inside the repo nested within the untracked nested repo
        (deep / "g.txt").write_text("g2\n", encoding="utf-8")
        third = W.run(lm, W.END, now=t0 + 180.0)
        self.assertEqual(third.status, "made")
        self.assertEqual(len(backup.listed(self.place)), 3)

    def test_flagged_files_trigger_backup(self):
        """Edits to files marked --skip-worktree or --assume-unchanged count as changes."""
        import backup_when as W

        self.put("skip.txt", "orig skip\n")
        self.put("assume.txt", "orig assume\n")
        subprocess.run(["git", "add", "skip.txt", "assume.txt"], cwd=self.repo, check=True, env=self.env)
        subprocess.run(["git", "commit", "-q", "-m", "add flagged files"], cwd=self.repo, check=True, env=self.env)
        subprocess.run(["git", "update-index", "--skip-worktree", "skip.txt"], cwd=self.repo, check=True, env=self.env)
        subprocess.run(["git", "update-index", "--assume-unchanged", "assume.txt"], cwd=self.repo, check=True, env=self.env)

        self.set_place(self.place)
        lm = L.Loom(root=self.repo)
        t0 = 1_800_000_000.0

        first = W.run(lm, W.END, now=t0)
        self.assertEqual(first.status, "made")

        # Edit --skip-worktree file
        self.put("skip.txt", "edited skip\n")
        second = W.run(lm, W.END, now=t0 + 60.0)
        self.assertEqual(second.status, "made")
        self.assertEqual(len(backup.listed(self.place)), 2)

        # Edit --assume-unchanged file
        self.put("assume.txt", "edited assume\n")
        third = W.run(lm, W.END, now=t0 + 120.0)
        self.assertEqual(third.status, "made")
        self.assertEqual(len(backup.listed(self.place)), 3)

    def test_clock_ahead_then_corrected(self):
        """After the clock was ahead and then corrected, retention, latest lookup, and checked_at still work."""
        import datetime as dt
        import backup_when as W

        self.set_place(self.place)
        lm = L.Loom(root=self.repo)
        clock = [dt.datetime(2030, 6, 1, 0, 0, 0, tzinfo=dt.timezone.utc).timestamp()]

        class FakeDateTime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return dt.datetime.fromtimestamp(clock[0], tz=tz)

        with mock.patch.object(backup.dt, "datetime", FakeDateTime):
            future_made = []
            for i in range(7):
                clock[0] = dt.datetime(2030, 6, 1, 0, i, 0, tzinfo=dt.timezone.utc).timestamp()
                self.put("step.txt", f"future {i}\n")
                out = W.run(lm, W.END, now=clock[0], mono=1000.0 + i * 60.0)
                self.assertEqual(out.status, "made")
                future_made.append(out.backup)

            # Clock is corrected back to 2027
            t2027 = dt.datetime(2027, 1, 1, 12, 0, 0, tzinfo=dt.timezone.utc).timestamp()
            clock[0] = t2027
            self.put("step.txt", "real 1\n")
            r1 = W.run(lm, W.END, now=clock[0], mono=2000.0)
            self.assertEqual(r1.status, "made")
            self.assertEqual(r1.dropped, (future_made[0].folder,))
            self.assertTrue(r1.checked_at.startswith("2027-"))

            clock[0] = t2027 + 60.0
            self.put("step.txt", "real 2\n")
            r2 = W.run(lm, W.END, now=clock[0], mono=2060.0)
            self.assertEqual(r2.status, "made")
            self.assertEqual(r2.dropped, (future_made[1].folder,))
            self.assertTrue(r2.checked_at.startswith("2027-"))
            self.assertGreater(r2.checked_at, r1.checked_at)

            # Both 2027 backups survive alongside the newest 5 of the 2030 ones
            ids = {b.id for b in backup.listed(self.place)}
            self.assertIn(r1.backup.id, ids)
            self.assertIn(r2.backup.id, ids)
            self.assertEqual(len(ids), 7)

            # Unchanged project renews r2's check date instead of making a duplicate backup
            clock[0] = t2027 + 300.0
            unch = W.run(lm, W.END, now=clock[0], mono=2300.0)
            self.assertEqual(unch.status, "unchanged")
            self.assertEqual(unch.backup.id, r2.backup.id)
            self.assertGreater(unch.checked_at, r2.checked_at)
            self.assertEqual(W.checked_at(r2.backup), unch.checked_at)

    def test_backward_clock_after_restart(self):
        """After a restart (mono < prev_mono) with a backwards wall clock, WORK and failure reporting don't stall."""
        import backup_when as W

        self.set_place(self.place)
        lm = L.Loom(root=self.repo)
        t_ahead, m_before = 1_900_000_000.0, 50_000.0

        first = W.run(lm, W.END, now=t_ahead, mono=m_before)
        self.assertEqual(first.status, "made")

        # Computer restarts (mono resets to 100.0) with wall clock corrected backwards
        t_now, m_after = 1_800_000_000.0, 100.0
        self.put("after_boot.txt", "changed after reboot\n")
        self.assertTrue(W.due(lm, W.WORK, now=t_now, mono=m_after))
        second = W.run(lm, W.WORK, now=t_now, mono=m_after)
        self.assertEqual(second.status, "made")

        # Re-anchored: within the next hour WORK is not due again
        self.assertFalse(W.due(lm, W.WORK, now=t_now + 60.0, mono=m_after + 60.0))

        # Same for failure reporting: a failure said while the clock was ahead is said again after restart
        def fail_make(loom_obj, place_obj):
            raise backup.BackupError("disk full")

        self.put("fail_boot.txt", "trigger failure\n")
        f1 = W.run(lm, W.END, now=t_ahead, mono=m_before, make=fail_make)
        self.assertEqual(f1.status, "failed")
        self.assertIn("disk full", f1.note)

        f2 = W.run(lm, W.END, now=t_now + 120.0, mono=m_after + 120.0, make=fail_make)
        self.assertEqual(f2.status, "failed")
        self.assertIn("disk full", f2.note)

        # Re-anchored: immediate next failure stays silent
        f3 = W.run(lm, W.END, now=t_now + 180.0, mono=m_after + 180.0, make=fail_make)
        self.assertEqual(f3.status, "failed")
        self.assertEqual(f3.note, "")

    def test_lock_setup_error_reports_failure(self):
        """An OSError creating or opening the lock reports failed with a note, not silent busy."""
        import backup_when as W

        self.set_place(self.place)
        lm = L.Loom(root=self.repo)
        t0 = 1_800_000_000.0

        # Block ~/.weave/backup with a regular file so lock creation fails with OSError on all platforms
        blocker = self.home_dir / ".weave" / "backup"
        blocker.parent.mkdir(parents=True, exist_ok=True)
        blocker.write_text("not a directory\n", encoding="utf-8")

        out = W.run(lm, W.END, now=t0)
        self.assertEqual(out.status, "failed")
        self.assertNotEqual(out.note, "")
        self.assertNotEqual(out.error, "")

        # Once the state folder is usable again, an OSError from inside make is reported as failed (never RuntimeError)
        blocker.unlink()

        def boom(loom_obj, place_obj):
            raise OSError("disk disappeared")

        out2 = W.run(lm, W.END, now=t0 + 60.0, make=boom)
        self.assertEqual(out2.status, "failed")
        self.assertIn("disk disappeared", out2.note)

    def test_lock_error_is_said_once_and_keeps_history(self):
        """A lock that can't be opened is said once, again after a day, and the schedule's history stays."""
        import backup_when as W

        self.set_place(self.place)
        lm = L.Loom(root=self.repo)
        t0, m0 = 1_800_000_000.0, 50_000.0

        self.assertEqual(W.run(lm, W.END, now=t0, mono=m0).status, "made")
        before = W.state(lm)

        # A folder where the lock file belongs: the lock fails, the state can still be written
        lock = next((self.home_dir / ".weave" / "backup").glob("*.lock"), None)
        if lock is None:
            self.skipTest("this system keeps the lock file elsewhere")
        lock.unlink()
        lock.mkdir()

        first = W.run(lm, W.END, now=t0 + 60.0, mono=m0 + 60.0)
        self.assertEqual(first.status, "failed")
        self.assertNotEqual(first.note, "")
        second = W.run(lm, W.END, now=t0 + 120.0, mono=m0 + 120.0)
        self.assertEqual(second.status, "failed")
        self.assertEqual(second.note, "")
        after_day = W.run(lm, W.END, now=t0 + 60.0 + W.DAY, mono=m0 + 60.0 + W.DAY)
        self.assertNotEqual(after_day.note, "")

        kept = W.state(lm)
        for key in ("last_id", "history", "fingerprint"):
            self.assertEqual(kept.get(key), before[key], key)

    def test_fingerprint_matches_make_coverage(self):
        """Fingerprint change detection matches what backup.make captures (checkouts, records, non-records, stashes)."""
        import json
        import backup_when as W

        # Set up worktree, untracked nested repo, skip-worktree file, and ignored .orchestrator record vs non-record
        self.put(".gitignore", ".orchestrator/\n")
        self.put("tracked.txt", "base\n")
        self.put("cfg.txt", "cfg1\n")
        subprocess.run(["git", "add", ".gitignore", "tracked.txt", "cfg.txt"], cwd=self.repo, check=True, env=self.env)
        subprocess.run(["git", "commit", "-q", "-m", "setup"], cwd=self.repo, check=True, env=self.env)
        subprocess.run(["git", "update-index", "--skip-worktree", "cfg.txt"], cwd=self.repo, check=True, env=self.env)

        wt = self.base / "proj-wt"
        subprocess.run(["git", "worktree", "add", "-q", "-b", "wt-branch", str(wt)], cwd=self.repo, check=True, env=self.env)
        nested = self.repo / "nested"
        nested.mkdir()
        for cmd in (
            ["git", "init", "-q"],
            ["git", "config", "user.name", "Test User"],
            ["git", "config", "user.email", "test@example.com"],
        ):
            subprocess.run(cmd, cwd=nested, check=True, env=self.env)
        (nested / "n.txt").write_text("n1\n", encoding="utf-8")
        subprocess.run(["git", "add", "n.txt"], cwd=nested, check=True, env=self.env)
        subprocess.run(["git", "commit", "-q", "-m", "nested init"], cwd=nested, check=True, env=self.env)

        self.put(".orchestrator/custom-record.md", "rec1\n")
        self.put(".orchestrator/STATE.json", '{"v": 1}\n')

        self.set_place(self.place)
        lm = L.Loom(root=self.repo)
        t = 1_800_000_000.0

        first = W.run(lm, W.END, now=t)
        self.assertEqual(first.status, "made")
        manifest = json.loads((first.backup.folder / backup.LIST).read_text(encoding="utf-8"))
        checkout_paths = {c["path"] for c in manifest["checkouts"]}
        self.assertIn(".", checkout_paths)
        self.assertIn("nested", checkout_paths)
        self.assertTrue(any(p.endswith("proj-wt") for p in checkout_paths))

        # Editing a non-record that backup.make leaves out does not trigger a new backup
        self.put(".orchestrator/STATE.json", '{"v": 2}\n')
        t += 60.0
        self.assertEqual(W.run(lm, W.END, now=t).status, "unchanged")

        # Each kind of change that backup.make captures triggers a new backup
        for mutate in (
            lambda: self.put(".orchestrator/custom-record.md", "rec2\n"),
            lambda: (wt / "wt-edit.txt").write_text("in worktree\n", encoding="utf-8"),
            lambda: (nested / "n.txt").write_text("n2\n", encoding="utf-8"),
            lambda: self.put("cfg.txt", "cfg2\n"),
            lambda: (
                self.put("tracked.txt", "stashed\n"),
                subprocess.run(["git", "stash", "push", "-q", "-m", "wip"], cwd=self.repo, check=True, env=self.env),
            ),
        ):
            mutate()
            t += 60.0
            self.assertEqual(W.run(lm, W.END, now=t).status, "made")

    def test_damaged_schedule_file(self):
        """A schedule file that is empty, half-written, unreadable or holds nonsense counts as none: work and backups go on."""
        import backup_when as W

        self.set_place(self.place)
        lm = L.Loom(root=self.repo)
        t0, m0 = 1_800_000_000.0, 50_000.0
        self.assertEqual(W.run(lm, W.END, now=t0, mono=m0).status, "made")
        folder = self.home_dir / ".weave" / "backup"
        schedule = next(folder.glob("*.json"))

        nonsense = (
            '{"last_ok_at": "soon", "last_ok_mono": [], "said_at": "x", "said_mono": {}, "failed_at": "x", '
            '"checked_at": 5, "history": [[1], {}, 2], "last_id": [], "fingerprint": 7}'
        )
        damaged = (b"", b'{"last_id": "ab', b"\xff\x00\xfa", b"[1, 2]", nonsense.encode(), b'{"last_ok_at": NaN}')
        for i, raw in enumerate(damaged, start=1):
            with self.subTest(raw=raw):
                t, m = t0 + i * 60.0, m0 + i * 60.0
                schedule.write_bytes(raw)
                W.state(lm)
                self.assertTrue(W.due(lm, W.WORK, now=t, mono=m))
                self.put("step.txt", f"step {i}\n")
                out = W.run(lm, W.WORK, now=t, mono=m)
                self.assertEqual((out.status, out.note), ("made", ""))
                self.assertFalse(W.due(lm, W.WORK, now=t + 1.0, mono=m + 1.0))       # the file is whole again

                # A failure with a damaged file is still said, and only once
                def fail_make(loom_obj, place_obj):
                    raise backup.BackupError("disk full")

                self.put("step.txt", f"step {i}, again\n")
                schedule.write_bytes(raw)
                self.assertIn("disk full", W.run(lm, W.END, now=t + 2.0, mono=m + 2.0, make=fail_make).note)
                self.assertEqual(W.run(lm, W.END, now=t + 3.0, mono=m + 3.0, make=fail_make).note, "")

        # With the lock failing as well, it is reported and never raised
        lock = next(folder.glob("*.lock"), None)
        if lock is None:
            return
        lock.unlink()
        lock.mkdir()
        schedule.write_bytes(b"")
        self.assertEqual(W.run(lm, W.END, now=t0 + 900.0, mono=m0 + 900.0).status, "failed")

    def test_hour_holds_when_the_schedule_cannot_be_saved(self):
        """Without a schedule that can be saved, work still gets one backup an hour, and a failure is still tried again."""
        import backup_when as W

        self.set_place(self.place)
        lm = L.Loom(root=self.repo)
        t0, m0 = 1_800_000_000.0, 50_000.0

        def fail_make(loom_obj, place_obj):
            raise backup.BackupError("disk full")

        def work(seconds: float, text: str) -> str:
            self.put("step.txt", text)
            is_due = W.due(lm, W.WORK, now=t0 + seconds, mono=m0 + seconds)
            status = W.run(lm, W.WORK, now=t0 + seconds, mono=m0 + seconds).status
            self.assertEqual(is_due, status != "skipped")
            return status

        # The last thing the schedule could save is a failure, so on its own it says "try again" every time
        self.assertEqual(W.run(lm, W.END, now=t0 - 60.0, mono=m0 - 60.0, make=fail_make).status, "failed")
        save = mock.patch.object(W, "_save_state", side_effect=OSError("home disk full"))
        with save:
            self.assertEqual([work(i * 60.0, f"step {i}\n") for i in range(4)], ["made", "skipped", "skipped", "skipped"])
            self.assertEqual(len(backup.listed(self.place)), 1)
            self.assertEqual(work(W.HOUR, "an hour later\n"), "made")

            # A pause doesn't wait for the hour, and one that fails is tried again at the next occasion
            self.put("step.txt", "before the pause\n")
            t, m = t0 + W.HOUR + 60.0, m0 + W.HOUR + 60.0
            self.assertEqual(W.run(lm, W.PAUSE, now=t, mono=m, make=fail_make).status, "failed")
            self.assertEqual(work(W.HOUR + 120.0, "after the pause\n"), "made")
            self.assertEqual(work(W.HOUR + 180.0, "and more\n"), "skipped")

            # A clock that was set back doesn't hold it up
            self.assertEqual(work(-7200.0, "clock set back\n"), "made")

            # Without its disk the place can't be asked: that is a failed backup, not a stop
            self.assertTrue(W.due(lm, W.WORK, place=self.base / "not-connected", now=t))


if __name__ == "__main__":
    unittest.main()
