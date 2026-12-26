from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from translatecraft import learning, practice, speech_config
from translatecraft.cache import TranslationResult
from translatecraft.storage import TranslationStore


class LearningTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        override = patch.object(speech_config, "RATE_FILE", root / "rate")
        override.start()
        self.addCleanup(override.stop)
        self.store = TranslationStore(root / "history.db")
        self.addCleanup(self.store.close)

    def test_goal_and_training_dedup(self):
        self.assertEqual(learning.summary(None)["goal"], 10)
        for bad in (False, 0, -1, "10", 501, 1.5):
            with self.assertRaises(ValueError):
                learning.summary(None, bad)
        learning.summary(None, 2)
        for done in [0, 1, 1, 2, 2]:
            practice.exchange({"key": "f"*64, "progress": {"order": "both", "rounds": 1, "done": done}})
        data = learning.summary(None)
        self.assertEqual(data["goal"], 2)
        self.assertEqual(data["days"][-1]["practice"], 2)
        self.assertEqual(data["lifetime"], 2)
        self.assertEqual(data["streak"], 1)

    def test_review_decisions_and_final_card(self):
        store = self.store
        item = store.record(TranslationResult("Hello", "en2zh", 1, "demo", "你好", "你好"))
        store.set_starred(item, True)
        for grade in ("pending", "retry", "retry", "pending", "known", "known"):
            store.save_review([dict(id=item, grade=grade)])
        data = learning.summary(store)
        self.assertEqual(data["pending"], 0)
        self.assertEqual(data["favorites"], 1)
        self.assertFalse(store.load_review())
        self.assertEqual(data["days"][-1]["known"], 1)
        self.assertEqual(data["days"][-1]["retry"], 1)
        self.assertEqual(data["lifetime"], 2)

    def test_calendar_streak_through_yesterday_with_gap(self):
        for delta in (1, 2, 4, 12):
            day = (date.today() - timedelta(days=delta)).isoformat()
            with self.store._conn as db:
                db.execute("INSERT INTO daily_reviews VALUES(?,1,0)", (day,))
        data = learning.summary(self.store)
        self.assertEqual(data["streak"], 2)
        self.assertEqual(data["lifetime"], 4)
        self.assertEqual([d["total"] for d in data["days"]], [0, 0, 1, 0, 1, 1, 0])

    def test_removing_last_unfinished_favorite_completes_round(self):
        for action in ("unstar", "delete"):
            with self.subTest(action=action):
                ids = []
                for word in ("first", "second"):
                    key = self.store.record(TranslationResult(word, "en2zh", 1, "demo", "词", "词"))
                    self.store.set_starred(key, True)
                    ids.append(key)
                cards = [dict(id=key, grade="pending") for key in ids]
                self.store.save_review(cards)
                cards[0]["grade"] = "known"
                self.store.save_review(cards)
                self.assertEqual(len(self.store.load_review()), 2)
                if action == "unstar":
                    self.store.set_starred(ids[1], False)
                else:
                    self.store.delete_record(ids[1])
                self.assertEqual(self.store.load_review(), [])
                self.store.save_review(cards)  # A stale window submits the removed card.
                self.assertEqual(self.store.load_review(), [])
                self.assertEqual(self.store.list_records(starred_only=True)[0]["id"], ids[0])
