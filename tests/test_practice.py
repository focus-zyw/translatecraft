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
        post(origin, {"prefs": {"rounds": 3}})
        extension = "chrome-extension://" + "a"*32
        post(extension, {"prefs": {"gap": 0}})
        for client in (extension, origin):
            self.assertEqual(post(client, {})["prefs"], {"gap": 0, "rounds": 3})

    def test_delayed_extension_checkpoint_cannot_rewind_or_double_count(self):
        from translatecraft import learning
        cfg = AppConfig(db_path=self.root/"test.db", glossary_path=self.root/"terms.json")
        engine = TranslationEngine(cfg)
        self.addCleanup(engine.close)
        server = WorkbenchServer(cfg, engine, port=0, icon_path=self.root/"test.ico")
        origin = server.start()
        self.addCleanup(server.stop)
        extension = "chrome-extension://" + "a"*32

        def save(client, done, **extra):
            progress = dict(order="both", rounds=1, done=done)
            body = dict(key=self.key, progress=progress, **extra)
            req = Request(origin + "/api/practice", json.dumps(body).encode(),
                          {"Origin": client, "Content-Type": "application/json"})
            with urlopen(req, timeout=3) as resp:
                return json.load(resp)

        first = save(origin, 0)
        save(extension, 1)
        save(origin, 2)
        with self.assertRaises(HTTPError) as stale:
            save(extension, 1)
        self.assertEqual(stale.exception.code, 409)
        self.assertEqual(save(origin, 2)["progress"]["done"], 2)
        self.assertEqual(learning.summary(None)["lifetime"], 2)

        # An explicit restart is valid, but the previous run must not advance it.
        second = save(extension, 0)
        self.assertNotEqual(first["session"], second["session"])
        with self.assertRaises(HTTPError) as stale:
            save(origin, 1, session=first["session"])
        self.assertEqual(stale.exception.code, 409)
        self.assertEqual(practice.exchange({"key": self.key})["progress"]["done"], 0)
        for client in (extension, origin):
            save(client, 1, session=second["session"])
        self.assertEqual(learning.summary(None)["lifetime"], 3)

    def test_staged_restart_is_atomic_with_first_count_and_survives_write_failure(self):
        from contextlib import closing
        import sqlite3
        from translatecraft import learning

        def save(done, **extra):
            item = dict(order="source", rounds=3, done=done)
            return practice.exchange(dict(key=self.key, progress=item, **extra))

        # Simulate an existing row created before session identifiers.
        practice.exchange({})
        path = self.root / "practice.sqlite3"
        previous = dict(order="both", rounds=2, done=2)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("INSERT INTO progress VALUES (?,?)", (self.key, json.dumps(previous)))
        first = save(0, stage=True)
        retry = save(0, stage=True)
        self.assertEqual(retry["progress"]["done"], 0)
        self.assertEqual(practice.exchange({"key": self.key})["progress"], previous)
        with self.assertRaises(practice.StaleProgress):
            save(1, session=first["session"])
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TRIGGER fail_save BEFORE INSERT ON progress
                          BEGIN SELECT RAISE(ABORT, 'mock disk failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            save(1, session=retry["session"])
        self.assertEqual(learning.summary(None)["lifetime"], 0)
        self.assertEqual(practice.exchange({"key": self.key})["progress"], previous)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("DROP TRIGGER fail_save")
        for _ in range(2):
            save(1, session=retry["session"])
        self.assertEqual(learning.summary(None)["lifetime"], 1)
        self.assertEqual(practice.exchange({"key": self.key})["progress"],
                         dict(order="source", rounds=3, done=1))
