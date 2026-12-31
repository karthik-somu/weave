"""Breaking test: a secret value from .env whose key lacks a secret keyword leaks via an unignored file."""
from __future__ import annotations

import unittest

import test_backup as tb


class EnvValueSecretBackupTests(unittest.TestCase):
    def test_env_value_without_secret_key_name_is_left_out(self):
        helper = tb.BackupTests("test_secrets_are_left_out_and_named")
        helper.setUp()
        try:
            val = "x9k2m8p4q7r1w3z5"
            helper.put(".gitignore", ".env\n")
            helper.pushed()
            helper.put(".env", f"STRIPE_LIVE={val}\n")
            helper.put("notes.txt", f"prod value: {val}\n")
            folder, said = helper.new()
            got = helper.inside(folder)
            self.assertFalse(got.has(val), "a secret value from .env leaked into the backup through notes.txt")
            self.assertIn("notes.txt", said)
            self.assertNotIn(val, said)
        finally:
            helper.tearDown()
            helper.doCleanups()


if __name__ == "__main__":
    unittest.main()
