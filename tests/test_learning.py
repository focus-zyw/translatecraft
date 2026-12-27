from datetime import date, timedelta
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from translatecraft import learning, practice, speech_config
from translatecraft.cache import TranslationResult
from translatecraft.storage import TranslationStore
from translatecraft.materials import Conflict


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

    def test_review_receipt_upgrade_rollback_and_restart(self):
        store = self.store
        key = store.record(TranslationResult("sample", "en2zh", 1, "demo", "", "例"))
        store.set_starred(key, True)
        base = store.save_review([dict(id=key, grade="pending")])
        store._conn.execute("DROP TABLE review_receipt")
        other = TranslationStore(store.db_path)
        self.addCleanup(other.close)
        before = other.review_state()
        self.assertEqual((before[0], before[1][0]["grade"], before[2]), (base, "pending", None))
        cards = [dict(id=key, grade="known")]
        with self.assertRaises(ValueError):
            other.save_review(cards, base, "invalid")
        other._conn.execute("""CREATE TEMP TRIGGER reject_receipt BEFORE INSERT ON review_receipt
                               BEGIN SELECT RAISE(ABORT, 'receipt failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            other.save_review(cards, base, "a"*32)
        self.assertEqual(store.review_state(), before)
        self.assertEqual(store.learning_counts()[0], {})
        revision = store.save_review(cards, base, "b"*32)
        reopened = TranslationStore(store.db_path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.review_state(), (revision, [], "b"*32))
        reopened.save_review([])
        self.assertIsNone(store.review_state()[2])
        self.assertEqual(list(store.learning_counts()[0].values()), [(1, 0)])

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

    def test_stale_favorites_cannot_replace_an_existing_round_with_a_partial_one(self):
        ids = []
        for text in ("first", "second"):
            key = self.store.record(TranslationResult(text, "en2zh", 1, "demo", "", "例"))
            self.store.set_starred(key, True)
            ids.append(key)
        cards = [dict(id=key, grade="pending") for key in ids]
        self.store.save_review(cards[:1])
        self.store.set_starred(ids[1], False)
        before = self.store.review_snapshot()
        with self.assertRaises(Conflict):
            self.store.save_review([dict(cards[0], grade="known"), cards[1]], base=before[0])
        self.assertEqual(self.store.review_snapshot(), before)
        self.assertEqual(self.store.learning_counts()[0], {})

    def test_concurrent_grades_count_once_across_connections(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        other = TranslationStore(self.store.db_path)
        self.addCleanup(other.close)
        key = self.store.record(TranslationResult("sample", "en2zh", 1, "demo", "", "例"))
        self.store.set_starred(key, True)
        self.store.save_review([dict(id=key, grade="pending")])
        cards = [dict(id=key, grade="known")]
        paused, competing, release = Event(), Event(), Event()

        def pause_before_delete(sql):
            if sql == "DELETE FROM review_round" and not paused.is_set():
                paused.set()
                release.wait(5)

        def observe_writer(sql):
            if sql in ("BEGIN IMMEDIATE", "DELETE FROM review_round"):
                competing.set()

        self.store._conn.set_trace_callback(pause_before_delete)
        other._conn.set_trace_callback(observe_writer)
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(self.store.save_review, cards)
            try:
                self.assertTrue(paused.wait(3))
                second = pool.submit(other.save_review, cards)
                self.assertTrue(competing.wait(3))
            finally:
                release.set()
            first.result()
            second.result()
        self.assertEqual(learning.summary(self.store)["lifetime"], 1)
