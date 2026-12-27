"""Cross-client material capture never grants the extension library read access."""
from concurrent.futures import ThreadPoolExecutor
import gc
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from translatecraft.cache import TranslationResult
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.hud_ui import GhostHudApp
from translatecraft.storage import TranslationStore
from translatecraft.web_server import WorkbenchServer


EXT = "chrome-extension://" + "a" * 32


class CollectionTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.config = AppConfig(glossary_path=root / "glossary.json", db_path=root / "test.db", web_port=0)
        self.engine = TranslationEngine(self.config)
        self.addCleanup(self.engine.close)
        self.store = self.engine.store
        self.server = WorkbenchServer(self.config, self.engine, port=0, icon_path=root / "tc.ico")
        self.url = self.server.start()
        self.addCleanup(self.server.stop)

    def post(self, data, *, origin=EXT, path="/api/materials/collect", status=200):
        headers = {"Content-Type": "application/json"}
        if origin:
            headers["Origin"] = origin
        request = Request(self.url + path, data=json.dumps(data).encode(), headers=headers)
        try:
            response = urlopen(request, timeout=6)
        except HTTPError as e:
            response = e
        with response:
            self.assertEqual(response.status, status)
            return json.load(response)

    def test_capture_permissions_and_duplicate(self):
        data = dict(kind="word", english="focus")
        for origin in (None, self.url, "https://example.org"):
            self.post(data, origin=origin, status=403)
        self.post({"action": "search"}, path="/api/materials", status=403)
        for invalid in [dict(data, notes="x"), dict(data, action="delete"), dict(data, kind="final"),
                        dict(data, english="many words"), dict(data, english="没有英文"),
                        dict(data, url="https://example.org")]:
            self.post(invalid, status=400)
        self.assertEqual(self.post(data), {"saved": True})
        key = dict(kind="word", source_text="focus", action="get")
        original = self.store.material_request(key)["material"]
        self.assertTrue(original["versions"][0]["us"])
        self.assertEqual(original["origins"], ["extension"])
        self.store.material_request(dict(key, action="save", base=1, content="个人释义", notes="个人笔记"))
        self.assertFalse(self.store.collect_material(data, "hud"))
        self.assertEqual(self.post(dict(data, chinese="不会覆盖")), {"saved": True})
        item = self.store.material_request(key)["material"]
        self.assertEqual(item["current_version"], 2)
        self.assertEqual(item["versions"][0]["notes"], "个人笔记")
        self.assertEqual(item["versions"][0]["content"], "个人释义")
        self.assertCountEqual(item["origins"], ["web", "extension", "hud"])
        self.assertFalse(self.store.list_records())

    def test_desktop_capture_preserves_existing_versions_and_adds_origin(self):
        def desktop(**data):
            return self.post(data, origin=self.url, path="/api/materials")

        key = dict(kind="word", source_text="focus")
        data = dict(key, action="capture", origin="hud", content="集中", us="fixture")
        self.assertEqual(desktop(**data), {"created": True})
        first = desktop(action="get", **key)["material"]
        self.assertEqual(first["versions"][0]["us"], "fixture")
        self.assertEqual(first["origins"], ["hud"])
        duplicate = dict(data, origin="extension", content="duplicate", us="")
        for _ in range(2):
            self.assertEqual(desktop(**duplicate), {"created": False})
        current = desktop(action="get", **key)["material"]
        self.assertEqual(current, dict(first, origins=["extension", "hud"]))
        for invalid in (dict(data, id=first["id"]), dict(data, kind="final")):
            self.post(invalid, origin=self.url, path="/api/materials", status=400)
        self.assertEqual(desktop(action="get", **key)["material"], current)

    def test_concurrent_insert(self):
        other = TranslationStore(self.config.db_path)
        self.addCleanup(other.close)
        data = dict(kind="expression", english="regain  focus")
        with ThreadPoolExecutor(2) as pool:
            results = [pool.submit(store.collect_material, data, channel)
                       for store, channel in [(other, "hud"), (self.store, "extension")]]
            self.assertEqual(sum(f.result() for f in results), 1)
        item = self.store.material_request(dict(action="get", kind="expression", source_text="regain focus"))["material"]
        self.assertCountEqual(item["origins"], ["extension", "hud"])
        self.assertEqual(item["current_version"], 1)

    def test_hud_collect_selected_version(self):
        self.addCleanup(gc.collect)
        hud = GhostHudApp(config=self.config, engine=self.engine, on_open_materials=lambda: None)
        self.addCleanup(hud._quit_immediately)
        hud._current_source = "请重试。"
        hud._current_gear = 2
        result = TranslationResult(source_text=hud._current_source, direction="zh2en", gear=2,
                                   raw_output="", model="fixture", translation="Try again.",
                                   variants=({"index": "1", "label": "A", "text": "Try again."},
                                             {"index": "2", "label": "B", "text": "Please retry."}))
        hud._render_result(result)
        hud._toggle_collect()
        hud._cycle_collect_version()
        self.assertEqual(hud._collection_pair(), ("Please retry.", "请重试。"))
        hud._collect("sentence")
        deadline = time.monotonic() + 6
        while hud._collecting and time.monotonic() < deadline:
            hud._handle_queue_event(*hud._ui_queue.get(timeout=6))
        self.assertFalse(hud._collecting)
        item = self.store.material_request(dict(action="get", kind="sentence", source_text="Please retry."))["material"]
        self.assertEqual(item["versions"][0]["content"], "请重试。")
        self.assertEqual(item["origins"], ["hud"])
        hud._source_expanded = True
        hud.source_text.insert("1.0", "You can retry the request.")
        hud.source_text.tag_add("sel", "1.8", "1.13")
        self.assertEqual(hud._collection_pair(), ("retry", ""))