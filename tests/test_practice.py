import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from translatecraft import practice, speech_config
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.web_server import WorkbenchServer


class PracticeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        rate = patch.object(speech_config, "RATE_FILE", self.root / "rate")
        rate.start()
        self.addCleanup(rate.stop)
        self.key = practice.material_id("en-US", "Sample private text", "示例")

    def test_settings_merge_and_progress_survives_reopen(self):
        practice.exchange({"prefs": {"rounds": 3, "order": "both"}})
        practice.exchange({"prefs": {"gap": 0}})
        item = {"order": "both", "rounds": 3, "done": 1}
        practice.exchange({"key": self.key, "progress": item})
        snapshot = practice.exchange({"key": self.key})
        self.assertEqual(snapshot["progress"], item)
        self.assertEqual(snapshot["prefs"], {"rounds": 3, "order": "both", "gap": 0})
        self.assertNotIn(b"Sample private text", (self.root/"practice.sqlite3").read_bytes())
        other = practice.material_id("en-US", "Sample private text", "新译文")
        self.assertIsNone(practice.exchange({"key": other})["progress"])
        self.assertEqual(self.key, practice.material_id("en-US", " Sample private text\n", "示例"))

    def test_bad_state_is_rejected(self):
        for body in [
            {"key": "invalid"}, {"prefs": {"provider": "azure"}}, {"prefs": {"rounds": True}},
            {"prefs": {"order": "unsupported"}}, {"prefs": {"gap": -1}}, {"source": "text"},
            {"key": self.key, "progress": {"order": "target", "rounds": 1, "done": 2}},
            {"progress": {"order": "source", "rounds": 3, "done": 1}},
        ]:
            with self.subTest(body=body), self.assertRaises(ValueError):
                practice.exchange(body)

    def test_extension_and_workbench_share_state_only_on_allowed_origins(self):
        cfg = AppConfig(db_path=self.root/"test.db", glossary_path=self.root/"terms.json")
        engine = TranslationEngine(cfg)
        self.addCleanup(engine.close)
        server = WorkbenchServer(cfg, engine, port=0, icon_path=self.root/"test.ico")
        origin = server.start()
        self.addCleanup(server.stop)

        def post(source, data):
            headers = {"Content-Type": "application/json"}
            if source:
                headers["Origin"] = source
            req = Request(origin+"/api/practice", data=json.dumps(data).encode(), headers=headers)
            with urlopen(req, timeout=3) as result:
                return json.load(result)

        for source in (None, "https://example.com"):
            with self.assertRaises(HTTPError) as error:
                post(source, {"prefs": {"order": "reverse"}})
            self.assertEqual(error.exception.code, 403)
        post("chrome-extension://" + "a"*32, {"prefs": {"gap": "auto"}})
        self.assertEqual(post(origin, {})["prefs"], {"gap": "auto"})
