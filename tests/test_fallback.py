import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from translatecraft.codex_worker import TurnCancelled, WorkerStreamError
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.fallback import Fallback
from translatecraft.web_server import WorkbenchServer


class BackupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = AppConfig(config_path=self.root / "config.json", glossary_path=self.root / "terms.json",
                             codex_path=str(self.root / "missing.exe"))
        self.engine = TranslationEngine(self.cfg)
        self.addCleanup(self.engine.close)

    def test_local_http_and_mixed_batch(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append((self.path, self.headers["Authorization"], body))
                content = "译文" if len(requests) == 1 else "@@0@@ 甲\n@@1@@ 乙"
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices": [{"message": {"content": content}}]}).encode())

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.cfg.fallback = Fallback(True, f"http://127.0.0.1:{server.server_port}/v1", "demo", "test-key")
        deltas = []
        result = self.engine.translate("Translate this.", on_delta=deltas.append)
        self.assertEqual(result.model, "API · demo")
        self.assertEqual(deltas, ["译文"])
        self.assertTrue(self.engine.translate("Translate this.").cached)
        results = self.engine.translate_batch([{"text": t} for t in ("apple", "First.", "Second.")])
        self.assertEqual([r["model"] for r in results], ["ECDICT", "API · demo", "API · demo"])
        self.assertEqual([r["translation"] for r in results[1:]], ["甲", "乙"])
        self.assertEqual(len(requests), 2)
        path, auth, data = requests[0]
        self.assertEqual((path, auth, data["model"]), ("/v1/chat/completions", "Bearer test-key", "demo"))
        self.assertEqual([m["role"] for m in data["messages"]], ["system", "user"])
        self.assertNotIn("apple", requests[1][2]["messages"][1]["content"])

    def test_disabled_cancelled_success_and_retries(self):
        with patch.object(Fallback, "complete", return_value=("备用", {})) as api:
            with self.assertRaises(FileNotFoundError):
                self.engine.translate("Disabled.")
            self.cfg.fallback = Fallback(True, "https://example.com/v1", "demo")
            with patch.object(self.engine, "_ensure_pool_slot", side_effect=TurnCancelled()):
                with self.assertRaises(TurnCancelled):
                    self.engine.translate("Cancelled.")
            with patch.object(self.engine, "_run_with_recovery", return_value=("正常", {})):
                self.assertEqual(self.engine.translate("Working.").translation, "正常")
            api.assert_not_called()
            with patch.object(self.engine, "_ensure_pool_slot", side_effect=WorkerStreamError("offline")) as codex:
                self.assertEqual(self.engine.translate("Failed.").translation, "备用")
                self.assertEqual(codex.call_count, 2)
            api.assert_called_once()
            self.assertEqual(self.engine.translate("Polish.", gear=2).model, "API · demo")
            self.assertEqual(self.engine.ask("Hello.", "why?")["model"], "API · demo")

    def test_antigravity_priority_limit_and_cancellation(self):
        self.cfg.antigravity_enabled = True
        self.cfg.fallback = Fallback(True, "https://example.com/v1", "demo")
        with patch.object(self.engine, "_ensure_pool_slot", side_effect=WorkerStreamError("usage limit")) as codex, \
                patch("translatecraft.antigravity.translate", return_value=("早安", {})) as agy, \
                patch.object(Fallback, "complete", return_value=("备用", {})) as api:
            result = self.engine.translate("Good morning.")
            self.assertEqual((result.model, result.translation), ("Antigravity CLI", "早安"))
            codex.assert_called_once()
            api.assert_not_called()
            agy.side_effect = TurnCancelled()
            with self.assertRaises(TurnCancelled):
                self.engine.translate("Cancelled.")
            api.assert_not_called()
            agy.side_effect = WorkerStreamError("unavailable")
            self.assertEqual(self.engine.translate("Next.").model, "API · demo")
            api.assert_called_once()

    def test_connection_without_saving(self):
        saved = self.cfg.fallback = Fallback(False, "https://example.com/v1", "saved", "saved-key")
        server = WorkbenchServer(self.cfg, self.engine, port=0, icon_path=self.root / "icon.ico")
        url = server.start()
        self.addCleanup(server.stop)

        def probe(origin=url, **overrides):
            payload = {"fallback_url": saved.url, "fallback_model": "trial", **overrides}
            req = Request(url + "/api/settings/test-fallback", json.dumps(payload).encode(),
                          {"Origin": origin, "Content-Type": "application/json"})
            with urlopen(req, timeout=4) as resp:
                return json.load(resp)

        with patch("translatecraft.fallback.http.client.HTTPSConnection") as transport, \
                patch.object(Fallback, "save") as save:
            conn = transport.return_value
            response = conn.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"choices":[{"message":{"content":"OK"}}]}'
            for kwargs, status in [({"origin": "chrome-extension://" + "a" * 32}, 403),
                                   ({"fallback_model": ""}, 400), ({"fallback_url": "bad"}, 400)]:
                with self.assertRaises(HTTPError) as error:
                    probe(**kwargs)
                self.assertEqual(error.exception.code, status)
            conn.request.assert_not_called()
            result = probe()
            self.assertTrue(result["ok"])
            self.assertEqual(set(result), {"ok", "duration_ms"})
            _, path, body, headers = conn.request.call_args.args
            self.assertEqual(path, "/v1/chat/completions")
            self.assertEqual(json.loads(body)["model"], "trial")
            self.assertEqual(headers["Authorization"], "Bearer saved-key")
            probe(fallback_key="new-key")
            self.assertEqual(conn.request.call_args.args[3]["Authorization"], "Bearer new-key")
            probe(fallback_url="https://other.example/v1")
            self.assertNotIn("Authorization", conn.request.call_args.args[3])
            probe(fallback_clear_key=True)
            self.assertNotIn("Authorization", conn.request.call_args.args[3])
            response.status = 401
            response.read.return_value = b"saved-key"
            with self.assertRaises(HTTPError) as error:
                probe()
            message = json.load(error.exception)["error"]
            self.assertIn("401", message)
            self.assertNotIn("saved-key", message)
            self.assertIs(self.cfg.fallback, saved)
            save.assert_not_called()
            self.assertEqual(self.engine.history(), [])

    @patch("translatecraft.web_server.is_launch_at_startup_enabled", return_value=False)
    def test_failed_settings_save(self, startup):
        server = WorkbenchServer(self.cfg, self.engine, port=0, icon_path=self.root / "icon.ico")
        url = server.start()
        self.addCleanup(server.stop)
        old = self.cfg.update_settings(gear1_model="old")
        req = Request(url + "/api/settings", json.dumps(dict(
            gear1_model="new", fallback_model="demo", auto_copy_gear1=True)).encode(),
            {"Origin": url, "Content-Type": "application/json"})
        with patch.object(Fallback, "path", return_value=self.root / "mock.bin"), \
                patch("translatecraft.fallback._protect", side_effect=lambda data, **kw: data), \
                patch.object(self.engine, "apply_model_settings", wraps=self.engine.apply_model_settings) as apply:
            for target in ("translatecraft.config._publish_json", "translatecraft.fallback.Fallback.save"):
                with patch(target, side_effect=PermissionError("private-detail")), self.assertRaises(HTTPError) as err:
                    urlopen(req, timeout=4)
                self.assertEqual(err.exception.code, 500)
                self.assertNotIn("private-detail", json.load(err.exception)["error"])
                apply.assert_not_called()
                self.assertEqual(json.loads(self.cfg.config_path.read_text(encoding="utf-8")), old)
                self.assertEqual(self.cfg.gear1_model, "old")
                self.assertFalse(self.cfg.auto_copy_gear1)
                self.assertEqual(self.cfg.fallback, Fallback())
                self.assertEqual(AppConfig.load(self.cfg.config_path, db_path=False).fallback, Fallback())
            with urlopen(req, timeout=4) as resp:
                self.assertTrue(json.load(resp)["ok"])
            apply.assert_called_once()
            self.assertEqual(self.cfg.gear1_model, "new")
            self.assertEqual(AppConfig.load(self.cfg.config_path, db_path=False).fallback.model, "demo")

    @patch("translatecraft.web_server.is_launch_at_startup_enabled", return_value=False)
    def test_web_save_preserves_external_config_edits(self, startup):
        self.cfg.update_settings(gear1_model="old")
        server = WorkbenchServer(self.cfg, self.engine, port=0, icon_path=self.root / "icon.ico")
        url = server.start()
        self.addCleanup(server.stop)
        path = self.cfg.config_path
        external = json.loads(path.read_text(encoding="utf-8"))
        external.update(cache_size=512, web_port=19876, gear1_effort="medium")
        path.write_text(json.dumps(external), encoding="utf-8")
        req = Request(url + "/api/settings", b'{"gear1_model":"new"}',
                      {"Origin": url, "Content-Type": "application/json"})
        with urlopen(req, timeout=4) as resp:
            self.assertTrue(json.load(resp)["ok"])
        external["gear1_model"] = "new"
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), external)

    def test_invalid_glossary_keeps_last_snapshot_and_blocks_overwrite(self):
        server = WorkbenchServer(self.cfg, self.engine, port=0, icon_path=self.root / "icon.ico")
        url = server.start() + "/api/glossary"
        self.addCleanup(server.stop)
        original = self.engine.glossary.update({"a": "b"}, [])
        path = self.cfg.glossary_path
        req = Request(url, b'{"terms":{"x":"y"},"do_not_translate":[]}',
                      {"Content-Type": "application/json"})
        for data in (b"{", b"[]", b'{"terms":{"a":null}}', b'{"do_not_translate":[1]}',
                     b'{"terms":["a"]}', b'{"do_not_translate":"abc"}', b"\xff"):
            path.write_bytes(data)
            with urlopen(url, timeout=4) as resp:
                result = json.load(resp)
                self.assertEqual(result["fingerprint"], original.fingerprint)
                self.assertIn("warning", result)
            with self.assertRaises(HTTPError) as err:
                urlopen(req, timeout=4)
            self.assertEqual(err.exception.code, 409)
            self.assertEqual(path.read_bytes(), data)
        path.write_bytes(b'{"terms":{"fixed":"ok"}}')
        with urlopen(url, timeout=4) as resp:
            self.assertEqual(json.load(resp)["terms"], {"fixed": "ok"})
        with urlopen(req, timeout=4) as resp:
            self.assertEqual(json.load(resp)["terms"], {"x": "y"})

    def test_stale_glossary_save_returns_current_terms_without_overwriting(self):
        server = WorkbenchServer(self.cfg, self.engine, port=0, icon_path=self.root / "icon.ico")
        url = server.start() + "/api/glossary"
        self.addCleanup(server.stop)

        def save(snapshot, term):
            payload = dict(snapshot, terms={**snapshot["terms"], term: "translation"})
            req = Request(url, json.dumps(payload).encode(), {"Content-Type": "application/json"})
            with urlopen(req, timeout=4) as resp:
                return json.load(resp)

        with urlopen(url, timeout=4) as resp:
            initial = json.load(resp)
        first = save(initial, "first")
        with self.assertRaises(HTTPError) as err:
            save(initial, "second")
        self.assertEqual(err.exception.code, 409)
        current = json.load(err.exception)["current"]
        self.assertEqual(current, first)
        self.assertEqual(self.engine.glossary.snapshot().terms, first["terms"])
        merged = save(current, "second")
        self.assertEqual(set(merged["terms"]), {"first", "second"})
        # An external replacement with the same mtime must still be detected.
        path = self.cfg.glossary_path
        stamp = path.stat().st_mtime_ns
        path.write_text('{"terms":{"external":"edit"}}', encoding="utf-8")
        os.utime(path, ns=(stamp, stamp))
        with self.assertRaises(HTTPError) as err:
            save(merged, "third")
        self.assertEqual(json.load(err.exception)["current"]["terms"], {"external": "edit"})
        self.assertEqual(json.loads(path.read_text())["terms"], {"external": "edit"})

    def test_settings_roundtrip(self):
        server = WorkbenchServer(self.cfg, self.engine, port=0, icon_path=self.root / "icon.ico")
        url = server.start()
        self.addCleanup(server.stop)

        def settings(body=None, origin=url):
            req = Request(url + "/api/settings", json.dumps(body).encode() if body else None,
                          {"Origin": origin, "Content-Type": "application/json"})
            with urlopen(req, timeout=4) as resp:
                raw = resp.read()
                self.assertNotIn(b"test-key", raw)
                return json.loads(raw)

        payload = dict(fallback_enabled=True, fallback_model="demo", fallback_key="test-key",
                       fallback_url="https://example.com/v1/")
        with patch.object(Fallback, "path", return_value=self.root / "secret.bin"):
            with self.assertRaises(HTTPError):
                settings(payload, "chrome-extension://" + "a" * 32)
            self.assertTrue(settings(payload)["settings"]["fallback_has_key"])
            self.assertTrue(settings()["fallback_has_key"])
            self.assertNotIn("test-key", self.cfg.config_path.read_text(encoding="utf8"))
            settings({"fallback_key": "", "fallback_model": "other"})
            self.assertEqual(AppConfig.load(self.cfg.config_path, db_path=False).fallback.key, "test-key")
            self.assertFalse(settings({"fallback_url": "https://other.example/v1"})["settings"]["fallback_has_key"])
            settings(payload)
            self.assertFalse(settings({"fallback_clear_key": True})["settings"]["fallback_has_key"])

    def test_address_validation(self):
        for address in ("http://example.com/v1", "https://key@example.com", "https://example.com/?key=1"):
            with self.assertRaises(ValueError):
                Fallback().updated({"fallback_url": address})

    def test_provider_errors_never_echo_response_or_key(self):
        self.cfg.fallback = Fallback(True, "https://example.com/v1/chat/completions", "demo", "test-key")
        with patch("translatecraft.fallback.http.client.HTTPSConnection") as transport:
            conn = transport.return_value
            response = conn.getresponse.return_value
            for status, body, expected in [(401, b"test-key", "HTTP 401"),
                                           (200, b'{"choices":[]}', "Chat Completions"),
                                           (200, b"test-key", "Chat Completions")]:
                response.status = status
                response.read.return_value = body
                with self.assertRaises(WorkerStreamError) as caught:
                    self.engine.translate("Provider failure.")
                self.assertIn(expected, str(caught.exception))
                self.assertNotIn("test-key", str(caught.exception))
                self.assertEqual(conn.request.call_args.args[1], "/v1/chat/completions")
            self.assertEqual(self.engine.history(), [])

    def test_incomplete_provider_output_is_not_cached_or_recorded(self):
        from translatecraft.storage import TranslationStore
        self.engine.store = TranslationStore(self.root / "fixture.db")
        self.cfg.fallback = Fallback(True, "https://example.invalid/v1", "demo")
        with patch("translatecraft.fallback.http.client.HTTPSConnection") as transport:
            response = transport.return_value.getresponse.return_value
            response.status = 200
            for reason in ("length", "content_filter", "tool_calls"):
                response.read.return_value = json.dumps({"choices": [{
                    "finish_reason": reason, "message": {"content": "partial fixture"}
                }]}).encode()
                with self.assertRaises(WorkerStreamError) as caught:
                    self.engine.translate("Incomplete response.")
                self.assertIn("未完成", str(caught.exception))
                self.assertNotIn("partial fixture", str(caught.exception))
            self.assertEqual(self.engine.history(), [])
            response.read.return_value = b'{"choices":[{"finish_reason":"stop","message":{"content":"complete"}}]}'
            self.assertEqual(self.engine.translate("Incomplete response.").translation, "complete")
