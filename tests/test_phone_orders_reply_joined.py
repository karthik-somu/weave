"""Breaking test: replying to a joined news.decide message that names one question."""
from __future__ import annotations

import time
import unittest

import test_phone_orders as _base
from stand_in_telegram import BOT, USER

import news  # noqa: E402


class BreakReplyJoined(_base.PhoneOrderTests):
    def test_reply_to_joined_news_message(self):
        telegram = self.telegram()
        self.linked(telegram)
        one = self.ask("auth/01", "Keep the old name?")
        at = time.time() - 10 * 60
        texts, _ = news.decide(
            [
                {"id": "s1", "kind": "stopped", "ticket": "auth/02", "title": "Build failed", "at": at},
                {"id": "q1", "kind": "needs_you", "ticket": "auth/01", "title": self.lm().ticket("auth/01").title, "at": at + 10},
            ],
            time.time(),
            quiet="off",
            short=False,
            project="proj",
            questions=self.orders.questions(self.lm()),
        )
        self.assertEqual(len(texts), 1)
        self.assertIn(f"question #{one}", texts[0])
        bot_msg = {"message_id": 8, "from": BOT, "chat": {"id": USER, "type": "private"}, "date": int(at), "text": texts[0]}
        self.take(telegram, "Rename it", reply_to_message=bot_msg)
        self.assertEqual(self.answers("auth/01"), ["Asked: Keep the old name?\n\nRename it"])
        self.assertEqual(self.state("auth/01")["state"], "READY")


for _name in list(dir(_base.PhoneOrderTests)):
    if _name.startswith("test_"):
        setattr(BreakReplyJoined, _name, None)

if __name__ == "__main__":
    unittest.main()
