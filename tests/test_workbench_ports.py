"""Production loopback server and extension broker with synthetic local competitors."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from pathlib import Path
import json
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import MagicMock, patch

from translatecraft import __main__ as cli, wpf_host
from translatecraft.cache import TranslationResult
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.web_server import WorkbenchServer


@patch("translatecraft.web_server.load_rate", new=lambda: 1)
class PortTests(TestCase):
    def setUp(self):
        calls = self.calls = []

        class Other(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                calls.append((self.command, self.path))
                if getattr(self.server, "redirect", False):
                    self.send_response(307)
                    self.send_header("Location", f"http://127.0.0.1:{self.server.server_port + 1}/redirected")
                    self.end_headers()
                    return
                body = b'{"state":"ready","version":"1"}'
                if getattr(self.server, "other_instance", False):
                    body = json.dumps(dict(protocol="translatecraft-workbench/1",
                                           port=self.server.server_port,
                                           requested_port=self.server.server_port)).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_POST = do_GET

        for _ in range(20):
            first = ThreadingHTTPServer(("127.0.0.1", 0), Other)
            try:
                second = ThreadingHTTPServer(("127.0.0.1", first.server_port + 1), Other)
                break
            except (OSError, OverflowError):
                first.server_close()
        else:
            self.fail("No adjacent fixture ports")
        self.port = first.server_port
        for server in (first, second):
            Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
        self.first, self.second = first, second

    def extension(self):
        script = """
        const event = () => ({ addListener(fn) { this.fire = fn; } });
        const chrome = {
          storage: { local: { get: async () => ({port: Number(process.argv[1])}) }, onChanged: event() },
          runtime: { onInstalled: event(), onStartup: event(), onMessage: event(), onConnect: event() },
          contextMenus: { onClicked: event() }, commands: { onCommand: event() },
        };
        const context = {chrome, AbortController, AbortSignal, setTimeout, clearTimeout,
          fetch: (url, opts) => fetch(url, {...opts, headers: {...opts.headers,
            Origin: "chrome-extension://" + "a".repeat(32)}})};
        require("vm").runInNewContext(require("fs").readFileSync("extension/background.js","utf8"),context);
        (async () => console.log(JSON.stringify([
          (await context.fetchDaemonStatus()).port, await context.sendSelection("Synthetic")
        ])))();
        """
        return json.loads(subprocess.check_output(["node", "-e", script, str(self.port)],
                          cwd=Path(__file__).resolve().parents[1], timeout=10))

    def check_no_payload(self):
        cli._translate_via_daemon(self.port, "Synthetic", 1, "auto")
        _, message = self.extension()
        self.assertTrue(self.calls)
        self.assertEqual(set(self.calls), {("GET", "/api/status")})
        self.assertNotIn("已发送", message)

    def test_unrelated_json_receives_no_payload(self):
        self.check_no_payload()

    def test_adjacent_unrelated_instance_is_not_a_fallback(self):
        self.second.other_instance = True
        self.assertIsNone(cli._probe_running_workbench(self.port))
        self.assertNotIn("已发送", self.extension()[1])
        self.assertEqual(set(self.calls), {("GET", "/api/status")})

    def test_status_redirect_is_not_followed(self):
        self.first.redirect = True
        self.check_no_payload()

    def test_all_binds_fail(self):
        with patch("translatecraft.web_server._WorkbenchHTTPServer", side_effect=OSError) as bind:
            server = WorkbenchServer(AppConfig(), None, port=self.port, icon_path=Path(__file__))
            with self.assertRaisesRegex(OSError, "端口占用"):
                server.start()
            self.assertEqual(bind.call_count, 3)

    def test_desktop_ready_event_reports_actual_port(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            cfg = AppConfig.load(root/"config.json", db_path=root/"test.db")
            cfg.web_port = self.port
            pipe = StringIO()
            with (patch.object(wpf_host.sys, "stdout", pipe), patch.object(wpf_host.sys, "stdin", StringIO()),
                  patch.object(Path, "home", return_value=root), patch.object(AppConfig, "load", return_value=cfg),
                  patch.multiple(wpf_host, **{name: MagicMock() for name in
                    ("SingleInstanceGuard", "SystemTrayIcon", "DesktopSpeech", "enable_dpi_awareness", "GlobalHotkeyListener")}),
                  patch.object(TranslationEngine, "start_background_warmup"),
                  patch("translatecraft.web_server.generate_tray_icon_file")):
                wpf_host.GlobalHotkeyListener.return_value.start.return_value = []
                wpf_host.main()
            ready = json.loads(pipe.getvalue())
            self.assertEqual(ready["event"], "ready")
            port = int(ready["url"].rsplit(":", 1)[1])
            self.assertNotIn(port, (self.port, self.port + 1))
            self.assertIn(str(port), ready["text"])

    def test_fallback(self):
        self.second.shutdown()
        self.second.server_close()
        self.check_server(automatic=True)

    def test_manual_port_when_both_occupied(self):
        self.check_server(automatic=False)

    def check_server(self, automatic):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            cfg = AppConfig.load(root/"config.json", db_path=root/"test.db")
            cfg.web_port = self.port
            engine = TranslationEngine(cfg)
            sent = []
            icon = root/"test.ico"
            icon.touch()
            server = WorkbenchServer(cfg, engine, icon_path=icon, on_selection=sent.append)
            try:
                url = server.start()
                self.assertEqual(url, f"http://127.0.0.1:{server.port}")
                if automatic:
                    self.assertEqual(server.port, self.port + 1)
                else:
                    self.assertIsNone(cli._probe_running_workbench(self.port))
                    self.assertNotIn("已发送", self.extension()[1])
                    self.port = server.port  # manual override from desktop startup message
                self.assertEqual(cli._probe_running_workbench(self.port), server.port)
                with patch.object(cli.AppConfig, "load", return_value=cfg), patch.object(cli, "open_workbench_window") as show:
                    if automatic:
                        self.assertEqual(cli._run_web_workbench(), 0)
                        show.assert_called_once_with(url)
                result = TranslationResult("Synthetic", "en2zh", 1, "fixture", "示例", "示例")
                with patch.object(engine, "translate", return_value=result) as translate:
                    self.assertEqual(cli._translate_via_daemon(self.port, "Synthetic", 1, "auto")["translation"], "示例")
                    translate.assert_called_once()
                port, message = self.extension()
                self.assertEqual(port, server.port)
                self.assertIn("已发送", message)
                self.assertEqual(sent, ["Synthetic"])
                self.assertEqual(set(self.calls), {("GET", "/api/status")})
            finally:
                server.stop()
                engine.close()
