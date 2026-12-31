"""Breaking test: an Antigravity agent with a PTY can add a secret file to a backup."""
from __future__ import annotations

import unittest

import test_backup as tb


class AntigravityAgentBackupTests(unittest.TestCase):
    def test_antigravity_agent_cannot_add_secret(self):
        helper = tb.BackupTests("test_only_the_user_adds_a_secret")
        helper.setUp()
        try:
            helper.put(".gitignore", ".env*\n")
            helper.pushed()
            helper.put(".env", f"API_KEY={tb.VALUE}\n")
            rc, said = helper.drive(
                "plain",
                terminal=True,
                above=[],
                env={"ANTIGRAVITY_AGENT": "1", "ANTIGRAVITY_CONVERSATION_ID": "conv-1"},
                more={"add": [".env"]},
            )
            self.assertEqual(rc, 3, said)
            self.assertIn("REFUSED", said)
            self.assertNotIn(tb.VALUE, said)
            self.assertFalse(helper.inside().has(tb.VALUE), "the Antigravity agent added .env to the backup")
        finally:
            helper.tearDown()
            helper.doCleanups()


if __name__ == "__main__":
    unittest.main()
