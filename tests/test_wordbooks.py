from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from translatecraft import ecdict
from translatecraft.storage import TranslationStore


class WordbookTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "library.db"
        self.store = TranslationStore(self.path)
        self.addCleanup(self.store.close)

    def request(self, action="wordbooks", **fields):
        return self.store.material_request(dict(action=action, **fields))

    def test_shared_mastery_persists_without_creating_materials(self):
        stats = self.request()["stats"]
        self.assertEqual(set(stats), {"all", *ecdict.EXAMS})
        self.assertLess(stats["all"]["total"], sum(stats[key]["total"] for key in ecdict.EXAMS))
        for exam in ("cet4", "ielts"):
            response = self.request("mastery", exam=exam, word="Significant", known=True, state="known")
            self.assertEqual(response["count"], 1)
            for key, progress in response["stats"].items():
                self.assertEqual(progress["known"], 1)
                self.assertEqual(progress["total"], stats[key]["total"])
        self.assertIsNone(self.request("daily")["card"])
        other = TranslationStore(self.path)
        self.addCleanup(other.close)
        retained = other.material_request(dict(action="wordbooks", exam="ky", state="known"))
        self.assertEqual(retained["items"][0]["word"], "significant")
        cleared = self.request("mastery", word="significant", known=False, exam="toefl", state="known")
        self.assertFalse(cleared["items"])
        self.assertEqual(cleared["stats"], stats)

    def test_browse_and_validate(self):
        first = self.request(exam="cet4", order="az")
        second = self.request(exam="cet4", order="az", page=2)
        words = [item["word"] for item in first["items"] + second["items"]]
        self.assertEqual(len(words), 40)
        self.assertEqual(words, sorted(set(words)))
        self.assertEqual(first["count"], first["stats"]["cet4"]["total"])
        self.assertTrue(self.request(query="重要的")["items"])
        self.assertEqual(self.request(query="SIGNIFICANT")["items"][0]["word"], "significant")
        for fields in (dict(page=0), dict(state="bad"), dict(order="bad"), dict(exam="gre")):
            with self.assertRaises(ValueError):
                self.request(**fields)
        for fields in (dict(word="badzzzzz", known=True), dict(word="go", exam="cet4", known=True),
                       dict(word="go", known=1)):
            with self.assertRaises(ValueError):
                self.request("mastery", **fields)

    def test_explicit_save_only_and_duplicate_protection(self):
        self.request("book_save", word="significant")
        self.request("save", kind="word", source_text="significant", base=1, content="重要的", notes="自定义")
        result = self.request("book_save", word="significant", exam="ky", query="significant")
        self.assertTrue(result["items"][0]["saved"])
        self.assertEqual(result["stats"]["all"]["known"], 0)
        self.request("mastery", word="significant", known=True)
        card = self.request("daily")["card"]
        self.assertEqual(card["notes"], "自定义")
        self.assertEqual(card["current_version"], 2)
        self.request("book_save", word="account for")
        self.assertEqual(self.request("search", kind="expression")["items"][0]["source_text"], "account for")
