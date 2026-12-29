from datetime import datetime, timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from translatecraft.materials import Conflict
from translatecraft.storage import TranslationStore


class DailyReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "review.db"
        self.store = TranslationStore(self.path)
        self.addCleanup(self.store.close)
        clock = patch("translatecraft.spaced_review.datetime", wraps=datetime)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.today = datetime(2026, 1, 10, 18)
        self.clock.now.return_value = self.today

    def request(self, action="daily", **fields):
        return self.store.material_request(dict(action=action, **fields))

    def save(self, text="hello", **fields):
        return self.request("save", base=0, kind="word", source_text=text, content="你好", **fields)["material"]

    def score(self, card, rating):
        return self.request("rate", id=card["id"], base=card["current_version"],
                            attempts=card["attempts"], rating=rating)

    def test_retry_persistence_and_calendar(self):
        self.assertIsNone(self.request()["card"])
        self.save(notes="问候")
        card = self.request()["card"]
        self.assertEqual(card["notes"], "问候")
        self.assertEqual(card["intervals"], dict(again=0, hard=1, good=2, easy=4))
        result = self.score(card, "again")
        self.assertIsNone(result["card"])
        self.assertEqual(result["upcoming"], result["now"] + 600)
        other = TranslationStore(self.path)
        self.addCleanup(other.close)
        self.clock.now.return_value = self.today + timedelta(seconds=599)
        self.assertIsNone(other.material_request(dict(action="daily"))["card"])
        self.clock.now.return_value += timedelta(seconds=1)
        card = other.material_request(dict(action="daily"))["card"]
        self.assertEqual(card["attempts"], 1)
        result = self.score(card, "good")
        self.assertEqual(result["reviewed"], 1)
        self.assertEqual(datetime.fromtimestamp(result["scheduled"]), datetime(2026, 1, 12))
        self.assertEqual(self.store.learning_counts()[0], {"2026-01-10": (1, 1)})
        self.clock.now.return_value = datetime(2026, 1, 12)
        card = self.request()["card"]
        self.assertEqual(card["intervals"]["easy"], 8)
        self.assertEqual(datetime.fromtimestamp(self.score(card, "easy")["scheduled"]), datetime(2026, 1, 20))

    def test_daily_receipt_rolls_back_with_the_grade_and_expires_on_restart(self):
        card = self.save()
        key = "a"*32
        grade = dict(id=card["id"], base=1, attempts=0, rating="good", request_id=key)
        with self.assertRaises(ValueError):
            self.request("rate", **dict(grade, request_id="bad"))
        self.store._conn.execute("""CREATE TEMP TRIGGER fail_receipt AFTER INSERT ON daily_grade_receipts
                                    BEGIN SELECT RAISE(ABORT,'fixture rollback'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.request("rate", **grade)
        self.store._conn.execute("DROP TRIGGER fail_receipt")
        queue = self.request(request_id=key)
        self.assertIsNone(queue["receipt"])
        self.assertEqual(queue["card"]["attempts"], 0)
        self.assertEqual(self.store.learning_counts()[0], {})
        self.assertEqual(self.request("rate", **grade)["receipt"], key)
        self.assertEqual(self.request(request_id=key)["receipt"], key)
        self.assertIsNone(self.request(request_id="b"*32)["receipt"])
        other = TranslationStore(self.path)
        self.addCleanup(other.close)
        current = other.material_request(dict(action="daily", request_id=key))
        self.assertIsNone(current["receipt"])
        self.assertEqual(current["reviewed"], 1)

    def test_daily_receipts_are_bounded_and_cannot_grade_a_new_attempt_twice(self):
        mid = self.save()["id"]
        for attempt in range(65):
            grade = dict(id=mid, base=1, rating="again", attempts=attempt)
            if attempt == 1:
                with self.assertRaises(Conflict):
                    self.request("rate", request_id="0"*32, **grade)
            self.request("rate", request_id=f"{attempt:032x}", **grade)
            self.clock.now.return_value += timedelta(minutes=10)
        self.assertIsNone(self.request(request_id="0"*32)["receipt"])
        self.assertEqual(self.request(request_id=f"{1:032x}")["receipt"], f"{1:032x}")
        self.assertEqual(self.request()["card"]["attempts"], 65)

    def test_new_limit_and_overdue_priority(self):
        for i in range(12):
            self.save("word" + str(i))
        batch = self.request()
        self.assertEqual(batch["new"], 10)
        for _ in range(10):
            batch = self.score(batch["card"], "hard")
        self.assertIsNone(batch["card"])
        self.clock.now.return_value += timedelta(days=2)
        batch = self.request()
        self.assertEqual((batch["due"], batch["new"], batch["reviewed"]), (10, 2, 0))
        self.assertEqual(batch["card"]["attempts"], 1)

    def test_stale_edits_duplicate_ratings_and_delete(self):
        self.store.collect_material(dict(kind="sentence", english="It works."), "hud")
        card = self.request()["card"]
        self.request("save", kind="sentence", id=card["id"], base=1, content="有效。")
        with self.assertRaises(Conflict):
            self.score(card, "again")
        current = self.request()["card"]
        self.assertEqual(current["content"], "有效。")
        with self.assertRaises(ValueError):
            self.score(current, "bad")
        self.score(current, "good")
        with self.assertRaises(Conflict):
            self.score(current, "good")
        self.assertEqual(self.store.learning_counts()[0], {"2026-01-10": (1, 0)})
        self.request("delete", kind="sentence", id=card["id"], base=2)
        self.assertIsNone(self.request()["upcoming"])
        self.assertEqual(self.store.load_review(), [])

    def test_deleting_rated_card_does_not_reopen_daily_slot(self):
        for i in range(11):
            self.save("word" + str(i))
        batch = self.request()
        for _ in range(10):
            card = batch["card"]
            self.score(card, "easy")
            self.request("delete", kind="word", id=card["id"], base=card["current_version"])
            batch = self.request()
        other = TranslationStore(self.path)
        self.addCleanup(other.close)
        batch = other.material_request(dict(action="daily"))
        self.assertEqual(batch["new"], 0)
        self.assertIsNone(batch["card"])
        self.assertEqual(datetime.fromtimestamp(batch["upcoming"]), datetime(2026, 1, 11))
        self.clock.now.return_value = datetime(2026, 1, 11)
        self.assertEqual(self.request()["card"]["source_text"], "word10")

    def test_revision_and_restore_keep_existing_schedule(self):
        self.save(notes="original")
        card = self.request()["card"]
        scheduled = self.score(card, "good")["scheduled"]
        key = dict(kind="word", id=card["id"])
        self.request("save", **key, base=1, notes="edited")
        self.assertEqual(self.request()["upcoming"], scheduled)
        self.request("save", **key, base=2, content="您好")
        self.assertEqual(self.request()["upcoming"], scheduled)
        self.request("restore", **key, base=3, version=1)
        self.assertEqual(self.request()["upcoming"], scheduled)
        self.clock.now.return_value = datetime.fromtimestamp(scheduled)
        current = self.request()["card"]
        self.assertEqual((current["attempts"], current["content"], current["notes"]), (1, "你好", "original"))

    def test_deleted_reviews_count_once_on_last_review_day(self):
        self.save()
        self.score(self.request()["card"], "hard")
        self.clock.now.return_value = datetime(2026, 1, 11, 23, 49)
        self.assertEqual(self.request()["reviewed"], 0)
        self.score(self.request()["card"], "again")
        self.clock.now.return_value += timedelta(minutes=10)
        card = self.request()["card"]
        self.assertEqual(self.score(card, "good")["reviewed"], 1)
        self.request("delete", kind="word", id=card["id"], base=card["current_version"])
        other = TranslationStore(self.path)
        self.addCleanup(other.close)
        batch = other.material_request(dict(action="daily"))
        self.assertEqual(batch["reviewed"], 1)
        self.assertIsNone(batch["card"])
        self.assertIsNone(batch["upcoming"])
        self.clock.now.return_value += timedelta(minutes=1)
        self.assertEqual(self.request()["reviewed"], 0)
        self.assertEqual(self.store.learning_counts()[0], {"2026-01-10": (0, 1), "2026-01-11": (1, 1)})
