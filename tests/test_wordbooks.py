from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from translatecraft import ecdict, web_server, wordbooks
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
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


    def test_guarded_writes_reject_replaced_backend_and_missing_generation(self):
        root = self.path.parent
        catalog = {"focus": ("集中", ["cet4"], 1, "FRQ")}

        @contextmanager
        def serve(name, port=0):
            cfg = AppConfig(config_path=root / "config.json", glossary_path=root / "terms.json",
                            db_path=root / name)
            engine = TranslationEngine(cfg)
            server = web_server.WorkbenchServer(cfg, engine, port=port, icon_path=root / "tc.ico")
            try:
                yield server.start()
            finally:
                server.stop()
                engine.close()

        def post(origin, action, *, suffix="", expected=200, **fields):
            body = dict(fields, action=action, query="focus")
            req = Request(origin + "/api/materials" + suffix, data=json.dumps(body).encode(),
                          headers={"Origin": origin, "Content-Type": "application/json"})
            try:
                with urlopen(req, timeout=5) as response:
                    self.assertEqual(response.status, expected)
                    return json.load(response)
            except HTTPError as error:
                error.close()
                self.assertEqual(error.code, expected)

        with (patch.object(wordbooks, "_catalog", return_value=catalog),
              patch.object(web_server, "azure_available", return_value=False),
              patch.object(web_server, "warm_azure")):
            with serve("old.db") as origin:
                old = post(origin, "wordbooks")
            with serve("replacement.db", urlsplit(origin).port) as replacement:
                self.assertEqual(replacement, origin)
                current = post(origin, "wordbooks")
                self.assertNotEqual(old["generation"], current["generation"])
                for action in ("mastery", "book_save"):
                    fields = dict(word="focus", known=True)
                    for invalid in ({}, {"generation": old["generation"]}, {"generation": None}):
                        post(origin, action, suffix="/wordbooks", expected=409, **fields, **invalid)
                    post(origin, action, expected=409, generation=old["generation"], **fields)
                    self.assertEqual(post(origin, "wordbooks"), current)
                    updated = post(origin, action, suffix="/wordbooks", generation=current["generation"], **fields)
                    self.assertEqual(updated["generation"], current["generation"])
                    current = updated
                self.assertTrue(current["items"][0]["known"])
                self.assertTrue(current["items"][0]["saved"])
                post(origin, "delete", suffix="/wordbooks", expected=400)
