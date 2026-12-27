from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from translatecraft.codex_worker import CodexWorker, TurnCancelled, WorkerStreamError
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.prompts import TUTOR_GEAR
from translatecraft.web_server import _WorkbenchHandler


class WorkerRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.factory = Mock()
        self.engine = TranslationEngine(
            AppConfig(glossary_path=self.root / "glossary.json"), worker_factory=self.factory
        )
        self.addCleanup(self.engine.close)

    def worker(self):
        worker = CodexWorker("unused", "test", "", 1, self.root)
        worker.warmup = Mock()
        worker.is_alive = lambda: not worker.closed
        worker.warmed = True
        return worker

    def test_oversize_translation_rejected_before_reading(self):
        handler = object.__new__(_WorkbenchHandler)
        handler.rfile = Mock()
        handler._send_json = Mock()
        for size in (512001, 2**40):
            handler.headers = {"Content-Length": str(size)}
            handler._handle_translate_stream()
            self.assertEqual(handler._send_json.call_args.kwargs["status"], 413)
            self.assertIn("512000", handler._send_json.call_args.args[0]["error"])
            self.assertTrue(handler.close_connection)
        handler.rfile.read.assert_not_called()
        handler.headers = {"Content-Length": "2"}
        handler.rfile.read.return_value = b"{}"
        handler._handle_translate_stream()
        self.assertEqual(handler._send_json.call_args.kwargs["status"], 400)
        self.assertIn("不能为空", handler._send_json.call_args.args[0]["error"])

    def test_cancel_waiting_for_busy_session(self):
        worker = self.worker()
        with ThreadPoolExecutor(1) as pool, worker.lock:
            future = pool.submit(worker.send_turn, "queued", is_cancelled=lambda: True)
            with self.assertRaises(TurnCancelled):
                future.result(timeout=2)
        self.assertFalse(worker.closed)
        self.assertEqual(worker.user_turns, 0)

    def test_only_background_pool_sends_model_preflight(self):
        for gear in (1, 2, TUTOR_GEAR):
            with self.subTest(gear=gear):
                worker = CodexWorker("unused", "test", "", gear, self.root)
                worker._start = Mock()
                worker._send = Mock()
                worker._request = Mock(side_effect=[{}, {"config": {}}, {"thread": {"id": "thread"}}])
                worker._run_turn = Mock(return_value=("准备好了", {}))
                worker.warmup("")
                self.assertTrue(worker.warmed)
                self.assertEqual(worker._run_turn.call_count, int(gear == 1))
                self.assertEqual(worker.user_turns, 0)

    def test_idle_stream_detects_disconnected_browser(self):
        idle = patch("translatecraft.web_server.select.select", return_value=([], [], []))
        idle.start()
        self.addCleanup(idle.stop)
        handler = Mock()
        with patch("translatecraft.web_server.time.monotonic", side_effect=[0, 0.2, 1, 1, 1.5, 2]):
            _, disconnected = _WorkbenchHandler._open_ndjson_stream(handler)
            self.assertFalse(disconnected())
            handler.wfile.write.assert_not_called()
            self.assertFalse(disconnected())
            handler.wfile.write.assert_called_once_with(b'{"type": "ping"}\n')
            self.assertFalse(disconnected())
            handler.wfile.write.side_effect = BrokenPipeError()
            self.assertTrue(disconnected())

    def test_cancel_silent_start_and_silent_stream_without_retry(self):
        for acknowledged in (False, True):
            with self.subTest(acknowledged=acknowledged):
                worker = self.worker()
                self.factory.reset_mock()
                self.factory.return_value = worker
                waiting = threading.Event()
                cancelled = threading.Event()
                worker._send = Mock()
                if acknowledged:
                    worker._stdout.put('{"id":0,"result":{"turn":{"id":"t"}}}')
                original_get = worker._stdout.get

                def get(**kwargs):
                    if worker._stdout.empty():
                        waiting.set()
                    return original_get(**kwargs)

                worker._stdout.get = get
                with ThreadPoolExecutor(1) as pool:
                    future = pool.submit(self.engine.translate, "hello!", is_cancelled=cancelled.is_set)
                    try:
                        self.assertTrue(waiting.wait(2))
                        cancelled.set()
                        with self.assertRaises(TurnCancelled):
                            future.result(timeout=2)
                        self.assertTrue(worker.closed)
                    finally:
                        worker.close()
                self.factory.assert_called_once()
                self.assertEqual(self.engine.history(), [])

    def test_exit_recovers_once_and_reuses_new_worker(self):
        failed, healthy = self.worker(), self.worker()
        failed._send = Mock()
        failed._stdout.put(None)
        healthy._run_turn = Mock(return_value=("你好", {}))
        self.factory.side_effect = [failed, healthy]
        self.assertEqual(self.engine.translate("hello!").translation, "你好")
        self.assertTrue(failed.closed)
        self.engine.translate("another sentence")
        self.assertEqual(healthy.user_turns, 2)
        self.assertEqual(self.factory.call_count, 2)

    def test_timeout_keeps_original_deadline(self):
        with self.assertRaisesRegex(WorkerStreamError, "超时"):
            next(self.worker()._messages(timeout=0.02, is_cancelled=lambda: False))

    def test_close_during_aux_warmup_prevents_publication_and_restart(self):
        worker = self.worker()
        entered, release = threading.Event(), threading.Event()

        def warmup(_):
            entered.set()
            release.wait(3)

        worker.warmup = warmup
        self.factory.return_value = worker
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.engine._ensure_pool_slot, 1)
            try:
                self.assertTrue(entered.wait(2))
                self.engine.close()
                self.assertTrue(worker.closed)
            finally:
                release.set()
            with self.assertRaisesRegex(RuntimeError, "引擎已关闭"):
                future.result(timeout=2)
        self.assertIsNone(self.engine._aux_workers[0])
        with self.assertRaisesRegex(RuntimeError, "引擎已关闭"):
            self.engine._ensure_worker(1)
        self.factory.assert_called_once()
