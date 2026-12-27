"""Local playback, practice and grammar with a replaced workbench and synthetic audio."""
import argparse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from tools.check_web_practice import AppConfig, TranslationEngine, practice, speech_config, web_server

TEXT = "Open the sample."
KEY = practice.material_id("en-US", TEXT, "")


@contextmanager
def backend(root, port=0):
    cfg = AppConfig(config_path=root/"config.json", db_path=root/"data.db", glossary_path=root/"terms.json")
    engine = TranslationEngine(cfg)
    server = web_server.WorkbenchServer(cfg, engine, port=port, icon_path=root/"test.ico")
    try:
        yield server.start()
    finally:
        server.stop()
        engine.close()


def check(root, page, audio):
    posts, outside = [], []

    class Other(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"state":"ready"}')

        def do_POST(self):
            posts.append(self.path)
            self.send_response(503)
            self.end_headers()

    page.set_default_timeout(6000)
    page.add_init_script("""window.Audio = class {
      load() {} removeAttribute() {} pause() { window.playing = null; }
      async play() { window.playing = this; this.onplaying?.(); }
    }""")
    with backend(root) as origin:
        def local(route):
            if route.request.url.startswith(origin + "/"):
                route.continue_()
            else:
                outside.append(route.request.url)
                route.abort()
        page.route("**/*", local)
        plan = dict(order="source", rounds=2)
        practice.exchange({"prefs": dict(plan, gap=0)})
        first = practice.exchange({"key": KEY, "progress": dict(plan, done=1)})
        page.goto(origin)
        page.fill("#source-input", TEXT)
        page.click("#practice summary")
        expect(page.locator("#practice-resume")).to_be_visible()
        page.click("#grammar-btn")
        expect(page.locator("#syntax-toggle")).to_be_enabled()

    port = int(origin.rsplit(":", 1)[1])
    with ThreadingHTTPServer(("127.0.0.1", port), Other) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            page.click("#syntax-toggle")
            expect(page.locator("#syntax-status")).not_to_contain_text("正在解析")
            page.click("#grammar-btn")
            expect(page.locator("#grammar-btn")).to_be_enabled()
            page.click("#speak-source")
            expect(page.locator("#speech-info")).to_have_class("is-error")
            expect(page.locator("#practice-saved")).to_contain_text("不可用")
            assert not posts, posts
            expect(page.locator("#grammar-status")).to_contain_text("未发送")
            expect(page.locator("#speech-info")).to_contain_text("未发送")
        finally:
            server.shutdown()

    with backend(root, port) as restored:
        assert restored == origin
        assert practice.exchange({"key": KEY}) == first
        expect(page.locator("#source-input")).to_have_value(TEXT)
        requests = []
        page.on("request", lambda req: requests.append(req.url) if req.url in
                (origin+"/api/grammar", origin+"/api/speech", origin+"/redirected") else None)
        # Hold a successful status response while the user cancels the operation.
        for button, label in [("#speak-source", "#speech-info"), ("#grammar-btn", "#grammar-status")]:
            page.evaluate("""label => {
              window.releaseProbe = null;
              const original = window.fetch;
              window.fetch = async (url, opts) => {
                if (url === "/api/status" && document.querySelector(label).textContent.startsWith("正在")) {
                  window.fetch = original;
                  const data = await (await original(url, opts)).json();
                  return {ok:true, json:()=>new Promise(resolve=>window.releaseProbe=()=>resolve(data))};
                }
                return original(url, opts);
              };
            }""", label)
            page.click(button)
            page.wait_for_function("!!window.releaseProbe")
            if button == "#speak-source":
                page.click("#speech-stop")
            else:
                page.fill("#source-input", "Changed fixture.")
            page.evaluate("window.releaseProbe()")
        page.fill("#source-input", TEXT)
        assert not requests, requests

        def redirect(route):
            route.fulfill(status=307, headers={"Location": origin + "/redirected"})

        page.route("**/api/speech", redirect, times=1)
        page.route("**/api/grammar", redirect, times=1)
        page.click("#speak-source")
        expect(page.locator("#speech-info")).to_have_class("is-error")
        page.click("#grammar-btn")
        expect(page.locator("#grammar-btn")).to_be_enabled()
        assert requests == [origin+"/api/speech", origin+"/api/grammar"], requests
        audio.assert_not_called()
        page.click("#grammar-btn")
        expect(page.locator("#syntax-toggle")).to_be_enabled()
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(page.locator("#practice-resume")).to_be_visible()
        page.click("#practice-resume")
        page.wait_for_function("!!window.playing")
        page.evaluate("window.playing.onended()")
        expect(page.locator("#speech-info")).to_contain_text("训练完成")
        final = practice.exchange({"key": KEY})
        assert final["session"] == first["session"] and final["progress"]["done"] == 2
        audio.assert_called_once_with(TEXT, "en-US", "local")
        assert not outside, outside
        print("Local speech, grammar, tree, practice checkpoint and explicit resume passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with (TemporaryDirectory() as folder, patch.object(speech_config, "RATE_FILE", Path(folder)/"rate"),
          patch.object(web_server, "is_launch_at_startup_enabled", return_value=False),
          patch.object(web_server, "azure_available", return_value=False),
          patch.object(web_server, "warm_azure", side_effect=AssertionError),
          patch.object(TranslationEngine, "_run_turn", side_effect=AssertionError),
          patch.object(web_server.grammar, "analyze", return_value=[{"tokens": [{"text": TEXT, "level": 0}]}]),
          patch.object(web_server.grammar, "parse_tree", side_effect=AssertionError),
          patch.object(web_server, "synthesize", return_value=("audio/wav", b"fixture")) as audio,
          sync_playwright() as pw):
        browser = pw.chromium.launch(executable_path=parser.parse_args().chromium)
        try:
            check(Path(folder), browser.new_page(), audio)
        finally:
            browser.close()
