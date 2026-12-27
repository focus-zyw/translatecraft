from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import sqlite3
from threading import Barrier, Event
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from tools.backup_database import snapshot
from translatecraft import learning, materials, speech_config, study
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.storage import TranslationStore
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
        self.data["task"] = self.lesson_key()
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

    def test_shadow_failure_and_explicit_retry_over_http(self):
        server = WorkbenchServer(self.cfg, self.engine, port=0, icon_path=self.root/"icon.ico")
        origin = server.start()
        self.addCleanup(server.stop)

        def submit(uid):
            body = dict(self.data, mode="shadow", outcome="complete", attempt_id=uid)
            req = Request(origin + "/api/learning/attempts", json.dumps(body).encode(),
                          {"Content-Type": "application/json", "Origin": origin})
            with urlopen(req, timeout=4) as response:
                return json.load(response)

        first, second = "1"*32, "2"*32
        self.assertFalse(submit(first)["duplicate"])
        with closing(sqlite3.connect(self.root / "practice.sqlite3")) as db:
            db.execute("""CREATE TRIGGER fail_shadow BEFORE INSERT ON study_attempts
                          BEGIN SELECT RAISE(ABORT, 'fixture'); END""")
            with self.assertRaises(HTTPError) as failure:
                submit(second)
            self.assertEqual(failure.exception.code, 503)
            self.assertTrue(submit(first)["duplicate"])
            self.assertEqual(learning.summary(self.store)["days"][-1]["attempts"], 1)
            db.execute("DROP TRIGGER fail_shadow")
        self.assertFalse(submit(second)["duplicate"])
        self.assertTrue(submit(second)["duplicate"])
        day = learning.summary(self.store)["days"][-1]
        self.assertEqual((day["attempts"], day["shadow"]), (2, 1))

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

    def lesson_key(self, mode="recall"):
        item = self.store.material_request(dict(action="save", kind="sentence", source_text="Example",
                                                content="示例", direction="en2zh", base=0))["material"]
        self.store.material_request(dict(action="enroll", id=item["id"], base=1, mode=mode))
        return self.today()["tasks"][0]["task"]

    def test_retry_waiting_for_ledger_lock_uses_acceptance_day(self):
        self.data["task"] = self.lesson_key()
        self.send(-1, outcome="started")
        path = self.root / "practice.sqlite3"
        with closing(sqlite3.connect(path)) as db:
            db.execute("""CREATE TRIGGER fail_grade BEFORE INSERT ON study_attempts
                          BEGIN SELECT RAISE(ABORT, 'fixture'); END""")
            with self.assertRaises(sqlite3.IntegrityError):
                self.send(-1)
            db.execute("DROP TRIGGER fail_grade")
        self.engine.close()
        self.engine = TranslationEngine(self.cfg)
        self.addCleanup(self.engine.close)
        self.store = self.engine.store
        self.assertEqual(self.today(-1)["tasks"][0]["attempt_id"], self.data["attempt_id"])

        waiting = Event()
        connect = sqlite3.connect

        def traced(*args, **kwargs):
            db = connect(*args, **kwargs)
            db.set_trace_callback(lambda sql: waiting.set() if sql == "BEGIN IMMEDIATE" else None)
            return db

        with closing(connect(path)) as blocker, ThreadPoolExecutor(1) as pool, \
                patch.object(study, "date", wraps=date) as clock, patch.object(sqlite3, "connect", traced):
            clock.today.return_value = self.day - timedelta(days=1)
            with blocker:
                blocker.execute("BEGIN IMMEDIATE")
                retry = pool.submit(study.exchange, self.store, self.data, write=True)
                self.assertTrue(waiting.wait(2))
                clock.today.return_value = self.day
            result = retry.result(timeout=3)
        self.assertEqual(result["day"], self.day.isoformat())
        self.assertTrue(self.send(1)["duplicate"])
        self.assertEqual(learning.summary(self.store)["lifetime"], 1)

    def test_older_completion_preserves_newer_attempt_across_restart_and_midnight(self):
        key = self.lesson_key()
        old = dict(task=key, attempt_id="1"*32)
        new = dict(task=key, attempt_id="2"*32)
        self.send(-1, **old, outcome="started")
        self.send(-1, **new, outcome="started")
        self.send(-1, **old)
        # Reopen the material store. The ledger already opens a new connection per request.
        self.engine.close()
        self.engine = TranslationEngine(self.cfg)
        self.addCleanup(self.engine.close)
        self.store = self.engine.store
        self.assertEqual(self.today()["tasks"][0]["status"], "started")
        self.assertEqual(self.today()["tasks"][0]["attempt_id"], new["attempt_id"])
        self.assertTrue(self.send(**old)["duplicate"])
        self.assertTrue(self.send(**old, outcome="started")["duplicate"])
        self.send(**new, outcome="retry")
        self.assertTrue(self.send(**new, outcome="retry")["duplicate"])
        self.assertEqual(self.today()["tasks"][0]["status"], "done")
        stats = learning.summary(self.store)
        self.assertEqual(stats["lifetime"], 2)
        self.assertEqual([d["attempts"] for d in stats["days"][-2:]], [1, 1])
        self.assertEqual(stats["days"][-1]["first"], 1)
        self.assertEqual(stats["days"][-1]["passed"], 0)

    def test_newer_completion_leaves_older_attempt_and_preserves_daily_totals(self):
        key = self.lesson_key()
        old = dict(task=key, attempt_id="1"*32)
        new = dict(task=key, attempt_id="2"*32)
        self.send(**old, outcome="started")
        self.send(**new, outcome="started")
        self.send(**old, outcome="started")
        self.assertEqual(self.today()["tasks"][0]["attempt_id"], new["attempt_id"])
        with self.assertRaises(ValueError):
            self.send(**new, lang="en-GB")
        self.send(**new)
        task = self.today()["tasks"][0]
        self.assertEqual((task["status"], task["attempt_id"]), ("started", old["attempt_id"]))
        self.send(**old)
        self.assertEqual(self.today()["tasks"][0]["status"], "done")
        day = learning.summary(self.store)["days"][-1]
        self.assertEqual([day[k] for k in ("total", "attempts", "recall")], [1, 2, 1])

    def test_legacy_pending_table_survives_upgrade_and_resume(self):
        key = self.lesson_key()
        path = self.root / "practice.sqlite3"
        # Recreate the exact pre-upgrade database in the temporary store.
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("DROP TABLE study_open_attempts")
            db.execute("INSERT INTO study_pending VALUES (?,?,?,?,?)",
                       (key, "recall", "en-US", self.day.isoformat(), "started"))
            db.execute("INSERT INTO study_attempts VALUES (?,?,?,?,?,?)",
                       ("e"*32, self.day.isoformat(), "listening", "f"*64, "en-US", "known"))
        task = self.today(1)["tasks"][0]
        self.assertEqual(task["status"], "started")
        self.assertNotIn("attempt_id", task)
        self.send(task=key, outcome="started")
        self.send(task=key)
        self.assertEqual(self.today(1)["tasks"][0]["status"], "later")
        self.assertEqual(learning.summary(self.store)["lifetime"], 2)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(len(db.execute("PRAGMA table_info(study_pending)").fetchall()), 5)

    def test_legacy_skip_of_one_identified_dictation(self):
        key = self.lesson_key("dictation")
        self.send(task=key, mode="dictation", outcome="started")
        study.exchange(self.store, dict(task=key, mode="dictation", lang="en-US", outcome="skip"),
                       write=True)
        with closing(sqlite3.connect(self.root / "practice.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM study_open_attempts").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT status FROM study_pending").fetchone()[0], "skip")

    def test_overlapping_skip_and_concurrent_completion(self):
        key = self.lesson_key()
        old = dict(task=key, attempt_id="1"*32)
        new = dict(task=key, attempt_id="2"*32)
        for fields in (old, new):
            self.send(**fields, outcome="started")
        legacy = dict(task=key, mode="recall", lang="en-US", outcome="skip")
        with self.assertRaises(ValueError):
            study.exchange(self.store, legacy, write=True)
        self.send(**old, outcome="skip")
        self.assertEqual(self.today()["tasks"][0]["attempt_id"], new["attempt_id"])
        with self.assertRaises(ValueError):
            self.send(**new, mode="listening")
        gate = Barrier(2)

        def grade():
            gate.wait(timeout=5)
            return self.send(**new)["duplicate"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(grade) for _ in range(2)]
            self.assertEqual(sorted(f.result() for f in results), [False, True])
        self.assertEqual(self.today()["tasks"][0]["status"], "done")
        self.assertEqual(learning.summary(self.store)["days"][-1]["attempts"], 1)

    def test_restored_branch_does_not_inherit_other_revision_attempts(self):
        first = self.lesson_key()
        mid = self.today()["tasks"][0]["id"]
        self.store.material_request(dict(action="enroll", id=mid, base=1, mode="dictation"))
        self.send(task=first, outcome="started", attempt_id="f"*32)
        backup = self.root / "backup.db"
        snapshot(self.store.db_path, backup)
        edit = dict(action="save", kind="sentence", id=mid, base=1)
        self.store.material_request(dict(edit, content="另一条分支"))
        tasks = {t["mode"]: t["task"] for t in self.today()["tasks"]}
        self.send(task=tasks["recall"])
        pending = dict(task=tasks["dictation"], mode="dictation", attempt_id="d"*32)
        self.send(**pending, outcome="started")

        restored = self.root / "restored.db"
        snapshot(backup, restored)
        with closing(TranslationStore(restored)) as branch:
            self.store = branch
            resumed = self.today()["tasks"][0]
            self.assertEqual((resumed["task"], resumed["attempt_id"]), (first, "f"*32))
            branch.material_request(dict(edit, content="恢复后新版本"))
        with closing(TranslationStore(restored)) as branch:
            self.store = branch
            fresh = self.today()["tasks"]
            self.assertEqual([t["status"] for t in fresh], ["due", "due"])
            self.assertTrue(all(t["current_version"] == 2 and t["task"] != tasks[t["mode"]] for t in fresh))
            with self.assertRaises(materials.Conflict):
                self.send(**pending)
            self.assertTrue(self.send(task=tasks["recall"])["duplicate"])
            self.assertEqual(learning.summary(branch)["lifetime"], 1)
            self.send(task=next(t["task"] for t in fresh if t["mode"] == "recall"), attempt_id="a"*32)
            self.assertEqual(learning.summary(branch)["lifetime"], 2)
        self.store = self.engine.store
        self.assertEqual(self.today()["tasks"][0]["attempt_id"], pending["attempt_id"])

    def test_revised_card_rejects_stale_writes_without_touching_current_attempt(self):
        old = self.lesson_key()
        mid = self.today()["tasks"][0]["id"]
        self.send(task=old, outcome="started")
        self.store.material_request(dict(action="save", kind="sentence", id=mid, base=1, content="新版"))
        fresh = self.today()["tasks"][0]["task"]
        self.assertNotEqual(old, fresh)
        current = dict(task=fresh, attempt_id="c"*32)
        self.send(**current, outcome="started")
        for outcome in ("known", "retry", "skip", "started"):
            with self.assertRaises(materials.Conflict):
                self.send(task=old, outcome=outcome)
        self.assertEqual(self.today()["tasks"][0]["attempt_id"], current["attempt_id"])
        self.assertEqual(learning.summary(self.store)["lifetime"], 0)
        self.send(**current)
        self.assertEqual(learning.summary(self.store)["lifetime"], 1)

    def test_material_change_cannot_interleave_with_grading(self):
        key = self.lesson_key()
        mid = self.today()["tasks"][0]["id"]
        write = study._write

        def before_commit(*args):
            result = write(*args)
            with closing(sqlite3.connect(self.store.db_path, timeout=0)) as other:
                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                    other.execute("DELETE FROM study_lessons WHERE material_id=?", (mid,))
            return result

        with patch.object(study, "_write", side_effect=before_commit):
            self.send(task=key)
        self.store.material_request(dict(action="unenroll", id=mid, mode="recall", base=1))
        self.assertTrue(self.send(task=key)["duplicate"])
        self.assertEqual(learning.summary(self.store)["lifetime"], 1)

    def test_removed_lesson_preserves_only_committed_grades_after_restart(self):
        key = self.lesson_key("dictation")
        mid = self.today()["tasks"][0]["id"]
        grade = dict(task=key, mode="dictation")
        self.send(**grade)
        stale = dict(**grade, attempt_id="c"*32)
        self.send(**stale, outcome="started")
        self.store.material_request(dict(action="unenroll", id=mid, mode="dictation", base=1))
        with self.assertRaises(materials.Conflict):
            self.send(**stale)
        self.assertTrue(self.send(**grade)["duplicate"])
        self.store.material_request(dict(action="delete", kind="sentence", id=mid, base=1))
        self.engine.close()
        self.engine = TranslationEngine(self.cfg)
        self.addCleanup(self.engine.close)
        self.store = self.engine.store
        self.assertTrue(self.send(**grade)["duplicate"])
        with self.assertRaises(materials.Conflict):
            self.send(**stale)
        self.assertFalse(self.today()["tasks"])
        stats = learning.summary(self.store)
        self.assertEqual(stats["lifetime"], 1)
        self.assertEqual(stats["days"][-1]["attempts"], 1)

    def test_reenrollment_preserves_grades_and_rejects_stale_attempts(self):
        for i, mode in enumerate(("dictation", "recall")):
            with self.subTest(mode=mode):
                request = self.store.material_request
                item = request(dict(action="save", kind="sentence", source_text=f"Sample {i}.",
                                    content="例子", base=0))["material"]
                fields = dict(id=item["id"], base=1, mode=mode)

                def card(day=0):
                    return next(t for t in self.today(day)["tasks"] if t["id"] == item["id"])

                request(dict(action="enroll", **fields))
                key = card()["task"]
                old = dict(mode=mode, task=key, attempt_id=str(i+1)*32)
                pending = dict(mode=mode, task=key, attempt_id=str(i+3)*32)
                self.send(**old)
                self.send(**pending, outcome="started")
                request(dict(action="enroll", **fields))
                self.assertEqual(card()["attempt_id"], pending["attempt_id"])
                request(dict(action="unenroll", **fields))
                request(dict(action="enroll", **fields))
                fresh = card()
                self.assertNotEqual(key, fresh["task"])
                self.assertNotIn("attempt_id", fresh)
                self.assertEqual(fresh["status"], "done")
                self.assertEqual(card(1)["status"], "later")
                self.assertTrue(self.send(**old)["duplicate"])
                for outcome in ("started", "skip", "known"):
                    with self.assertRaises(materials.Conflict):
                        self.send(**pending, outcome=outcome)
                with self.assertRaises(ValueError):
                    self.send(**(pending | dict(task=fresh["task"])))
                new = dict(mode=mode, task=fresh["task"], attempt_id=str(i+5)*32)
                self.send(**new, outcome="started")
                self.assertEqual(card()["attempt_id"], new["attempt_id"])
                self.send(**new)
                self.assertTrue(self.send(**new)["duplicate"])
        day = learning.summary(self.store)["days"][-1]
        self.assertEqual([day[k] for k in ("total", "attempts", "dictation", "recall")], [2, 4, 1, 1])

    def test_grade_key_failure_rolls_back_completion_and_preserves_open_attempt(self):
        key = self.lesson_key()
        self.send(task=key, outcome="started")
        path = self.root / "practice.sqlite3"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TRIGGER fail_receipt BEFORE INSERT ON study_grade_keys
                        BEGIN SELECT RAISE(ABORT, 'fixture'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "fixture"):
            self.send(task=key)
        self.assertEqual(self.today()["tasks"][0]["attempt_id"], self.data["attempt_id"])
        self.assertEqual(learning.summary(self.store)["lifetime"], 0)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("DROP TRIGGER fail_receipt")
        self.assertFalse(self.send(task=key)["duplicate"])
        self.assertTrue(self.send(task=key)["duplicate"])
        self.assertEqual(learning.summary(self.store)["lifetime"], 1)

    def test_only_one_client_can_remove_the_displayed_enrollment(self):
        key = self.lesson_key()
        fields = dict(id=self.today()["tasks"][0]["id"], base=1, mode="recall")
        removal = dict(action="unenroll", task=key, **fields)
        gate = Barrier(2)

        def remove(store):
            gate.wait(timeout=5)
            try:
                return store.material_request(removal)["ok"]
            except materials.Conflict:
                return False

        with closing(TranslationStore(self.store.db_path)) as other, ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(remove, [self.store, other]), [True, False])
            other.material_request(dict(action="enroll", **fields))
            fresh = self.today()["tasks"][0]["task"]
            self.assertNotEqual(key, fresh)
            for invalid in (key, None, ""):
                with self.assertRaises(materials.Conflict):
                    self.store.material_request(removal | {"task": invalid})
            self.assertEqual(self.today()["tasks"][0]["task"], fresh)
            self.assertTrue(other.material_request(removal | {"task": fresh})["ok"])

    def test_pre_upgrade_enrollment_and_atomic_reenrollment(self):
        self.lesson_key()
        mid = self.today()["tasks"][0]["id"]
        # Simulate the old two-column lesson table with a pending attempt.
        with closing(sqlite3.connect(self.store.db_path)) as db, db:
            db.execute("DROP TRIGGER identify_study_revision")
            db.execute("DROP TABLE study_revisions")
            db.execute("DROP TRIGGER identify_study_enrollment")
            db.execute("DROP TABLE study_enrollments")
        self.engine.close()
        self.engine = TranslationEngine(self.cfg)
        self.addCleanup(self.engine.close)
        self.store = self.engine.store
        row = self.store.material_request({"action": "lessons"})["items"][0]
        old = hashlib.sha256(f"{mid}/{row['created_at']}/1/recall".encode()).hexdigest()
        self.assertEqual(self.today()["tasks"][0]["task"], old)
        self.send(task=old, outcome="started")
        fields = dict(id=mid, base=1, mode="recall")
        with closing(sqlite3.connect(self.store.db_path)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            materials.exchange(db, dict(action="unenroll", **fields))
            materials.exchange(db, dict(action="enroll", **fields))
            self.assertEqual(db.execute("SELECT count(*) FROM study_enrollments").fetchone()[0], 1)
            db.rollback()
        self.assertEqual(self.today()["tasks"][0]["attempt_id"], self.data["attempt_id"])
        self.store.material_request(dict(action="unenroll", task=old, **fields))
        self.store.material_request(dict(action="enroll", **fields))
        key = self.today()["tasks"][0]["task"]
        self.engine.close()
        self.engine = TranslationEngine(self.cfg)
        self.addCleanup(self.engine.close)
        self.store = self.engine.store
        resumed = self.today()["tasks"][0]
        self.assertEqual((resumed["task"], resumed["status"]), (key, "due"))
        with self.assertRaises(materials.Conflict):
            self.send(task=old)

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
        self.data["task"] = self.lesson_key()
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
