"""A linked worktree outside a listed folder holds work that exists only in the listed repo."""
import unittest

import quick
from test_leftovers import Base


class OutsideWorktreeTests(Base):
    def test_uncommitted_files_in_a_worktree_outside_the_folder(self):
        repo = self.repo(self.folder("shop"))
        tree = self.dir / "shop.weave-one"
        quick.sh(f"git worktree add -q -b one '{quick.slash(tree)}'", repo)
        (tree / "idea.py").write_text("x = 1\n", encoding="utf-8")
        quick.sh("git add idea.py", tree)
        self.clear()
        self.assertTrue((repo / ".git").is_dir(), "the repo of a worktree with uncommitted work was removed")

    def test_commits_of_a_detached_worktree_outside_the_folder(self):
        repo = self.repo(self.folder("shop"))
        tree = self.dir / "shop.weave-two"
        quick.sh(f"git worktree add -q --detach '{quick.slash(tree)}'", repo)
        quick.sh("echo more >> README.md && git commit -qam more", tree)
        self.clear()
        self.assertTrue((repo / ".git").is_dir(), "commits that are on no branch were removed with the repo")


if __name__ == "__main__":
    unittest.main()
