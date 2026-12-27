"""Verify passive word and sentence lookups in an open tab after listener replacement."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright

from tools.check_web_restart import backend


def check(root, page):
    page.set_default_timeout(6000)
    posts = []

    class Other(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"state":"ready"}')

        def do_POST(self):
            posts.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.do_GET()

    def preview(text):
        if page.locator("#source-preview").is_visible():
            page.click("#source-preview-btn")
        page.fill("#source-input", text)
        page.click("#source-preview-btn")
        expect(page.locator("#source-preview p")).to_have_text(text)

    def hover(cancel=False):
        # Await the real debounced handler, including its network work.
        page.evaluate("""() => {
          const schedule = window.setTimeout;
          window.hoverDone = false;
          window.setTimeout = (fn, ms, ...args) => {
            if (ms !== 420) return schedule(fn, ms, ...args);
            window.setTimeout = schedule;
            return schedule(async () => {
                window.inHover = true;
                const pending = fn();
                window.inHover = false;
                await pending;
                window.hoverDone = true;
              }, ms);
          };
        }""")
        page.locator("#source-preview p").hover(position={"x": 6, "y": 10})
        if cancel:
            page.wait_for_function("!!window.releaseStatus")
            page.mouse.move(1, 1)
            page.evaluate("window.releaseStatus()")
        page.wait_for_function("window.hoverDone")

    with backend(root) as origin:
        page.goto(origin)
        page.locator("#ipa-hover").evaluate("box => box.checked = true")
        preview("Example initial phrase.")
        page.route("**/api/phonetics", lambda r: r.fulfill(json={"tokens": []}), times=1)
        hover()
        expect(page.locator("#ipa-card")).to_be_visible()
        preview("Example changed phrase.")
    port = int(origin.rsplit(":", 1)[1])
    with ThreadingHTTPServer(("127.0.0.1", port), Other) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            hover()  # cached word, fresh context
            preview("Different example phrase.")
            hover()  # uncached word
            assert not posts, posts
        finally:
            server.shutdown()

    with backend(root, port) as restored:
        assert restored == origin
        page.mouse.move(1, 1)
        page.route("**/api/phonetics", lambda r: r.fulfill(json={"tokens": []}), times=1)
        # Move off the word while the real status response is awaiting validation.
        page.evaluate("""() => {
          const original = window.fetch;
          window.fetch = async (url, opts) => {
            if (url === "/api/status" && window.inHover) {
              window.fetch = original;
              const data = await (await original(url, opts)).json();
              return {ok: true, json: () => new Promise(r => window.releaseStatus = () => r(data))};
            }
            return original(url, opts);
          };
        }""")
        sent = []
        page.on("request", lambda req: sent.append(req.url) if req.method == "POST" else None)
        hover(cancel=True)
        assert not sent, sent
        with page.expect_response(origin + "/api/pronunciation") as response:
            hover()
        assert response.value.ok
        expect(page.locator("#ipa-card")).to_be_visible()
        print("Cached context and fresh word blocked on replacement, hover recovered on restart")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as folder, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=parser.parse_args().chromium)
        try:
            check(Path(folder), browser.new_page())
        finally:
            browser.close()
