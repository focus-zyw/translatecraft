"""Interrupt a synthetic translation and replace only the fixture's loopback listener."""
import argparse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from tools.check_web_practice import AppConfig, TranslationEngine, speech_config, web_server


def serve(root, port, pipe):
    cfg = AppConfig(config_path=root/"config.json", db_path=root/"data.db", glossary_path=root/"terms.json")
    engine = TranslationEngine(cfg)
    server = web_server.WorkbenchServer(cfg, engine, port=port, icon_path=root/"test.ico")

    def provider(*, on_delta, **kwargs):
        with (root/"calls").open("a") as log:
            print("provider", file=log)
        if not port:
            on_delta("未完片段")
            Event().wait(40)
            raise AssertionError("Expected fixture shutdown")
        return "重新连接成功", {}, "fixture"

    with (patch.object(speech_config, "RATE_FILE", root/"rate"),
          patch.object(web_server, "is_launch_at_startup_enabled", return_value=False),
          patch.object(web_server, "azure_available", return_value=False),
          patch.object(web_server, "warm_azure"), patch.object(web_server, "synthesize", side_effect=AssertionError),
          patch.object(engine, "_run_turn", side_effect=provider)):
        try:
            pipe.send(server.start())
            pipe.recv()
        finally:
            server.stop()
            engine.close()


@contextmanager
def backend(root, port=0):
    ctx = get_context("spawn")
    parent, child = ctx.Pipe()
    process = ctx.Process(target=serve, args=(root, port, child))
    process.start()
    child.close()
    try:
        assert parent.poll(10)
        yield parent.recv()
    finally:
        if port:
            parent.send("stop")
        else:
            process.terminate()
        process.join(10)
        parent.close()
        assert not process.is_alive()


def check(root, page):
    posts = []

    class Other(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"state":"ready"}')

        def do_POST(self):
            posts.append(self.path)
            self.do_GET()

    page.set_default_timeout(6000)
    with backend(root) as origin:
        page.goto(origin)
        page.fill("#source-input", "First synthetic draft.")
        page.click("#submit-btn")
        expect(page.locator("#gear1-prose")).to_contain_text("未完片段")
    busy = page.locator("#output-live")
    expect(busy).to_have_attribute("aria-busy", "false")
    expect(page.locator("#error-banner")).to_be_visible()
    expect(page.locator("#source-input")).to_have_value("First synthetic draft.")
    port = int(origin.rsplit(":", 1)[1])
    draft = "Edited synthetic draft."
    with ThreadingHTTPServer(("127.0.0.1", port), Other) as other:
        Thread(target=other.serve_forever, daemon=True).start()
        try:
            page.fill("#source-input", draft)
            page.click("#submit-btn")
            expect(busy).to_have_attribute("aria-busy", "false")
            expect(page.locator("#error-banner")).to_be_visible()
            expect(page.locator("#error-banner")).to_contain_text("未发送内容")
            assert not posts, posts
        finally:
            other.shutdown()

    with backend(root, port) as restarted:
        assert restarted == origin
        def history():
            return page.request.get(origin + "/api/history").json()["items"]

        assert not history()
        expect(page.locator("#source-input")).to_have_value(draft)
        assert len((root/"calls").read_text().splitlines()) == 1
        # Hold a genuine status response until the source changes. Even a
        # successful check must not release the old request after cancellation.
        page.evaluate("""() => {
          const original = window.fetch;
          window.fetch = async (url, opts) => {
            if (url === "/api/status" && document.querySelector("#output-live").ariaBusy === "true") {
              window.fetch = original;
              const response = await original(url, opts);
              const data = await response.json();
              return {ok: true, json: () => new Promise(resolve => window.releaseProbe = () => resolve(data))};
            }
            return original(url, opts);
          };
        }""")
        page.click("#submit-btn")
        page.wait_for_function("!!window.releaseProbe")
        draft = "Latest synthetic draft."
        page.fill("#source-input", draft)
        page.evaluate("window.releaseProbe()")
        expect(busy).to_have_attribute("aria-busy", "false")
        assert not history()
        page.click("#submit-btn")
        expect(page.locator("#gear1-prose")).to_contain_text("重新连接成功")
        assert [(r["source_text"], r["translation"]) for r in history()] == [(draft, "重新连接成功")]
        assert len((root/"calls").read_text().splitlines()) == 2
        print("Interrupted process, unrelated listener, preserved edit and explicit retry passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as folder, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=parser.parse_args().chromium)
        try:
            check(Path(folder), browser.new_page())
        finally:
            browser.close()
