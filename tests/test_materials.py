import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from translatecraft.cache import TranslationResult
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.materials import Conflict
from translatecraft.storage import TranslationStore
from translatecraft.web_server import WorkbenchServer


NEW = dict(action="save", source_text="重复请求", direction="zh2en", generated="Repeat requests",
           model="local", gear=2, variant="2 · Polite", content="Retry the request.", base=0)


class MaterialTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "personal.sqlite3"
        self.store = TranslationStore(self.path)
        self.addCleanup(self.store.close)
        self.send = self.store.material_request

    def test_verify_save_checks_original_revision_even_after_version_advance(self):
        first = self.send(dict(NEW, editor_view=True))["material"]
        base = dict(id=first["id"], base=1, base_token=first["revision_token"])
        second = self.send(dict(base, action="save", content="Second"))["material"]
        self.assertNotEqual(first["revision_token"], second["revision_token"])
        self.assertEqual(self.send(dict(base, action="get"))["material"], second)
        with self.assertRaises(Conflict):
            self.send(dict(base, action="get", base_token=second["revision_token"]))
        with self.assertRaises(Conflict):
            self.send(dict(base, action="delete", base=2, base_token=""))
        # Older clients omit the identity and retain numeric optimistic locking.
        third = self.send(dict(id=first["id"], action="restore", base=2, version=1))["material"]
        self.assertEqual(third["versions"][1:], second["versions"])

    def test_editor_index_and_selected_revision_match_full_archive(self):
        first = self.send(dict(NEW, editor_view=True))["material"]
        mid = first["id"]
        for v in range(1, 5):
            result = self.send(dict(action="save", id=mid, base=v, content=str(v), editor_view=True))
            self.assertEqual(len(result["material"]["versions"]), 1)
        compact = self.send(dict(action="restore", id=mid, base=5, version=1, editor_view=True))["material"]
        full = self.send(dict(action="get", id=mid))["material"]
        self.assertNotIn("version_index", full)
        self.assertEqual(compact["versions"], full["versions"][:1])
        self.assertEqual(len(compact["version_index"]), 6)
        for label, row in zip(compact["version_index"], full["versions"]):
            self.assertEqual(label, {k: row[k] for k in ("version", "created_at", "variant", "restored_from")})
            request = dict(action="revision", id=mid, version=label["version"])
            self.assertEqual(self.send(request), {"revision": row})
        for invalid in (dict(version=7), dict(kind="word"), dict(id=mid + 1)):
            with self.assertRaises(ValueError):
                self.send(request | invalid)
        self.assertEqual(self.send(dict(action="get", id=mid))["material"], full)

    def test_editor_search_returns_only_newest_owned_match(self):
        mid = self.send(NEW)["material"]["id"]
        self.send(dict(NEW, source_text="Other", content="old needle"))
        for base, content in enumerate(("old needle", "newer NEEDLE", "latest"), 1):
            self.send(dict(action="save", id=mid, base=base, content=content))
        get = dict(action="get", editor_view=True, id=mid)
        result = self.send(dict(get, query=" Needle "))
        self.assertEqual([r["version"] for r in result["material"]["versions"]], [4])
        self.assertEqual(result["match"], self.send(dict(action="revision", id=mid, version=3))["revision"])
        for query in ("latest", NEW["source_text"], NEW["generated"], "absent"):
            self.assertIsNone(self.send(dict(get, query=query))["match"])
        word = self.send(dict(action="save", kind="sentence", source_text="A sentence.", base=0,
                              notes="Écho 例子", context="Before"))["material"]
        key = dict(kind="sentence", id=word["id"])
        self.send(dict(key, action="save", base=1, notes="", context="After"))
        for query in ("écho 例子", "before"):
            self.assertEqual(self.send(dict(key, action="get", editor_view=True, query=query))["match"],
                             word["versions"][0])

    def test_revision_history_is_independent(self):
        result = TranslationResult("重复请求", "zh2en", 2, "local", "raw", "Repeat requests")
        self.store.record(result)
        self.store.put_cached("fp", result)
        first = self.send(NEW)["material"]
        mid = first["id"]
        self.assertTrue(self.send(dict(NEW, base=1))["unchanged"])
        self.send(dict(action="save", id=mid, base=1, content="Please retry."))
        self.assertEqual(self.store.list_records()[0]["translation"], result.translation)
        self.assertEqual(self.store.get_cached("重复请求", 2, "zh2en", "fp").translation, result.translation)
        self.store.clear_records(keep_starred=False)
        self.assertFalse(self.store.list_records())
        other = TranslationStore(self.path)
        self.addCleanup(other.close)
        for query in ("重复", "PLEASE", "Retry the", "Repeat"):
            self.assertEqual(other.material_request(dict(action="search", query=query))["items"][0]["id"], mid)
        restored = other.material_request(dict(action="restore", id=mid, version=1, base=2))["material"]
        self.assertEqual([v["content"] for v in restored["versions"]], [NEW["content"], "Please retry.", NEW["content"]])
        self.assertEqual(restored["versions"][0]["restored_from"], 1)
        self.assertEqual(restored["versions"][0]["variant"], NEW["variant"])
        with self.assertRaises(Conflict):
            self.send(dict(action="save", id=mid, base=2, content="stale"))
        self.send(dict(action="delete", id=mid, base=3))
        self.assertIsNone(self.send(dict(action="get", id=mid))["material"])
        with self.assertRaises(Conflict):
            self.send(dict(action="save", id=mid, base=3, content="stale"))

    def test_invalid_and_conflicting_writes(self):
        for overrides in [dict(direction="auto"), dict(content=" "), dict(base=False), dict(gear=3), dict(generated=None)]:
            with self.assertRaises(ValueError):
                self.send(dict(NEW, **overrides))
        self.assertFalse(self.send(dict(action="search"))["items"])
        item = self.send(NEW)["material"]
        with self.assertRaises(Conflict):
            self.send(dict(NEW, content="different"))
        with self.assertRaises(ValueError):
            self.send(dict(action="restore", id=item["id"], version=4, base=1))
        self.assertEqual(self.send(dict(action="get", id=item["id"]))["material"], item)
        other = self.send(dict(NEW, direction="en2zh"))["material"]
        self.assertNotEqual(item["id"], other["id"])

    def test_search_paging(self):
        for i in range(22):
            self.send(dict(NEW, source_text=f"请求 {i}%"))
        page = self.send(dict(action="search", query="%"))
        self.assertTrue(page["has_more"])
        rest = self.send(dict(action="search", offset=20))
        self.assertEqual(len(rest["items"]), 2)
        self.assertFalse(rest["has_more"])
        self.assertFalse(self.send(dict(action="search", query="_"))["items"])

    def test_learning_materials_share_versions_and_keep_kinds_separate(self):
        props = dict(action="save", source_text="  retry  ", base=0, context="Please retry the request.",
                     content="重试", notes="网络请求", us="riːtraɪ", uk="riːtraɪ")
        entries = {}
        for kind in ("word", "sentence", "expression"):
            data = dict(props, kind=kind)
            entry = self.send(data)["material"]
            entries[kind] = entry["id"]
            self.assertEqual(entry["source_text"], "retry")
            self.assertTrue(self.send(dict(data, base=1))["unchanged"])
            self.assertEqual(entry["versions"][0]["us"], props["us"] if kind == "word" else "")
            self.assertEqual(len(self.send(dict(action="search", kind=kind, query="网络"))["items"]), 1)
        self.assertEqual(len(set(entries.values())), 3)
        self.assertFalse(self.send({"action": "search"})["items"])
        key = dict(kind="word", id=entries["word"])
        self.send(dict(key, action="save", base=1, notes="第二次修改", content="重新尝试"))
        with self.assertRaises(Conflict):
            self.send(dict(key, action="save", base=1, content="过期"))
        self.store.clear_records(keep_starred=False)
        other = TranslationStore(self.path)
        self.addCleanup(other.close)
        restored = other.material_request(dict(key, action="restore", base=2, version=1))["material"]
        for field in ("context", "content", "notes", "us", "uk"):
            self.assertEqual(restored["versions"][0][field], props[field])
        self.assertEqual(restored["versions"][0]["restored_from"], 1)
        for query in ("REQUEST", "重试", "第二次修改", "riːtraɪ"):
            self.assertEqual(len(self.send(dict(action="search", kind="word", query=query))["items"]), 1)
        self.assertIsNone(self.send(dict(action="get", kind="expression", id=entries["word"]))["material"])
        self.send(dict(key, action="delete", base=3))
        self.assertFalse(self.send(dict(action="search", kind="word"))["items"])
        self.assertEqual(len(self.send(dict(action="search", kind="sentence"))["items"]), 1)

    def test_book_validation(self):
        for override in (dict(kind="other"), dict(source_text=" "), dict(source_text="中文"),
                         dict(notes="a" * 10001), dict(us=42), dict(direction="zh2en")):
            data = dict(action="save", source_text="hello", kind="word", base=0)
            with self.assertRaises(ValueError):
                self.send({**data, **override})

    def test_upgrade_legacy_books_and_distinct_topics(self):
        path = self.path.parent / "legacy.db"
        db = sqlite3.connect(path)
        db.executescript("""
            CREATE TABLE personal_materials (
                id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, source_text TEXT NOT NULL,
                direction TEXT NOT NULL, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
                current_version INTEGER NOT NULL DEFAULT 0, UNIQUE(kind,source_text,direction));
            INSERT INTO personal_materials VALUES(7,'word','retry','en2zh',1,1,1);
            CREATE TABLE material_versions (
                material_id INTEGER REFERENCES personal_materials(id) ON DELETE CASCADE,
                version INTEGER, content TEXT, generated TEXT, model TEXT, gear INTEGER,
                variant TEXT, restored_from INTEGER, created_at INTEGER, PRIMARY KEY(material_id,version));
            INSERT INTO material_versions VALUES(7,1,'重试','','',0,'生词',NULL,1);
        """)
        db.close()
        store = TranslationStore(path)
        self.addCleanup(store.close)
        send = store.material_request
        legacy = send(dict(action="get", kind="word", id=7))["material"]
        self.assertEqual(legacy["versions"][0]["content"], "重试")
        self.assertEqual(legacy["topic"], "")
        for kind in ("grammar", "mistake"):
            common = dict(kind=kind, source_text="She go to school.", action="save", base=0,
                          context="主谓一致", notes="保留笔记", content="She goes to school.")
            a = send(dict(common, topic="第一处"))["material"]
            b = send(dict(common, topic="第二处"))["material"]
            self.assertNotEqual(a["id"], b["id"])
            self.assertGreater(a["id"], 7)
            self.assertEqual(len(send(dict(kind=kind, action="search", query="第二处"))["items"]), 1)
            with self.assertRaises(Conflict):
                send(dict(common, topic="第一处"))
            enriched = send(dict(common, id=a["id"], base=1, generated="中文讲解", model="test"))["material"]
            self.assertEqual(enriched["versions"][0]["notes"], "保留笔记")
            restored = send(dict(kind=kind, action="restore", id=a["id"], base=2, version=1))["material"]
            self.assertEqual(restored["versions"][0]["generated"], "")
            self.assertEqual(restored["versions"][1]["generated"], "中文讲解")
            self.assertEqual(len(send(dict(kind=kind, action="search", query="中文讲解"))["items"]), 1)
        send(dict(action="delete", id=7, base=1, kind="word"))
        with closing(sqlite3.connect(path)) as check:
            self.assertFalse(check.execute("SELECT * FROM material_versions WHERE material_id=7").fetchall())
            self.assertFalse(check.execute("PRAGMA foreign_key_check").fetchall())

    def test_material_save_byte_limits_and_atomic_rejection(self):
        from http.client import HTTPConnection
        from urllib.parse import urlsplit

        cfg = AppConfig(glossary_path=self.path.parent / "glossary.json", db_path=self.path)
        engine = TranslationEngine(cfg)
        self.addCleanup(engine.close)
        server = WorkbenchServer(cfg, engine, port=0, icon_path=self.path.parent / "tc.ico")
        origin = server.start()
        self.addCleanup(server.stop)

        def post(data, expected, size=None):
            body = json.dumps(data, ensure_ascii=False).encode()
            headers = {"Origin": origin, "Content-Type": "application/json"}
            if size and size > 2_000_000:
                # A rejected Content-Length must not trigger a read of the body.
                headers["Content-Length"] = str(size)
                body = b""
            elif size:
                body = body.ljust(size)
            with closing(HTTPConnection(urlsplit(origin).netloc, timeout=5)) as conn:
                conn.request("POST", "/api/materials", body, headers)
                response = conn.getresponse()
                result = json.loads(response.read())
                self.assertEqual(response.status, expected, result.get("error"))
                return result

        large = dict(NEW, generated="译" * 100000, content="改" * 100000)
        saved = post(large, 200, 2_000_000)["material"]
        key = dict(id=saved["id"], base=1)
        rejected = post(dict(key, action="save", content="draft"), 413, 2_000_001)
        self.assertIn("2000000", rejected["error"])
        post(dict(key, action="delete"), 413, 512001)
        post(dict(key, action="save", content="改" * 100001), 400)
        self.assertEqual(post(dict(key, action="get"), 200, 512000)["material"], saved)
        study = dict(action="save", kind="grammar", base=0, source_text="This is a test.",
                     content="语" * 90000, generated="文" * 90000, notes="注" * 10000)
        first = post(study, 200)["material"]
        edited = post(dict(action="save", kind="grammar", id=first["id"], base=1, notes="修改"), 200)
        versions = edited["material"]["versions"]
        self.assertEqual([v["notes"] for v in versions], ["修改", study["notes"]])
        self.assertTrue(all(v["generated"] == study["generated"] for v in versions))

    def test_api_origin_and_temp_mode(self):
        cfg = AppConfig(glossary_path=self.path.parent / "glossary.json", web_port=0)
        engine = TranslationEngine(cfg)
        self.addCleanup(engine.close)
        server = WorkbenchServer(cfg, engine, port=0, icon_path=self.path.parent / "tc.ico")
        origin = server.start()
        self.addCleanup(server.stop)
        for sender, code in [(origin, 503), ("https://example.org", 403)]:
            req = Request(origin + "/api/materials", data=json.dumps(NEW).encode(),
                          headers={"Origin": sender, "Content-Type": "application/json"})
            with self.assertRaises(HTTPError) as ctx:
                urlopen(req, timeout=4)
            self.assertEqual(ctx.exception.code, code)

    def test_daily_grades_require_the_serving_instance_on_the_strict_route(self):
        cfg = AppConfig(config_path=self.path.parent / "config.json",
                        glossary_path=self.path.parent / "glossary.json", db_path=self.path)
        engine = TranslationEngine(cfg)
        self.addCleanup(engine.close)
        server = WorkbenchServer(cfg, engine, port=0, icon_path=self.path.parent / "tc.ico")
        origin = server.start()
        self.addCleanup(server.stop)

        def post(body, suffix="", expected=200):
            req = Request(origin + "/api/materials" + suffix, data=json.dumps(body).encode(),
                          headers={"Origin": origin, "Content-Type": "application/json"})
            try:
                with urlopen(req, timeout=4) as response:
                    self.assertEqual(response.status, expected)
                    return json.load(response)
            except HTTPError as exc:
                exc.close()
                self.assertEqual(exc.code, expected)

        for word in ("first", "second"):
            self.send(dict(action="save", kind="word", base=0, source_text=word, content="测试"))
        queue = post(dict(action="daily"))
        generation = queue["generation"]
        grade = dict(action="rate", id=queue["card"]["id"], base=1, attempts=0, rating="good")
        post(grade, "/rate", 409)
        for invalid in (None, "", "stale", [generation]):
            post(dict(grade, generation=invalid), "/rate", 409)
        post(dict(grade, generation="stale"), expected=409)
        post(dict(grade, generation=generation, action="delete", kind="word"), "/rate", 400)
        self.assertEqual(post(dict(action="daily"))["card"], queue["card"])
        current = dict(grade, generation=generation)
        result = post(current, "/rate")
        self.assertEqual((result["generation"], result["reviewed"]), (generation, 1))
        post(current, "/rate", 409)
        # Existing desktop clients still use the unversioned operation.
        self.assertEqual(post(dict(grade, id=result["card"]["id"]))["reviewed"], 2)

    def test_strict_editor_requires_existing_material_and_exact_revision(self):
        cfg = AppConfig(config_path=self.path.parent / "config.json",
                        glossary_path=self.path.parent / "glossary.json", db_path=self.path)
        engine = TranslationEngine(cfg)
        self.addCleanup(engine.close)
        server = WorkbenchServer(cfg, engine, port=0, icon_path=self.path.parent / "tc.ico")
        origin = server.start()
        self.addCleanup(server.stop)

        def post(data, expected=200, *, suffix="/edit"):
            req = Request(origin + "/api/materials" + suffix, data=json.dumps(data).encode(),
                          headers={"Origin": origin, "Content-Type": "application/json"})
            try:
                with urlopen(req, timeout=4) as reply:
                    self.assertEqual(reply.status, expected)
                    return json.load(reply)
            except HTTPError as error:
                error.close()
                self.assertEqual(error.code, expected)

        initial = post(dict(NEW, editor_view=True), suffix="")
        saved = initial["material"]
        detail = post(dict(action="get", kind="final", id=saved["id"]))
        self.assertEqual(detail["material"], {key: value for key, value in saved.items() if key != "version_index"})
        self.assertEqual(detail["generation"], initial["generation"])
        search = post(dict(action="search", kind="final"), suffix="")
        row, = search["items"]
        self.assertEqual((row["id"], row["current_version"], row["revision_token"]),
                         (saved["id"], saved["current_version"], saved["revision_token"]))
        self.assertEqual(search["generation"], initial["generation"])
        web_editor = post(dict(action="get", kind="final", id=row["id"], editor_view=True,
                               generation=search["generation"], base=row["current_version"],
                               base_token=row["revision_token"]))
        self.assertEqual(web_editor, initial)
        self.assertNotIn("generation", post(dict(action="get", kind="final", id=saved["id"]), suffix=""))
        saved = detail["material"]
        removal = dict(action="delete", kind="final", id=saved["id"], base=1,
                       base_token=saved["revision_token"], generation=detail["generation"])
        for key in ("id", "kind", "base_token", "generation", "base"):
            post({k: v for k, v in removal.items() if k != key}, 400)
        post(dict(removal, action="save", id=None, base=0), 400)
        post(dict(removal, base_token=""), 409)
        post(dict(removal, generation="stale"), 409)
        self.assertEqual(post(dict(removal, action="get"))["material"], saved)
        revision = dict(removal, action="revision", version=1)
        self.assertEqual(post(revision)["revision"], saved["versions"][0])
        post({key: value for key, value in revision.items() if key != "generation"}, 400)
        post(dict(revision, base_token=""), 409)
        post(dict(revision, generation="stale"), 409)
        new = post(dict(removal, action="save", content="Second revision"))["material"]
        # A known old base may export newer history on the same record.
        self.assertEqual(post(dict(removal, action="get"))["material"], new)
        post(dict(revision, version=2), 409)
        removal.update(base=2, base_token=new["revision_token"])
        self.assertTrue(post(removal)["deleted"])
        self.assertIsNone(post(dict(removal, action="get"))["material"])

    def test_strict_enrollment_requires_current_material_identity(self):
        cfg = AppConfig(config_path=self.path.parent / "config.json",
                        glossary_path=self.path.parent / "glossary.json", db_path=self.path)
        engine = TranslationEngine(cfg)
        self.addCleanup(engine.close)
        server = WorkbenchServer(cfg, engine, port=0, icon_path=self.path.parent / "tc.ico")
        origin = server.start()
        self.addCleanup(server.stop)

        def post(path, data, expected=200):
            req = Request(origin + "/api/materials" + path, data=json.dumps(data).encode(),
                          headers={"Origin": origin, "Content-Type": "application/json"})
            try:
                with urlopen(req, timeout=4) as reply:
                    self.assertEqual(reply.status, expected)
                    return json.load(reply)
            except HTTPError as error:
                error.close()
                self.assertEqual(error.code, expected)

        material = self.send(dict(action="save", kind="word", base=0, source_text="original", content="释义"))["material"]
        address = dict(kind="word", id=material["id"])
        detail = post("/edit", dict(address, action="get"))
        preview = post("", dict(address, action="library"))
        row = preview["items"][0]
        self.assertEqual(row["revision_token"], material["revision_token"])
        self.assertNotIn("versions", row)
        self.assertEqual(preview["generation"], detail["generation"])
        listing = post("", {"action": "library", "kind": "word"})
        self.assertNotIn("generation", listing)
        self.assertNotIn("revision_token", listing["items"][0])
        current = dict(address, action="enroll", base=row["current_version"], base_token=row["revision_token"],
                       generation=preview["generation"], mode="dictation")
        for missing in ("generation", "base_token"):
            post("/enroll", {key: value for key, value in current.items() if key != missing}, 400)
        post("/enroll", dict(current, action="unenroll"), 400)
        for mismatch in (dict(generation="old"), dict(base_token=""), dict(kind="sentence")):
            post("/enroll", current | mismatch, 409)
        edited = self.send(dict(address, action="save", base=1, content="新释义"))["material"]
        post("/enroll", current, 409)
        self.assertEqual(self.send(dict(action="lessons"))["items"], [])
        for mode in ("dictation", "recall"):
            request = dict(current, base=2, base_token=edited["revision_token"], mode=mode)
            self.assertEqual(post("/enroll", request), {"ok": True, "generation": detail["generation"]})
        self.assertEqual({row["mode"] for row in self.send(dict(action="lessons"))["items"]}, {"dictation", "recall"})

    def test_partial_word_save_preserves_review_fields(self):
        cfg = AppConfig(glossary_path=self.path.parent / "glossary.json", db_path=self.path, web_port=0)
        engine = TranslationEngine(cfg)
        self.addCleanup(engine.close)
        server = WorkbenchServer(cfg, engine, port=0, icon_path=self.path.parent / "tc.ico")
        origin = server.start()
        self.addCleanup(server.stop)

        def post(**body):
            req = Request(origin + "/api/materials", data=json.dumps(body).encode(),
                          headers={"Origin": origin, "Content-Type": "application/json"})
            with urlopen(req, timeout=4) as response:
                return json.load(response)

        word = post(action="save", kind="word", base=0, source_text="retry", content="重试",
                    notes="网络请求", context="Please retry.", us="riːtraɪ", uk="riːtraɪ")["material"]
        key = dict(action="save", kind="word", id=word["id"])
        post(**key, base=1, notes="再次尝试")
        card = post(action="daily")["card"]
        self.assertEqual((card["content"], card["context"], card["us"], card["uk"], card["notes"]),
                         ("重试", "Please retry.", "riːtraɪ", "riːtraɪ", "再次尝试"))
        self.assertTrue(post(**key, base=2, notes="再次尝试")["unchanged"])
        post(**key, base=2, notes="", content="")
        card = post(action="daily")["card"]
        self.assertEqual((card["notes"], card["content"]), ("", ""))

    def test_favorite_review_rejects_stale_window_even_after_identical_restart(self):
        cfg = AppConfig(glossary_path=self.path.parent / "glossary.json", db_path=self.path, web_port=0)
        engine = TranslationEngine(cfg)
        self.addCleanup(engine.close)
        server = WorkbenchServer(cfg, engine, port=0, icon_path=self.path.parent / "tc.ico")
        origin = server.start()
        self.addCleanup(server.stop)

        def review(**body):
            req = Request(origin + "/api/review", data=json.dumps(body).encode() if body else None,
                          headers={"Origin": origin, "Content-Type": "application/json"})
            with urlopen(req, timeout=4) as response:
                return json.load(response)

        key = self.store.record(TranslationResult("sample", "en2zh", 1, "demo", "", "例"))
        self.store.set_starred(key, True)
        pending = [dict(id=key, grade="pending")]
        review(cards=pending)
        first, second = review(), review()
        done = review(cards=[dict(id=key, grade="known")], base=first.get("revision"))
        restart = review(cards=pending, base=done.get("revision"))
        with self.assertRaises(HTTPError) as conflict:
            review(cards=[dict(id=key, grade="retry")], base=second.get("revision"))
        self.assertEqual(conflict.exception.code, 409)
        latest = review()
        self.assertEqual(latest["revision"], restart["revision"])
        self.assertEqual(latest["cards"][0]["grade"], "pending")
        self.assertEqual(list(self.store.learning_counts()[0].values()), [(1, 0)])

    def test_favorite_first_grade_and_repractice_use_persisted_pending_rounds(self):
        key = self.store.record(TranslationResult("example", "en2zh", 1, "demo", "", "例"))
        self.store.set_starred(key, True)
        revision, cards = self.store.review_snapshot()
        self.assertFalse(cards)
        for grade in ("pending", "retry", "pending", "known"):
            revision = self.store.save_review([dict(id=key, grade=grade)], base=revision)
        self.assertEqual(self.store.review_snapshot(), (revision, []))
        self.assertEqual(list(self.store.learning_counts()[0].values()), [(1, 1)])
