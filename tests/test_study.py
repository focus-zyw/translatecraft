from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from translatecraft import learning, materials, speech_config, study
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.web_server import WorkbenchServer


class StudyTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        override = patch.object(speech_config, "RATE_FILE", self.root / "rate")
        override.start()
        self.addCleanup(override.stop)
        self.cfg = AppConfig.load(self.root / "cfg.json", db_path=self.root / "store.db")
        self.engine = TranslationEngine(self.cfg)
        self.addCleanup(self.engine.close)
        self.store = self.engine.store
        self.day = date.today()
        self.data = dict(lang="en-US", mode="recall", task="a"*64, outcome="known", attempt_id="b"*32)

    def send(self, day=0, **override):
        return study.exchange(self.store, self.data | override, write=True, today=self.day+timedelta(days=day))

    def today(self, day=0, lang="en-US"):
        return study.exchange(self.store, {"lang": lang}, write=False, today=self.day+timedelta(days=day))

    def test_retry_across_midnight_and_first_recall(self):
        self.send(-1)
        self.assertTrue(self.send()["duplicate"])
        self.send(attempt_id="c"*32, outcome="retry")
        self.send(attempt_id="d"*32)
        stats = learning.summary(self.store)
        self.assertEqual(stats["lifetime"], 2)
        day = stats["days"][-1]
        self.assertEqual([day[k] for k in ("total","attempts","recall","first","passed")], [1,2,1,1,0])
        with self.assertRaises(ValueError):
            self.send(mode="listening")

    def test_listening_never_counts_in_cross_day_first_recall_and_is_idempotent(self):
        # Day -1 listening attempt (e.g., blind / ABX / context)
        t1 = "1" * 64
        r1 = self.send(-1, mode="listening", task=t1, outcome="retry", attempt_id="1" * 32)
        self.assertFalse(r1["duplicate"])
        # Same attempt_id submitted again next day must be idempotent and keep original day
        r2 = self.send(0, mode="listening", task=t1, outcome="retry", attempt_id="1" * 32)
        self.assertTrue(r2["duplicate"])
        self.assertEqual(r2["day"], (self.day - timedelta(days=1)).isoformat())
        # Day 0 new listening attempt on same task (simulating cross-day passing blind/ABX/context)
        self.send(0, mode="listening", task=t1, outcome="known", attempt_id="2" * 32)
        stats = learning.summary(self.store)
        today_row = stats["days"][-1]
        self.assertEqual(today_row["listening"], 1)
        # Listening MUST NEVER count toward dictation/recall cross-day first independent completion!
        self.assertEqual(today_row["first"], 0)
        self.assertEqual(today_row["passed"], 0)

    def test_shadow_restore_and_isolation(self):
        self.send(mode="shadow", outcome="complete")
        self.assertEqual(self.today()["completed"], ["a"*64])
        self.assertFalse(self.today(1)["completed"])
        self.assertFalse(self.today(lang="en-GB")["completed"])
        for bad in ({"mode":"other"}, {"task":"raw text"}, {"attempt_id":3}, {"outcome":"complete"}):
            with self.assertRaises(ValueError):
                self.send(**bad)

    def test_delayed_start_cannot_reopen_completed_attempt(self):
        item = self.store.material_request(dict(action="save", kind="sentence", source_text="Example",
                                                content="示例", direction="en2zh", base=0))["material"]
        self.store.material_request(dict(action="enroll", id=item["id"], base=1, mode="recall"))
        key = self.today()["tasks"][0]["task"]
        server = WorkbenchServer(self.cfg, self.engine, port=0, icon_path=self.root/"icon.ico")
        origin = server.start()
        self.addCleanup(server.stop)

        def submit(outcome, **fields):
            data = self.data | dict(task=key, outcome=outcome) | fields
            req = Request(origin + "/api/learning/attempts", json.dumps(data).encode(),
                          {"Content-Type": "application/json", "Origin": origin})
            with urlopen(req, timeout=4) as resp:
                return json.load(resp)

        submit("started")
        submit("known")
        submit("started")
        self.assertEqual(self.today(1)["tasks"][0]["status"], "later")
        with self.assertRaises(HTTPError) as conflict:
            submit("started", lang="en-GB")
        self.assertEqual(conflict.exception.code, 400)
        submit("started", attempt_id="c"*32)
        self.assertEqual(self.today(1)["tasks"][0]["status"], "started")
        self.assertEqual(learning.summary(self.store)["lifetime"], 1)

    def test_material_lifecycle(self):
        save = dict(action="save",kind="sentence",source_text="I can swim.",content="我会游泳",direction="en2zh",base=0)
        item = self.store.material_request(save)["material"]
        mid = item["id"]
        for mode in ("recall","dictation","recall"):
            self.store.material_request(dict(action="enroll",id=mid,base=1,mode=mode))
        tasks = self.today()["tasks"]
        self.assertEqual(len(tasks),2)
        key = next(x["task"] for x in tasks if x["mode"]=="recall")
        self.send(task=key,outcome="started")
        self.assertEqual(self.today(1)["tasks"][0]["status"],"started")
        self.send(task=key,outcome="skip")
        self.assertEqual(self.today()["tasks"][-1]["status"],"skip")
        self.send(task=key)
        self.assertEqual(self.today()["tasks"][-1]["status"],"done")
        self.assertEqual(self.today(1)["tasks"][-1]["status"],"later")
        self.assertTrue(all(t["status"]=="due" for t in self.today(2)["tasks"]))
        self.store.material_request(save | dict(base=1,content="我能游泳"))
        self.assertNotIn(key, [t["task"] for t in self.today()["tasks"]])
        with self.assertRaises(materials.Conflict):
            self.store.material_request(dict(action="enroll",id=mid,base=1,mode="recall"))
        self.store.material_request(dict(action="delete",kind="sentence",id=mid,base=2))
        self.assertFalse(self.today()["tasks"])

    def test_library_and_selection(self):
        from translatecraft.cache import TranslationResult
        self.store.record(TranslationResult("Hello", "en2zh", 1, "demo", "你好", "你好"))
        request = self.store.material_request
        for kind, origin in (("sentence", "hud"), ("final", "extension")):
            request(dict(action="save", kind=kind, source_text="Hello", content="你好"*100,
                         direction="en2zh", base=0, origin=origin,
                         generated="你好", gear=1, variant="即译"))
        rows = request(dict(action="library", query="HELLO", days=1))["items"]
        self.assertEqual([r["kind"] for r in rows], ["final", "sentence", "history"])
        self.assertEqual(len(rows[0]["content"]), 160)
        self.assertEqual(len(request(dict(action="library", origin="hud"))["items"]), 1)
        detail = request(dict(action="library", kind="final", id=rows[0]["id"]))
        self.assertEqual(detail["items"][0]["content"], "你好"*100)
        sent = []
        server = WorkbenchServer(self.cfg, self.engine, port=0, icon_path=self.root/"icon.ico",
                                 on_selection=sent.append)
        url = server.start()
        self.addCleanup(server.stop)
        ext = "chrome-extension://"+"a"*32

        def offer(origin, **payload):
            headers = {"Content-Type": "application/json", "Origin": origin}
            req = Request(url+"/api/desktop/selection", json.dumps(payload).encode(), headers)
            with urlopen(req, timeout=4) as response:
                return json.load(response)
        with self.assertRaises(HTTPError):
            offer(url, text="Hello")
        with self.assertRaises(HTTPError):
            offer(ext, text="Hello", url="private")
        self.assertTrue(offer(ext, text="Hey")["sent"])
        self.assertEqual(sent, ["Hey"])
        self.assertEqual(request(dict(action="library", query="Hey"))["items"], [])

    def test_workbench_only(self):
        server=WorkbenchServer(self.cfg,self.engine,port=0,icon_path=self.root/"icon.ico")
        url=server.start()
        self.addCleanup(server.stop)
        def post(action,origin):
            headers={"Content-Type":"application/json","Origin":origin}
            with urlopen(Request(url+"/api/learning/"+action,json.dumps(self.data).encode(),headers),timeout=4) as response:
                return json.load(response)
        for action in ("today","attempts"):
            with self.assertRaises(HTTPError) as error:
                post(action,"chrome-extension://"+"a"*32)
            self.assertEqual(error.exception.code,403)
        self.assertTrue(post("attempts",url)["saved"])
        self.assertEqual(post("today",url)["lang"],"en-US")
