"""The version that new Tickets are stamped with."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "weave" / "scripts"))
import loom as L  # noqa: E402


class VersionTests(unittest.TestCase):
    def test_version(self):
        self.assertEqual(L.LOOM_VERSION, "0.34.0")


if __name__ == "__main__":
    unittest.main()
