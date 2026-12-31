"""Two programs ask for the same folder at once: the one that made it must still be on the list."""
import contextlib
import time
import unittest
from pathlib import Path

from test_leftovers import Base, system


class SamePathTests(Base):
    def test_two_writers_of_one_path(self):
        self.folder("first", "warm up")                 # makes ~/.weave/leftovers
        target = self.dir / "shared"
        code = "try:\n    leftovers.folder(Path(sys.argv[1]), 'same')\nexcept OSError:\n    pass"
        with open(self.home / ".weave" / "leftovers" / "list.lock", "a+", encoding="utf-8") as fh:
            system.lock(fh)                             # both get as far as waiting for the list
            two = [self.child(code, target) for _ in range(2)]
            time.sleep(3)
        self.assertEqual([(p.wait(60), p.stderr.read()) for p in two], [(0, ""), (0, "")])
        self.assertTrue(target.is_dir())
        self.clear("same")
        self.assertFalse(target.exists(), "the folder weave made was struck off the list, and stays for good")


if __name__ == "__main__":
    unittest.main()
