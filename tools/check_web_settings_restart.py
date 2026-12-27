"""Settings transport only. No settings store, provider or external requests."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright

from tools.check_web_restart import backend


def check(root, page):
    page.set_default_timeout(5000)
    with backend(root) as origin:
        page.route("**/api/settings", lambda route: route.fulfill(json={"fallback_model": "initial"}))
        page.goto(origin)
        page.click("#tab-settings")
        expect(page.locator("#fallback-model")).to_have_value("initial")
        page.fill("#fallback-model", "synthetic")
        page.fill("#fallback-url", "https://example.invalid/v1")
        page.fill("#fallback-key", "fixture-only")
        page.unroute("**/api/settings")

    port = int(origin.rsplit(":", 1)[1])
    posts = []

    class Listener(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, data):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

        def do_GET(self):
            self.reply({"protocol": "translatecraft-workbench/1", "port": port}
                       if self.server.compatible else {"state": "ready"})

        def do_POST(self):
            posts.append(self.path)
            if self.server.redirect:
                self.send_response(307)
                self.send_header("Location", "/redirected")
                self.end_headers()
            else:
                self.reply({"settings": {"fallback_model": "synthetic"}})

    def pending():
        expect(page.locator("#fallback-model")).to_have_value("synthetic")
        expect(page.locator("#fallback-key")).to_have_value("fixture-only")
        expect(page.locator("#settings-dirty-badge")).to_be_visible()
        expect(page.locator("#save-settings-btn")).to_be_enabled()

    with ThreadingHTTPServer(("127.0.0.1", port), Listener) as server:
        server.compatible = server.redirect = False
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            page.click("#fallback-test")
            expect(page.locator("#fallback-test")).to_be_enabled()
            page.click("#save-settings-btn")
            expect(page.locator("#toast")).to_contain_text("保存")
            assert not posts, posts
            expect(page.locator("#toast")).to_contain_text("未发送内容")
            pending()
            server.compatible = server.redirect = True
            page.click("#save-settings-btn")
            expect(page.locator("#toast")).to_contain_text("保存失败")
            expect(page.locator("#toast")).not_to_contain_text("未发送内容")
            pending()
            assert posts == ["/api/settings"], posts
            server.redirect = False
            page.click("#save-settings-btn")
            expect(page.locator("#settings-dirty-badge")).to_be_hidden()
            assert posts == ["/api/settings"] * 2, posts
            print("Blocked unrelated settings save and test, refused redirect, explicit retry passed")
        finally:
            server.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as folder, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=parser.parse_args().chromium)
        try:
            check(Path(folder), browser.new_page())
        finally:
            browser.close()
