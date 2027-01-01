"""v0.34: restoring a project from a backup (docs/proposals/v0-34.md, section 2). Every secret here is made up.
Run: python3 -m unittest discover -s tests -p "test_backup_restore.py"
"""
from __future__ import annotations

import datetime as dt
import fnmatch
import hashlib
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import quick
from test_loom import LoomTestCase, sh

import allowance  # noqa: E402
import backup  # noqa: E402
import copies  # noqa: E402
import hidden  # noqa: E402
import loom as L  # noqa: E402
import spool_far as F  # noqa: E402
import system  # noqa: E402


class BackupRestoreTests(LoomTestCase):
    def setUp(self):
        super().setUp()
        import backup_restore
        self.restore_mod = backup_restore
        self.base = Path(os.path.realpath(self.base))
        self.repo = self.base / "proj"
        self.place = self.base / "disk"
        self.origin = self.base / "origin.git"
        self.wt1 = self.base / "proj.weave" / "auth-01"
        self.place.mkdir()
        agents = (*allowance.SESSION_ENV, "GROK_*", "WEAVE_*", "OPENCODE", "HERMES_AGENT")
        self.env = {k: v for k, v in self.env.items() if not any(fnmatch.fnmatch(k, g) for g in agents)}
        self.env["GIT_ALLOW_PROTOCOL"] = "file"
        self.enterContext(mock.patch.dict(os.environ, self.env, clear=True))

    def put(self, rel: str, text: str, top: Path | None = None) -> Path:
        p = (top or self.repo) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def commit(self, rel: str, text: str, top: Path | None = None) -> str:
        self.put(rel, text, top)
        sh(f"git add -f -- {system.quote(rel)} && git commit -qm {system.quote('add ' + rel)}", top or self.repo)
        return sh("git rev-parse HEAD", top or self.repo).strip()

    def pushed(self) -> None:
        sh("git add -A && git commit -qm weave", self.repo)
        sh(f"git init -q --bare -b main {system.quote(self.origin)} && git remote add origin {system.quote(self.origin)} && git push -q origin main", self.repo)

    def make_backup(self, **kw) -> backup.Backup:
        hidden.forget()
        return backup.make(L.Loom(root=self.repo), self.place, **kw)

    def test_new_folder_only(self):
        self.pushed()
        bk = self.make_backup()

        # A folder that exists and isn't empty is refused, and its files stay intact
        full = self.base / "existing"
        full.mkdir()
        keep = full / "keep.txt"
        keep.write_text("don't touch me\n", encoding="utf-8")
        before_siblings = set(os.listdir(self.base))

        with self.assertRaises(self.restore_mod.RestoreError):
            self.restore_mod.restore(bk, full)

        self.assertEqual(keep.read_text(encoding="utf-8"), "don't touch me\n")
        self.assertEqual(os.listdir(full), ["keep.txt"])
        self.assertEqual(set(os.listdir(self.base)), before_siblings)

        # A regular file at the destination is also refused
        a_file = self.base / "not-a-dir"
        a_file.write_text("file\n", encoding="utf-8")
        with self.assertRaises(self.restore_mod.RestoreError):
            self.restore_mod.restore(bk, a_file)
        self.assertEqual(a_file.read_text(encoding="utf-8"), "file\n")

        # A new folder works, and nothing outside it is written
        dest = self.base / "restored"
        before_siblings = set(os.listdir(self.base))
        res = self.restore_mod.restore(bk, dest)
        self.assertEqual(res.folder, dest)
        self.assertTrue((dest / ".git").is_dir())
        self.assertEqual(set(os.listdir(self.base)) - before_siblings, {"restored"})

    def test_everything_is_back(self):
        self.put("pushed.txt", "from-remote\n")
        self.put("old-name.txt", "renamed\n")
        self.put("gone.txt", "removed\n")
        self.put("untracked-again.txt", "kept\n")
        self.pushed()
        self.commit("committed.txt", "text-committed\n")
        sh("git checkout -qb idea-never-pushed", self.repo)
        self.commit("branch.txt", "text-on-a-branch\n")
        sh("git checkout -q main", self.repo)
        self.put("README.md", "text-stashed\n")
        sh("git stash push -qm 'saved-work'", self.repo)
        orig_stash = sh("git rev-parse stash@{0}", self.repo).strip()
        sh(f"git worktree add -q -b weave/auth-01 {system.quote(self.wt1)} main", self.repo)
        self.commit("ticket.txt", "text-of-a-ticket\n", self.wt1)
        self.put("README.md", "text-edited-in-the-worktree\n", self.wt1)
        self.put("notes.txt", "text-untracked-in-the-worktree\n", self.wt1)
        self.put("staged.txt", "text-staged\n")
        sh("git add staged.txt", self.repo)
        sh("git mv old-name.txt new-name.txt && git rm -q gone.txt && git rm -q --cached untracked-again.txt", self.repo)
        self.put("README.md", "text-edited\n")
        self.put("a folder/new één.txt", "text-untracked\n")
        self.put(".orchestrator/features/auth/spec.md", "text-of-a-spec\n")
        self.put(".orchestrator/todo/T1-renew.md", "text-of-a-task\n")

        orig_branches = dict(
            line.split() for line in sh("git for-each-ref --format='%(refname:short) %(objectname)' refs/heads/", self.repo).splitlines()
        )
        orig_head = sh("git rev-parse HEAD", self.repo).strip()
        orig_branch = sh("git symbolic-ref HEAD", self.repo).strip()
        orig_wt_head = sh("git rev-parse HEAD", self.wt1).strip()

        bk = self.make_backup()
        dest = self.base / "restored"
        before_siblings = set(os.listdir(self.base))
        res = self.restore_mod.restore(bk, dest)

        # Nothing outside dest was written (including worktrees!)
        self.assertEqual(set(os.listdir(self.base)) - before_siblings, {"restored"})

        # Branches, HEAD, and remote-cloned file are equal
        got_branches = dict(
            line.split() for line in sh("git for-each-ref --format='%(refname:short) %(objectname)' refs/heads/", dest).splitlines()
        )
        self.assertEqual(got_branches, orig_branches)
        self.assertEqual(sh("git rev-parse HEAD", dest).strip(), orig_head)
        self.assertEqual(sh("git symbolic-ref HEAD", dest).strip(), orig_branch)
        self.assertEqual((dest / "pushed.txt").read_text(encoding="utf-8"), "from-remote\n")
        self.assertEqual((dest / "committed.txt").read_text(encoding="utf-8"), "text-committed\n")

        # Stash is back
        self.assertEqual(sh("git rev-parse stash@{0}", dest).strip(), orig_stash)
        self.assertIn("saved-work", sh("git stash list", dest))

        # Removed and renamed files stay away, one kept with `git rm --cached` stays
        self.assertFalse((dest / "old-name.txt").exists())
        self.assertFalse((dest / "gone.txt").exists())
        self.assertEqual((dest / "new-name.txt").read_text(encoding="utf-8"), "renamed\n")
        self.assertEqual((dest / "untracked-again.txt").read_text(encoding="utf-8"), "kept\n")
        self.assertEqual(sh("git status --porcelain --no-renames -- old-name.txt gone.txt untracked-again.txt new-name.txt", dest),
                         sh("git status --porcelain --no-renames -- old-name.txt gone.txt untracked-again.txt new-name.txt", self.repo))

        # Staged, unstaged, untracked edits and weave records are equal
        self.assertEqual((dest / "staged.txt").read_text(encoding="utf-8"), "text-staged\n")
        self.assertIn("A  staged.txt", sh("git status --porcelain", dest))
        self.assertEqual((dest / "README.md").read_text(encoding="utf-8"), "text-edited\n")
        self.assertEqual((dest / "a folder/new één.txt").read_text(encoding="utf-8"), "text-untracked\n")
        self.assertEqual((dest / ".orchestrator/features/auth/spec.md").read_text(encoding="utf-8"), "text-of-a-spec\n")
        self.assertEqual((dest / ".orchestrator/todo/T1-renew.md").read_text(encoding="utf-8"), "text-of-a-task\n")

        # Worktree is back inside dest, with its branch, commits, edits and untracked files
        self.assertEqual(len(res.worktrees), 1)
        wt = res.worktrees[0]
        self.assertTrue(system.inside(wt, dest))
        self.assertEqual(sh("git rev-parse HEAD", wt).strip(), orig_wt_head)
        self.assertEqual(sh("git symbolic-ref HEAD", wt).strip(), "refs/heads/weave/auth-01")
        self.assertEqual((wt / "ticket.txt").read_text(encoding="utf-8"), "text-of-a-ticket\n")
        self.assertEqual((wt / "README.md").read_text(encoding="utf-8"), "text-edited-in-the-worktree\n")
        self.assertEqual((wt / "notes.txt").read_text(encoding="utf-8"), "text-untracked-in-the-worktree\n")

    def test_it_is_a_test_copy(self):
        self.pushed()
        bk = self.make_backup()
        dest = self.base / "restored"
        self.restore_mod.restore(bk, dest)

        restored_loom = L.Loom(root=dest)
        self.assertIsNotNone(copies.test_copy(restored_loom))
        self.assertIn("This is a Test copy", (dest / ".orchestrator" / "COPY.md").read_text(encoding="utf-8"))

        # git push is refused by weave's Test copy push block, while fetch still works
        push = subprocess.run(
            ["git", "push", "-q", "origin", "HEAD:refs/heads/tried"],
            cwd=dest,
            env=self.env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertNotEqual(push.returncode, 0)
        self.assertIn(F.NO_PUSH.partition(":")[0], push.stderr)
        sh("git fetch -q origin", dest)

        # loom bind (merge) is refused because this is a Test copy
        said = self.loom("bind", "auth/01", cwd=dest, ok=False)
        self.assertIn("Test copy", said)

        # copy.json and COPY.md do not pollute git status
        status = sh("git status --porcelain", dest)
        self.assertNotIn("copy.json", status)
        self.assertNotIn("COPY.md", status)

    def test_age_and_missing(self):
        self.put(".gitignore", ".env*\n")
        self.pushed()
        pushed_sha = sh("git rev-parse HEAD", self.repo).strip()
        self.commit("local.txt", "only-local\n")
        self.put(".env", "API_KEY=madeup-51c0ffee77\n")
        self.put("deploy.key", "-----BEGIN PRIVATE KEY-----\nmadeup-key\n-----END PRIVATE KEY-----\n")

        bk = self.make_backup()
        later = dt.datetime.fromisoformat(bk.at) + dt.timedelta(hours=3, minutes=5)

        dest = self.base / "restored"
        res = self.restore_mod.restore(bk, dest, now=later, fetch=False)
        text = self.restore_mod.report(res)

        # Age is reported
        self.assertIn("3 hours", res.age)
        self.assertIn("3 hours", text)

        # Each left-out secret is named
        self.assertIn(".env", res.secrets_left_out)
        self.assertIn("deploy.key", res.secrets_left_out)
        self.assertIn(".env", text)
        self.assertIn("deploy.key", text)

        # Missing commits are named (both the remote prerequisite and the local branch depending on it)
        missing_text = "\n".join(res.missing)
        self.assertIn(pushed_sha[:9], missing_text)
        self.assertIn("refs/heads/main", missing_text)
        self.assertIn("origin", text)
        self.assertIn(pushed_sha[:9], text)

    def test_one_command_to_go_live(self):
        self.pushed()
        bk = self.make_backup()
        dest = self.base / "restored"
        res = self.restore_mod.restore(bk, dest)
        text = self.restore_mod.report(res)

        # The one command to go live is shown
        self.assertEqual(res.live_command, "weave copies live --lost")
        self.assertIn(res.live_command, text)
        self.assertIn("only you", text.lower())

        # An agent running the live command is refused, and the copy stays a Test copy
        agent_env = {**self.env, "CLAUDECODE": "1"}
        r = subprocess.run(
            [sys.executable, str(Path(L.__file__).resolve()), "spool", "--live", "--lost"],
            cwd=dest,
            env=agent_env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Only the user", r.stdout + r.stderr)
        self.assertIsNotNone(copies.test_copy(L.Loom(root=dest)))

        # The user can actually make the restored copy live through live.py
        self.make_live(dest)

    def make_live(self, dest: Path) -> None:
        import argparse
        import contextlib
        import io
        import live as live_mod
        import mark
        import spool as S
        restored_loom = L.Loom(root=dest)
        args = argparse.Namespace(live="", lost=True, to="")
        with (
            mock.patch.object(S, "person", return_value=True),
            mock.patch.object(live_mod, "ask", return_value=True),
            mock.patch.object(mark, "ask", return_value=False),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            live_mod.act(restored_loom, args, L.spool_api())
        self.assertIsNone(copies.test_copy(L.Loom(root=dest)))
        self.assertEqual(copies.state(L.Loom(root=dest)).get("kind"), copies.LIVE)

    @staticmethod
    def _resign(folder: Path, m: dict) -> None:
        text = json.dumps(m, indent=1).encode("utf-8")
        (folder / backup.LIST).write_bytes(text)
        sums = {backup.LIST: hashlib.sha256(text).hexdigest(), **{rel: x["sha256"] for rel, x in m["files"].items()}}
        (folder / backup.SUMS).write_text("".join(f"{sha}  {rel}\n" for rel, sha in sums.items()), encoding="utf-8")

    def test_a_bad_backup(self):
        self.pushed()
        self.put("edit.txt", "hello world\n")
        bk = self.make_backup()

        # 1. A changed byte in a stored file
        bad_byte = self.base / "bad-byte"
        shutil.copytree(bk.folder, bad_byte)
        m = json.loads((bad_byte / backup.LIST).read_text(encoding="utf-8"))
        some_rel = next(iter(m["files"]))
        p = bad_byte / some_rel
        raw = bytearray(p.read_bytes())
        raw[0] ^= 0xFF
        p.write_bytes(bytes(raw))

        dest1 = self.base / "dest1"
        with self.assertRaises(self.restore_mod.RestoreError):
            self.restore_mod.restore(bad_byte, dest1)
        self.assertFalse(dest1.exists())

        # 2. A path that leads outside (../) with valid fingerprints
        bad_path = self.base / "bad-path"
        shutil.copytree(bk.folder, bad_path)
        m2 = json.loads((bad_path / backup.LIST).read_text(encoding="utf-8"))
        file_entry = next(f for f in m2["checkouts"][0]["files"] if "sha256" in f)
        file_entry["path"] = "../escape.txt"
        self._resign(bad_path, m2)

        dest2 = self.base / "dest2"
        with self.assertRaises(self.restore_mod.RestoreError):
            self.restore_mod.restore(bad_path, dest2)
        self.assertFalse(dest2.exists())
        self.assertFalse((self.base / "escape.txt").exists())

        # 3. A relative symlink pointing outside with valid fingerprints
        bad_link = self.base / "bad-link"
        shutil.copytree(bk.folder, bad_link)
        m3 = json.loads((bad_link / backup.LIST).read_text(encoding="utf-8"))
        m3["checkouts"][0]["files"].append({"path": "sub/escape", "link": "../../outside.txt"})
        self._resign(bad_link, m3)

        dest3 = self.base / "dest3"
        with self.assertRaises(self.restore_mod.RestoreError):
            self.restore_mod.restore(bad_link, dest3)
        self.assertFalse(dest3.exists())

        # 4. An absolute symlink pointing outside with valid fingerprints
        bad_abs = self.base / "bad-abs"
        shutil.copytree(bk.folder, bad_abs)
        m4 = json.loads((bad_abs / backup.LIST).read_text(encoding="utf-8"))
        m4["checkouts"][0]["files"].append({"path": "abs-link", "link": "/etc/passwd"})
        self._resign(bad_abs, m4)

        dest4 = self.base / "dest4"
        with self.assertRaises(self.restore_mod.RestoreError):
            self.restore_mod.restore(bad_abs, dest4)
        self.assertFalse(dest4.exists())

        # 5. Tampered remote name with git option injection executes nothing and is refused before writing
        marker = self.base / "pwn-marker"
        bad_remote = self.base / "bad-remote"
        shutil.copytree(bk.folder, bad_remote)
        m5 = json.loads((bad_remote / backup.LIST).read_text(encoding="utf-8"))
        m5["repos"][0]["remotes"][f"--upload-pack=touch {marker}; git-upload-pack"] = str(self.origin)
        self._resign(bad_remote, m5)

        dest5 = self.base / "dest5"
        with self.assertRaises(self.restore_mod.RestoreError):
            self.restore_mod.restore(bad_remote, dest5)
        self.assertFalse(dest5.exists())
        self.assertFalse(marker.exists())

        # 6. Tampered remote URL using <helper>:: or leading '-' is refused before writing
        for label, bad_url in (("helper", f"ext::sh -c 'touch {marker}'"), ("dash", "-u/tmp/evil")):
            bad_url_bk = self.base / f"bad-url-{label}"
            shutil.copytree(bk.folder, bad_url_bk)
            m6 = json.loads((bad_url_bk / backup.LIST).read_text(encoding="utf-8"))
            m6["repos"][0]["remotes"]["evil"] = bad_url
            self._resign(bad_url_bk, m6)

            dest6 = self.base / f"dest-url-{label}"
            with self.assertRaises(self.restore_mod.RestoreError):
                self.restore_mod.restore(bad_url_bk, dest6)
            self.assertFalse(dest6.exists())
            self.assertFalse(marker.exists())

        # 7. Missing required fields in backup.json (e.g. id, project, checkout path) are refused before writing
        for field in ("id", "project"):
            bad_schema = self.base / f"bad-schema-{field}"
            shutil.copytree(bk.folder, bad_schema)
            m7 = json.loads((bad_schema / backup.LIST).read_text(encoding="utf-8"))
            del m7[field]
            self._resign(bad_schema, m7)

            dest7 = self.base / f"dest-schema-{field}"
            with self.assertRaises(self.restore_mod.RestoreError):
                self.restore_mod.restore(bad_schema, dest7)
            self.assertFalse(dest7.exists())

        bad_co = self.base / "bad-schema-co"
        shutil.copytree(bk.folder, bad_co)
        m8 = json.loads((bad_co / backup.LIST).read_text(encoding="utf-8"))
        del m8["checkouts"][0]["path"]
        self._resign(bad_co, m8)
        dest8 = self.base / "dest-schema-co"
        with self.assertRaises(self.restore_mod.RestoreError):
            self.restore_mod.restore(bad_co, dest8)
        self.assertFalse(dest8.exists())

        # 9. Links whose names differ only in case can't hide that `.orchestrator` leads into the project beside the new folder
        settings = '[git]\nworktree_dir = "/elsewhere"\n'
        self.put(".orchestrator/config.toml", settings, self.base / "victim")
        out = {"path": ".orchestrator", "link": "d/../victim/.orchestrator"}
        for i, other in enumerate(({"path": "D", "link": "s/s"}, {"path": "D", "deleted": True}, {"path": "d", "link": "s/s"})):
            def hide(m, other=other):
                m["checkouts"][0]["files"] = [{"path": "d", "link": "."}, other, out]
            self.refused(self.tampered(bk, f"bad-case-{i}", hide), f"dest-case-{i}")
            self.assertEqual(os.listdir(self.base / "victim" / ".orchestrator"), ["config.toml"])
            self.assertEqual((self.base / "victim" / ".orchestrator" / "config.toml").read_text(encoding="utf-8"), settings)

        # 10. A folder listed twice can't take away a link that another link was checked with
        def twice(m):
            one = m["checkouts"][0]
            sha = next(f["sha256"] for f in one["files"] if "sha256" in f)
            one["files"] = [{"path": "d", "link": "s/s"}, {"path": "x", "link": "d/../.."}]
            m["checkouts"].append({**one, "files": [{"path": "d", "deleted": True}, {"path": "d/keep", "sha256": sha}]})

        self.refused(self.tampered(bk, "bad-twice", twice), "dest-twice")

    def tampered(self, bk, name: str, change) -> Path:
        out = self.base / name
        shutil.copytree(bk.folder, out)
        m = json.loads((out / backup.LIST).read_text(encoding="utf-8"))
        change(m)
        self._resign(out, m)
        return out

    def refused(self, bad: Path, name: str) -> None:
        dest = self.base / name
        with self.assertRaises(self.restore_mod.RestoreError):
            self.restore_mod.restore(bad, dest)
        self.assertFalse(dest.exists())

    def links_on(self):
        """Git for Windows commits a link as a plain file, unless it is told that there are links."""
        sh("git config core.symlinks true", self.repo)

    def test_nothing_through_a_link_of_a_commit(self):
        self.links_on()
        victim = self.base / "victim"
        self.put("keep.txt", "keep\n", victim)
        self.put("inner/file.txt", "x\n")
        os.symlink("inner", self.repo / "out")
        self.pushed()
        self.put("edit.txt", "hello\n")
        bk = self.make_backup()

        def write_through(m):
            next(f for f in m["checkouts"][0]["files"] if f["path"] == "edit.txt")["path"] = "out/pwn.txt"

        def delete_through(m):
            m["checkouts"][0]["files"].append({"path": "out/file.txt", "deleted": True})

        self.restore_mod.restore(bk, self.base / "good")
        self.assertEqual(F.link_target(str(self.base / "good" / "out")), "inner")        # on Windows a file that holds it, as git makes

        self.refused(self.tampered(bk, "bad-write", write_through), "dest-write")
        self.refused(self.tampered(bk, "bad-delete", delete_through), "dest-delete")
        self.assertEqual(os.listdir(victim), ["keep.txt"])

    def test_links_that_lead_outside_together(self):
        self.links_on()
        os.symlink(".", self.repo / "committed")
        self.pushed()
        bk = self.make_backup()

        def two(m):
            m["checkouts"][0]["files"] += [{"path": "a", "link": "."}, {"path": "b", "link": "a/.."}]

        def with_a_commit(m):
            m["checkouts"][0]["files"].append({"path": "b", "link": "Committed/.."})

        def backslash(m):
            m["checkouts"][0]["files"].append({"path": "b", "link": "x\\y/../.."})

        for i, change in enumerate((two, with_a_commit) if system.WINDOWS else (two, with_a_commit, backslash)):      # there `\\` parts folders, so the last stays inside
            self.refused(self.tampered(bk, f"bad-{i}", change), f"dest-{i}")

    def test_one_name_or_folder_listed_twice_is_refused(self):
        self.pushed()
        self.put("edit.txt", "hello\n")
        sh("git add edit.txt", self.repo)
        sh(f"git worktree add -q -b weave/auth-01 {system.quote(self.wt1)} main", self.repo)
        bk = self.make_backup()

        def again(key, **new):
            def change(m):
                rows = next(c for c in m["checkouts"] if c["path"] == ".")[key]
                rows.append({**next(e for e in rows if e["path"] == "edit.txt"), **new})
            return change

        def checkout(m):
            m["checkouts"].append(dict(next(c for c in m["checkouts"] if c["path"] != ".")))

        def repo(name):
            def change(m):
                m["repos"] += [{**m["repos"][0], "name": n, "refs": [], "heads": [], "stashes": []} for n in name]
            return change

        changes = (
            again("files"), again("files", path="Edit.TXT"), again("files", deleted=True),
            again("staged"), again("staged", path="Edit.TXT"), again("staged", stage=2),
            checkout, repo(["."]), repo(["lib", "Lib"]),
        )
        for i, change in enumerate(changes):
            with self.subTest(i):
                self.refused(self.tampered(bk, f"bad-{i}", change), f"dest-{i}")

    @unittest.skipIf(system.WINDOWS, "Windows has no such links")
    def test_two_links_of_a_like_name_in_a_commit_and_the_list(self):
        os.symlink("s/s", self.repo / "D")
        self.pushed()
        bk = self.make_backup()
        self.refused(self.tampered(bk, "bad", lambda m: m["checkouts"][0]["files"].append({"path": "d", "link": "."})), "dest")

    def test_a_name_that_changed_only_its_case(self):
        self.put(".orchestrator/config.toml", "")
        self.put("Notes.txt", "notes\n")
        self.pushed()
        sh("git mv Notes.txt notes.txt", self.repo)
        res = self.restore_mod.restore(self.make_backup(), self.base / "restored")
        self.assertIn("notes.txt", os.listdir(res.folder))
        self.assertNotIn("Notes.txt", os.listdir(res.folder))
        self.assertEqual(sh("git status --porcelain", res.folder), sh("git status --porcelain", self.repo))

    @unittest.skipIf(system.WINDOWS, "Windows has no such links")
    def test_links_are_checked_on_the_disk_too(self):
        os.symlink("README.md", self.repo / "fine")
        self.pushed()
        bk = self.make_backup()
        settings = '[git]\nworktree_dir = "/elsewhere"\n'
        self.put(".orchestrator/config.toml", settings, self.base / "victim")
        with mock.patch.object(self.restore_mod, "_leads_outside", return_value=False):     # whatever the names seemed to say
            self.assertEqual(os.readlink(self.restore_mod.restore(bk, self.base / "good").folder / "fine"), "README.md")
            for i, (path, target) in enumerate((("l", ".."), ("l", "/etc/passwd"), ("l", "none/../../victim"), ("l", ".git/config"), (".orchestrator", "../victim/.orchestrator"))):
                def change(m, path=path, target=target):
                    m["checkouts"][0]["files"] = [{"path": path, "link": target}]
                self.refused(self.tampered(bk, f"bad-{i}", change), f"dest-{i}")
            (self.base / "empty").mkdir()
            with self.assertRaises(self.restore_mod.RestoreError):
                self.restore_mod.restore(self.base / "bad-0", self.base / "empty")
        self.assertEqual(os.listdir(self.base / "empty"), [])
        self.assertEqual(os.listdir(self.base / "victim" / ".orchestrator"), ["config.toml"])
        self.assertEqual((self.base / "victim" / ".orchestrator" / "config.toml").read_text(encoding="utf-8"), settings)

    @unittest.skipIf(system.WINDOWS, "Windows has no such links")
    def test_the_records_are_never_behind_a_link(self):
        self.pushed()
        bk = self.make_backup()

        def folder(m):
            m["checkouts"][0]["files"] = [{"path": ".orchestrator", "link": "records"}]

        self.refused(self.tampered(bk, "bad", folder), "dest")

        def marks(m):
            m["checkouts"][0]["files"] += [{"path": f".orchestrator/{n}", "link": "../README.md"} for n in ("copy.json", "COPY.md", "COPY.md.tmp")]

        res = self.restore_mod.restore(self.tampered(bk, "marks", marks), self.base / "restored")
        self.assertEqual((res.folder / "README.md").read_text(encoding="utf-8"), (self.repo / "README.md").read_text(encoding="utf-8"))
        self.assertFalse((res.folder / ".orchestrator" / "copy.json").is_symlink())
        self.assertIsNotNone(copies.test_copy(L.Loom(root=res.folder)))

    @unittest.skipIf(system.WINDOWS, "Windows has no such links")
    def test_links_of_a_commit_come_back_as_they_were(self):
        self.put(".orchestrator/config.toml", "")
        self.put("docs/a.md", "a\n")
        for name, target in (("same", "docs"), ("docs/up", "../README.md"), ("gone", "docs"), ("now-a-file", "docs"), ("now-a-folder", "docs"), ("moved", "docs"), ("dangling", "nowhere")):
            os.symlink(target, self.repo / name)
        self.pushed()
        sh("rm gone now-a-file now-a-folder moved && mkdir now-a-folder && ln -s README.md moved", self.repo)
        self.put("now-a-file", "text\n")
        self.put("now-a-folder/x.txt", "x\n")
        res = self.restore_mod.restore(self.make_backup(), self.base / "restored")
        self.assertEqual(sh("git status --porcelain", res.folder), sh("git status --porcelain", self.repo))
        for name in ("same", "docs/up", "moved", "dangling"):
            self.assertEqual(os.readlink(res.folder / name), os.readlink(self.repo / name))
        self.assertEqual((res.folder / "now-a-folder" / "x.txt").read_text(encoding="utf-8"), "x\n")
        self.assertEqual(res.missing, ())

    def test_a_conflict_under_way_can_be_resolved(self):
        self.put(".orchestrator/config.toml", "")
        for name in ("both.txt", "theirs-gone.txt"):
            self.put(name, "first\n")
        self.pushed()
        sh("git checkout -qb side", self.repo)
        self.commit("both.txt", "side\n")
        sh("git rm -q theirs-gone.txt && git commit -qm gone", self.repo)
        sh("git checkout -q main", self.repo)
        self.commit("both.txt", "main\n")
        self.commit("theirs-gone.txt", "main\n")
        self.assertNotEqual(subprocess.run(["git", "merge", "-q", "side"], cwd=self.repo, env=self.env, capture_output=True).returncode, 0)
        res = self.restore_mod.restore(self.make_backup(), self.base / "restored")

        for command in ("git ls-files -s", "git status --porcelain"):
            self.assertEqual(sh(command, res.folder), sh(command, self.repo))
        self.assertIn("UU both.txt", sh("git status --porcelain", res.folder))
        self.assertIn("<<<<<<<", (res.folder / "both.txt").read_text(encoding="utf-8"))
        sh("git fsck", res.folder)
        self.put("both.txt", "resolved\n", res.folder)
        sh("git add both.txt theirs-gone.txt && git -c user.name=Tester -c user.email=tester@example.com commit -qm resolved", res.folder)
        self.assertEqual(sh("git show HEAD:both.txt", res.folder), "resolved\n")
        self.assertEqual(sh("git ls-files -u", res.folder), "")

    def test_a_shallow_project(self):
        self.pushed()
        self.commit("second.txt", "second\n")
        sh("git push -q origin main", self.repo)
        full = sh("git rev-list main", self.repo)
        sh(f"git clone -q --depth 1 {system.quote(self.origin.as_uri())} shallow", self.base)
        self.repo = self.base / "shallow"
        sh("git config user.name Tester && git config user.email tester@example.com", self.repo)
        self.commit("local.txt", "local\n")
        mine = sh("git rev-list main", self.repo)

        res = self.restore_mod.restore(self.make_backup(), self.base / "with-its-remote")
        self.assertEqual(sh("git rev-list main", res.folder).split()[1:], full.split())       # the remote has all of it

        sh("git remote remove origin", self.repo)
        res = self.restore_mod.restore(self.make_backup(), self.base / "without")
        self.assertEqual(sh("git rev-list main", res.folder), mine)
        self.assertEqual(sh("git rev-parse --is-shallow-repository", res.folder).strip(), "true")
        sh("git fsck", res.folder)

    def test_git_folder_by_any_name(self):
        self.pushed()
        self.put("edit.txt", "hello\n")
        bk = self.make_backup()
        for i, path in enumerate((".GIT/config2", "git~1/config2", ".git./config2", ".git /config2", ".g\u200cit/config2")):
            def change(m, path=path):
                next(f for f in m["checkouts"][0]["files"] if f["path"] == "edit.txt")["path"] = path
            self.refused(self.tampered(bk, f"bad-{i}", change), f"dest-{i}")

    def test_bad_git_names_and_numbers(self):
        self.pushed()
        self.put("staged.txt", "s\n")
        sh("git add staged.txt", self.repo)
        bk = self.make_backup()
        changes = (
            lambda m: m["repos"][0]["refs"].append(["-d", "0" * 40, ""]),
            lambda m: m["checkouts"][0].update(branch="--delete"),
            lambda m: m["checkouts"][0].update(head="HEAD"),
            lambda m: m["checkouts"][0]["staged"][0].update(mode="100644 x"),
            lambda m: m["checkouts"][0]["staged"][0].update(stage="one"),
            lambda m: m["checkouts"][0]["files"][0].update(mtime="now"),
            lambda m: m["checkouts"][0]["staged"].append("x"),
            lambda m: m["checkouts"][0]["staged"].append({"path": "l", "mode": "120000", "sha256": 7}),
        )
        for i, change in enumerate(changes):
            self.refused(self.tampered(bk, f"bad-{i}", change), f"dest-{i}")

    @unittest.skipIf(system.WINDOWS, "Windows has no such file names")
    def test_a_staged_name_with_a_newline(self):
        self.pushed()
        self.put("two\nlines.txt", "s\n")
        sh("git add -A", self.repo)
        bk = self.make_backup()
        dest = self.base / "restored"
        self.restore_mod.restore(bk, dest)
        self.assertEqual(sh("git diff --cached --name-only -z", dest), "two\nlines.txt\0")

    def test_a_restore_that_breaks_off_leaves_nothing(self):
        self.pushed()
        self.put("edit.txt", "hello\n")
        bk = self.make_backup()
        dest = self.base / "restored"
        seen = []

        def broken(*a, **kw):
            seen.append(sh("git config --get-all remote.origin.pushurl", dest).strip())
            raise OSError("disk full")

        with mock.patch.object(self.restore_mod, "_apply_files", broken):
            with self.assertRaises(self.restore_mod.RestoreError):
                self.restore_mod.restore(bk, dest)
        self.assertEqual(seen, [F.NO_PUSH])         # already blocked while it was being restored
        self.assertFalse(dest.exists())

        dest.mkdir()
        with mock.patch.object(self.restore_mod, "_apply_files", broken):
            with self.assertRaises(self.restore_mod.RestoreError):
                self.restore_mod.restore(bk, dest)
        self.assertEqual(os.listdir(dest), [])

    def test_loom_finds_the_restored_worktrees(self):
        self.pushed()
        sh(f"git worktree add -q -b weave/auth-01 {system.quote(self.wt1)} main", self.repo)
        bk = self.make_backup()
        dest = self.base / "elsewhere" / "restored"
        res = self.restore_mod.restore(bk, dest)

        loom = L.Loom(root=dest)
        self.assertEqual(loom.worktree_root / "auth-01", res.worktrees[0])
        self.assertTrue(system.inside(loom.worktree_root, dest))
        loom.ensure_worktree(loom.worktree_root / "auth-01", "weave/auth-01")
        self.assertNotIn(".weave-worktrees", sh("git status --porcelain", dest))
        self.make_live(dest)

    def test_what_is_not_there_is_named(self):
        self.put(".gitignore", "data/\n")
        self.pushed()
        self.commit("local.txt", "only-local\n")
        sh(f"git worktree add -q -b weave/auth-01 {system.quote(self.wt1)} main", self.repo)
        self.put("data/local.db", "rows\n")
        self.put("staged.txt", "s\n")
        sh("git add staged.txt", self.repo)
        bk = self.make_backup()
        res = self.restore_mod.restore(bk, self.base / "restored", fetch=False)
        text = self.restore_mod.report(res)

        missing = "\n".join(res.missing)
        self.assertIn("data/", missing)
        self.assertIn("staged.txt", missing)
        self.assertIn("worktree", missing)
        self.assertIn("weave/auth-01", missing)
        self.assertIn("restore this backup again into a new folder", text)
        self.assertNotIn("fetch from it", text)

    def test_secrets_in_commits_and_a_merge_under_way_are_named(self):
        self.pushed()
        self.commit("deploy.key", "-----BEGIN PRIVATE KEY-----\nmadeup-key\n-----END PRIVATE KEY-----\n")
        sh("git checkout -qb side", self.repo)
        self.commit("side.txt", "side\n")
        sh("git checkout -q main", self.repo)
        self.commit("main.txt", "main\n")
        sh("git merge -q --no-commit --no-ff side", self.repo)
        bk = self.make_backup()
        res = self.restore_mod.restore(bk, self.base / "restored")
        text = self.restore_mod.report(res)
        self.assertIn("deploy.key", text)
        self.assertIn("merge", "\n".join(res.missing))

    def test_a_ref_that_git_refuses_is_named(self):
        self.pushed()
        bk = self.make_backup()

        def change(m):
            oid = m["checkouts"][0]["head"]
            m["repos"][0]["refs"].append(["refs/heads/main/below", oid, ""])

        res = self.restore_mod.restore(self.tampered(bk, "bad", change), self.base / "restored")
        self.assertIn("refs/heads/main/below", "\n".join(res.missing))

    @unittest.skipIf(system.WINDOWS, "Windows has no such links")
    def test_a_link_cannot_move_a_worktree(self):
        self.put("inner/keep.txt", "keep\n")
        self.pushed()
        sh(f"git worktree add -q -b weave/auth-01 {system.quote(self.wt1)} main", self.repo)
        bk = self.make_backup()
        marker = self.base / "marker"

        def through(target):
            def change(m):
                script = f"#!/bin/sh\ntouch {system.quote(marker)}\n".encode()
                sha = hashlib.sha256(script).hexdigest()
                rel = backup._at(sha)
                m["files"][rel] = {"sha256": sha, "size": len(script)}
                m["checkouts"][0]["files"].append({"path": "lnk", "link": target})
                wt = next(c for c in m["checkouts"] if c["path"] != ".")
                wt["path"], wt["head"] = "lnk/hooks", "1" * 40
                wt["files"] = [{"path": n, "sha256": sha, "run": True} for n in ("post-index-change", "reference-transaction")]
            return change

        script = f"#!/bin/sh\ntouch {system.quote(marker)}\n".encode()
        rel = backup._at(hashlib.sha256(script).hexdigest())
        for i, target in enumerate((".git", "inner", ".GIT/hooks")):
            bad = self.tampered(bk, f"bad-{i}", through(target))
            (bad / rel).parent.mkdir(parents=True, exist_ok=True)
            (bad / rel).write_bytes(script)
            self.refused(bad, f"dest-{i}")
        self.assertFalse(marker.exists())

    def test_a_link_into_git_is_refused(self):
        self.pushed()
        bk = self.make_backup()
        for i, links in enumerate(([("l", ".git")], [("l", "a/.git/config")], [("a", "."), ("l", "a/.git")])):
            def change(m, links=links):
                m["checkouts"][0]["files"] += [{"path": p, "link": t} for p, t in links]
            self.refused(self.tampered(bk, f"bad-{i}", change), f"dest-{i}")

    @unittest.skipIf(system.WINDOWS, "Windows has no such links")
    def test_links_of_two_checkouts_cannot_lead_outside_together(self):
        self.pushed()
        sh(f"git worktree add -q -b weave/auth-01 {system.quote(self.wt1)} main", self.repo)
        bk = self.make_backup()

        def change(m):
            for c in m["checkouts"]:
                if c["path"] == ".":
                    c["files"].append({"path": "l", "link": ".weave-worktrees/auth-01/k/../../.."})
                else:
                    c["files"].append({"path": "k", "link": "."})

        self.refused(self.tampered(bk, "bad", change), "dest")

    @unittest.skipIf(system.WINDOWS, "a shell script as a hook")
    def test_no_hook_runs(self):
        self.pushed()
        self.put("edit.txt", "hello\n")
        sh("git add edit.txt", self.repo)
        bk = self.make_backup()
        marker, hooks = self.base / "marker", self.base / "hooks"
        for name in ("post-checkout", "post-index-change", "reference-transaction"):
            self.put(name, f"#!/bin/sh\ntouch {system.quote(marker)}\n", hooks).chmod(0o755)
        sh(f"git config --global core.hooksPath {system.quote(hooks)}", self.repo)
        self.restore_mod.restore(bk, self.base / "restored")
        self.assertFalse(marker.exists())

    def test_repos_in_an_outside_worktree(self):
        lib = self.base / "lib"
        sh(f"git init -q -b main {system.quote(lib)}", self.base)
        sh("git config user.name Tester && git config user.email tester@example.com", lib)
        self.commit("lib.txt", "from-the-submodule\n", lib)
        sh(f"git -c protocol.file.allow=always submodule add -q {system.quote(lib)} sub", self.repo)
        self.pushed()
        sh(f"git worktree add -q -b weave/auth-01 {system.quote(self.wt1)} main", self.repo)
        sh("git -c protocol.file.allow=always submodule update -q --init", self.wt1)
        self.put("lib.txt", "edited-in-the-submodule\n", self.wt1 / "sub")
        sh("git init -q -b main scratch && git -C scratch config user.name Tester && git -C scratch config user.email tester@example.com", self.wt1)
        self.commit("own.txt", "a-repo-of-its-own\n", self.wt1 / "scratch")
        bk = self.make_backup()
        res = self.restore_mod.restore(bk, self.base / "restored")
        wt = res.worktrees[0]
        self.assertEqual((wt / "sub" / "lib.txt").read_text(encoding="utf-8"), "edited-in-the-submodule\n")
        self.assertEqual((wt / "scratch" / "own.txt").read_text(encoding="utf-8"), "a-repo-of-its-own\n")
        self.assertEqual(sh("git rev-parse HEAD", wt / "scratch"), sh("git rev-parse HEAD", self.wt1 / "scratch"))
        self.assertEqual(sh("git symbolic-ref HEAD", wt).strip(), "refs/heads/weave/auth-01")

    @unittest.skipIf(system.WINDOWS, "Windows has no such permissions")
    def test_a_chosen_secret_stays_private(self):
        self.put(".gitignore", ".env\n")
        self.pushed()
        sh(f"git worktree add -q -b weave/auth-01 {system.quote(self.wt1)} main", self.repo)
        for top in (self.repo, self.wt1):
            self.put(".env", "API_KEY=madeup-51c0ffee77\n", top).chmod(0o600)
        with mock.patch.object(backup, "_is_user", return_value=True):
            bk = self.make_backup(add=[self.repo / ".env", self.wt1 / ".env"])
        was = os.umask(0o022)
        self.addCleanup(os.umask, was)
        made = []
        real = os.chmod

        def seen(path, mode, *a, **kw):
            if Path(path).name == ".env":
                made.append(os.stat(path).st_mode & 0o777)
            real(path, mode, *a, **kw)

        with mock.patch.object(os, "chmod", seen):
            res = self.restore_mod.restore(bk, self.base / "restored")
        for top in (res.folder, res.worktrees[0]):
            self.assertEqual((top / ".env").stat().st_mode & 0o777, 0o600)
        self.assertEqual([m & 0o077 for m in made], [0] * len(made))      # never open to others, also not for a moment

    def test_a_copy_with_a_secret_says_so(self):
        self.put("server.key", "made-up, pushed\n")
        self.pushed()
        bk = self.make_backup()
        dest = self.base / "pushed-secret"
        self.restore_mod.restore(bk, dest)
        self.assertTrue(copies.state(L.Loom(root=dest))["secrets"])

        sh("git rm -q server.key && git commit -qm gone && git push -q origin main", self.repo)
        self.commit("deploy.key", "-----BEGIN PRIVATE KEY-----\nmadeup-key\n-----END PRIVATE KEY-----\n")
        sh("git rm -q deploy.key && git commit -qm gone-too", self.repo)        # only in a commit
        bk = self.make_backup()
        dest = self.base / "in-commits"
        self.restore_mod.restore(bk, dest)
        self.assertTrue(copies.state(L.Loom(root=dest))["secrets"])

    @unittest.skipIf(system.WINDOWS, "Windows has no such file names")
    def test_odd_files(self):
        self.pushed()
        self.put("c:x", "colon\n")
        os.symlink("c:x", self.repo / "to-colon")
        os.utime(self.put("old.txt", "old\n"), (-86400, -86400))
        self.put("a\\b.txt", "backslash\n")
        bk = self.make_backup()
        res = self.restore_mod.restore(bk, self.base / "restored")
        self.assertEqual((res.folder / "c:x").read_text(encoding="utf-8"), "colon\n")
        self.assertEqual((res.folder / "old.txt").read_text(encoding="utf-8"), "old\n")
        self.assertEqual(os.readlink(res.folder / "to-colon"), "c:x")
        self.assertIn("a\\b.txt", "\n".join(res.missing))
        self.assertIn("a/b.txt", self.restore_mod.report(res))

    def test_no_branch_that_was_not_there(self):
        self.pushed()
        sh("git checkout -qb feat && git branch -qD main", self.repo)
        bk = self.make_backup()
        dest = self.base / "restored"
        self.restore_mod.restore(bk, dest)
        self.assertEqual(sh("git for-each-ref --format='%(refname)' refs/heads/", dest).split(), ["refs/heads/feat"])

    @unittest.skipIf(system.WINDOWS, "Windows has no such links")
    def test_a_folder_replaced_by_a_link(self):
        for how in ("unstaged", "staged"):
            with self.subTest(how):
                self.repo = self.base / how
                self.origin = self.base / f"{how}.git"
                sh(f"git init -q -b main {system.quote(self.repo)}", self.base)
                sh("git config user.name Tester && git config user.email tester@example.com", self.repo)
                self.put("docs/a.md", "a\n")
                self.put("docs/deep/b.md", "b\n")
                self.put("documents/keep.md", "keep\n")
                self.put(".orchestrator/config.toml", "")
                self.pushed()
                sh("mv docs documentation && ln -s documentation docs", self.repo)
                if how == "staged":
                    sh("git add -A", self.repo)
                self.put("documentation/a.md", "edited\n")
                res = self.restore_mod.restore(self.make_backup(), self.base / f"restored-{how}")
                self.assertEqual(os.readlink(res.folder / "docs"), "documentation")
                self.assertEqual((res.folder / "documentation" / "a.md").read_text(encoding="utf-8"), "edited\n")
                self.assertEqual((res.folder / "documentation" / "deep" / "b.md").read_text(encoding="utf-8"), "b\n")
                self.assertEqual(sh("git status --porcelain", res.folder), sh("git status --porcelain", self.repo))
                self.assertEqual(res.missing, ())

    @unittest.skipIf(system.WINDOWS, "Windows has no such links")
    def test_a_chosen_secret_behind_a_new_link_is_named(self):
        self.put(".gitignore", ".env\n")
        self.pushed()
        secret = self.put("conf/.env", "API_KEY=madeup-51c0ffee77\n")
        with mock.patch.object(backup, "_is_user", return_value=True):
            self.make_backup(add=[secret])
        sh("mv conf settings && ln -s settings conf", self.repo)
        res = self.restore_mod.restore(self.make_backup(), self.base / "restored")
        self.assertFalse((res.folder / "settings" / ".env").exists())
        self.assertIn("conf/.env", "\n".join(res.missing))

    @unittest.skipIf(system.WINDOWS, "Windows has no such links")
    def test_a_file_is_never_dropped_for_a_link_of_a_like_name(self):
        self.pushed()
        self.put("other/x.txt", "x\n")
        os.symlink("other", self.repo / "linked")
        self.put("linked\\a.md", "a file of its own\n")
        self.refused(self.make_backup().folder, "dest")

    def filters(self, smudge: str) -> None:
        """A filter of a made-up name: a computer with Git LFS may have `filter.lfs.process` for all its users, which git prefers."""
        sh(f"git config --global filter.large.clean cat && git config --global filter.large.smudge {system.quote(smudge)}"
           " && git config --global filter.large.required true", self.repo)

    @unittest.skipIf(system.WINDOWS, "a shell script as a filter")
    def test_a_file_that_its_filter_cannot_get(self):
        pointer = "version https://git-lfs.github.com/spec/v1\noid sha256:{}\nsize 3\n"
        self.put(".gitattributes", "*.bin filter=large -text\n")
        self.pushed()
        self.filters("cat")
        for name, oid in (("lost é.bin", "a"), ("there.bin", "b"), ("edited.bin", "a")):
            self.commit(name, pointer.format(oid * 64))
        sh(f"git worktree add -q -b weave/auth-01 {system.quote(self.wt1)} main", self.repo)
        self.put("edited.bin", "the real content\n")
        self.put("work.txt", "work\n")
        bk = self.make_backup()
        script = self.put("smudge.sh", 'text=$(cat)\ncase "$text" in *aaaa*) exit 1;; *) echo real;; esac\n', self.base)
        self.filters(f"sh {system.quote(script)}")

        for how in ("on a branch", "detached"):
            if how == "detached":
                sh("git -c filter.large.smudge=cat checkout -q --detach", self.repo)
                bk = self.make_backup()
            res = self.restore_mod.restore(bk, self.base / how)
            for top in (res.folder, *res.worktrees):
                self.assertEqual((top / "lost é.bin").read_text(encoding="utf-8"), pointer.format("a" * 64))
                self.assertEqual((top / "there.bin").read_text(encoding="utf-8"), "real\n")
            self.assertEqual((res.folder / "edited.bin").read_text(encoding="utf-8"), "the real content\n")
            self.assertEqual((res.folder / "work.txt").read_text(encoding="utf-8"), "work\n")
            self.assertEqual(sh("git rev-parse HEAD", res.folder), sh("git rev-parse HEAD", self.repo))
            named = [x for x in res.missing if "filter" in x]
            self.assertEqual(len(named), 2)
            self.assertIn("lost é.bin", named[0])
            self.assertNotIn("there.bin", "".join(named))
            self.assertNotIn("edited.bin", named[0])        # the main folder has its real content, from the backup
            self.assertIn("edited.bin", named[1])           # the worktree doesn't

    def test_another_remote_when_the_first_is_gone(self):
        self.pushed()
        mirror = self.base / "mirror.git"
        sh(f"git clone -q --bare {system.quote(self.origin)} {system.quote(mirror)} && git remote add mirror {system.quote(mirror)}"
           f" && git fetch -q mirror && git remote add third {system.quote(self.base / 'never.git')}", self.repo)
        self.commit("local.txt", "only-local\n")
        bk = self.make_backup()
        self.origin.rename(self.base / "gone.git")
        res = self.restore_mod.restore(bk, self.base / "restored")
        self.assertEqual(sh("git rev-parse main", res.folder), sh("git rev-parse main", self.repo))
        self.assertEqual((res.folder / "local.txt").read_text(encoding="utf-8"), "only-local\n")
        missing = "\n".join(res.missing)
        self.assertIn("'origin'", missing)
        self.assertIn("'third'", missing)
        self.assertNotIn("'mirror'", missing)
        self.assertNotIn("commit", missing)
        for name in ("origin", "mirror", "third"):
            self.assertEqual(sh(f"git config --get-all remote.{name}.pushurl", res.folder).strip(), F.NO_PUSH)

    def group(self) -> Path:
        """A group of two repos, `api` and `web`, each with its own record. Becomes the project of this test."""
        group = self.base / "group"
        me = "git config user.name Tester && git config user.email tester@example.com"
        for name in ("api", "web"):
            sh(f"git init -q -b main {system.quote(group / name)}", self.base)
            sh(me, group / name)
            self.commit("r.txt", f"{name}\n", group / name)
        self.put(".gitignore", "api/\nweb/\n*.weave/\n", group)
        sh(f"git init -q -b main . && {me} && git add . && git commit -qm group", group)
        self.loom("warp", "--repo", "api=api", "--repo", "web=web", cwd=group)
        self.repo = group
        return group

    def test_the_worktrees_of_a_repo_in_a_group(self):
        group, outside = self.group(), self.base / "api-worktrees"
        cfg = group / "api" / ".orchestrator" / "config.toml"
        self.assertIn('worktree_dir = "../api.weave"', cfg.read_text(encoding="utf-8"))
        self.put("api/.orchestrator/config.toml", cfg.read_text(encoding="utf-8").replace('"../api.weave"', json.dumps(str(outside))))
        self.assertEqual(L.Loom(root=group / "api").worktree_root, outside)
        sh(f"git worktree add -q -b weave/x-01 {system.quote(outside / 'x-01')} main", group / "api")

        res = self.restore_mod.restore(self.make_backup(), self.base / "elsewhere" / "restored")
        child, top = L.Loom(root=res.folder / "api"), L.Loom(root=res.folder)
        self.assertEqual(res.worktrees, (child.worktree_root / "x-01",))
        for root in (child.worktree_root, *(top.wt_root(r) for r in top.repos()[1:])):
            self.assertTrue(system.inside(root, res.folder), root)
        self.assertIn("api/.orchestrator/config.toml", self.restore_mod.report(res))
        self.assertNotIn("web/.orchestrator/config.toml", self.restore_mod.report(res))

    def test_a_worktree_folder_set_in_the_groups_own_settings(self):
        group, outside = self.group(), self.base / "api-worktrees"
        for name in ("api", "web"):
            shutil.rmtree(group / name / ".orchestrator")
        cfg = group / ".orchestrator" / "config.toml"
        text = cfg.read_text(encoding="utf-8").replace('records = "own"\n', "")
        self.put(".orchestrator/config.toml", f'{text}\n[workspace.api]\nbase = "main"\nworktree_dir = {json.dumps(str(outside))}\n')
        before = L.Loom(root=group)
        self.assertEqual(before.wt_root(before.repo_named("api")), outside)

        res = self.restore_mod.restore(self.make_backup(), self.base / "elsewhere" / "restored")
        top = L.Loom(root=res.folder)
        self.assertEqual(top.wt_root(top.repo_named("api")), res.folder / "api.weave")
        self.assertEqual(top.repo_named("api").settings["base"], "main")
        self.assertIn("[workspace.api]", self.restore_mod.report(res))

    def test_nothing_of_the_backup_steers_the_terminal(self):
        self.pushed()
        bk = self.make_backup()
        for i, at in enumerate(("\x1b[31mred", "soon", "", None)):
            self.refused(self.tampered(bk, f"bad-{i}", lambda m, at=at: m.update(at=at)), f"dest-{i}")

        def change(m):
            m["project"] = "proj\x1b[2J\nnext line"
            m["at"] = m["at"].replace("T", "\x1b")
            m["repos"][0]["remotes"] = {"origin": "/nowhere\x1b[2J", "c1\x9b2J": "/nowhere-else"}
            m["repos"][0]["refs"].append(["refs/heads/c1\x9b2J", "1" * 40, ""])
            m["missed"] = [["a.txt", "gone\x1b[2J"]]

        res = self.restore_mod.restore(self.tampered(bk, "bad", change), self.base / "restored", now=dt.datetime.fromisoformat(bk.at))
        said = [*res.notes, *res.missing, res.at, res.project, (res.folder / ".orchestrator" / "COPY.md").read_text(encoding="utf-8").replace("\n", "")]
        for text in said:
            self.assertTrue(text.isprintable(), repr(text))
        self.assertIn("less than a minute old", res.age)
        self.assertNotIn("\nnext line", (res.folder / ".orchestrator" / "COPY.md").read_text(encoding="utf-8"))

    def test_from_another_system(self):
        self.pushed()
        pushed_sha = sh("git rev-parse HEAD", self.repo).strip()
        self.commit("local.txt", "local-commit\n")
        sh(f"git worktree add -q -b weave/auth-01 {system.quote(self.wt1)} main", self.repo)
        self.put("wt-note.txt", "from-mac-worktree\n", self.wt1)
        self.put("nested/note.txt", "from-other-os\n")
        self.put(".orchestrator/todo/T1.md", "task-record\n")
        bk = self.make_backup()

        # Simulate a backup made on a Mac (absolute Mac worktree path) and Windows-style separator in a file path
        mac_bk = self.base / "mac-backup"
        shutil.copytree(bk.folder, mac_bk)
        m = json.loads((mac_bk / backup.LIST).read_text(encoding="utf-8"))
        for c in m["checkouts"]:
            if c["path"] != ".":
                c["path"] = "/Users/example/work/proj.weave/auth-01"
            for f in c["files"]:
                if f["path"] == "nested/note.txt":
                    f["path"] = "nested\\note.txt"
        m["repos"][0]["heads"] = [
            ["/Users/example/work/proj.weave/auth-01" if p != "." else p, oid]
            for p, oid in m["repos"][0]["heads"]
        ]
        self._resign(mac_bk, m)

        dest_online = self.base / "restored-mac"
        res_online = self.restore_mod.restore(mac_bk, dest_online)
        self.assertEqual((dest_online / "nested" / "note.txt").read_text(encoding="utf-8"), "from-other-os\n")
        self.assertEqual((dest_online / ".orchestrator" / "todo" / "T1.md").read_text(encoding="utf-8"), "task-record\n")
        self.assertEqual(len(res_online.worktrees), 1)
        self.assertTrue(system.inside(res_online.worktrees[0], dest_online))
        self.assertEqual((res_online.worktrees[0] / "wt-note.txt").read_text(encoding="utf-8"), "from-mac-worktree\n")

        # Without a network (unreachable remote path from the other system), restore still works and says what is missing
        offline_bk = self.base / "mac-offline-backup"
        shutil.copytree(mac_bk, offline_bk)
        m_off = json.loads((offline_bk / backup.LIST).read_text(encoding="utf-8"))
        m_off["repos"][0]["remotes"]["origin"] = "/Users/example/remotes/origin.git"
        self._resign(offline_bk, m_off)

        dest_offline = self.base / "restored-offline"
        res_offline = self.restore_mod.restore(offline_bk, dest_offline)
        text = self.restore_mod.report(res_offline)

        # Working tree edits, worktree edits, and records are still restored as a Test copy
        self.assertEqual((dest_offline / "nested" / "note.txt").read_text(encoding="utf-8"), "from-other-os\n")
        self.assertEqual((dest_offline / ".orchestrator" / "todo" / "T1.md").read_text(encoding="utf-8"), "task-record\n")
        self.assertEqual((res_offline.worktrees[0] / "wt-note.txt").read_text(encoding="utf-8"), "from-mac-worktree\n")
        self.assertIsNotNone(copies.test_copy(L.Loom(root=dest_offline)))

        # What is missing until the remote can be reached is clearly named
        self.assertTrue(res_offline.missing)
        self.assertIn("origin", text)
        self.assertIn(pushed_sha[:9], text)
        self.assertIn("refs/heads/main", text)


if __name__ == "__main__":
    unittest.main()
