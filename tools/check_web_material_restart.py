"""Exercise material saves across a backend replacement with a synthetic draft."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright

from tools.backup_database import snapshot
from tools.check_web_restart import backend
from tools.check_web_versions import open_version_tools


def check(root, page):
    source, draft, notes = "Synthetic sentence.", "合成译文", "Synthetic notes"
    page.set_default_timeout(6000)
    with backend(root) as origin:
        page.goto(origin)
        page.click("#material-open")
        page.click('#material-kinds [data-kind="sentence"]')
        page.fill("#material-key", source)
        page.click("#material-add button")
        expect(page.locator("#final-source")).to_have_text(source)
        page.fill("#final-text", draft)
        page.fill("#final-notes", notes)

    port = int(origin.rsplit(":", 1)[1])
    posts, redirects = [], []

    class Other(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == "/redirected":
                redirects.append(self.command)
            elif self.path == "/api/status" and self.server.redirect:
                self.send_response(307)
                self.send_header("Location", "/redirected")
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"state":"ready"}')

        def do_POST(self):
            posts.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.do_GET()

    def preserved():
        expect(page.locator("#final-source")).to_have_text(source)
        expect(page.locator("#final-text")).to_have_value(draft)
        expect(page.locator("#final-notes")).to_have_value(notes)
        expect(page.locator("#final-save")).to_be_enabled()

    status = page.locator("#final-status")
    with ThreadingHTTPServer(("127.0.0.1", port), Other) as other:
        other.redirect = False
        Thread(target=other.serve_forever, daemon=True).start()
        try:
            for redirect in (False, True):
                other.redirect = redirect
                page.click("#final-save")
                expect(status).not_to_contain_text("正在写入")
                assert not posts and not redirects, (posts, redirects)
                expect(status).to_contain_text("未发送内容")
                expect(page.locator("#final-verify")).to_be_hidden()
                preserved()
        finally:
            other.shutdown()

    with backend(root, port) as restored:
        assert restored == origin

        def saved():
            return page.request.post(origin + "/api/materials", headers={"Origin": origin},
                data=dict(action="get", kind="sentence", source_text=source, direction="en2zh")).json()["material"]

        # A redirect after a successful probe is an uncertain write. Never
        # forward its body or repeat it automatically, even on the same origin.
        page.on("request", lambda r: redirects.append(r.method) if r.url == origin + "/redirected" else None)
        page.route("**/api/materials", lambda route: route.fulfill(
            status=307, headers={"Location": origin + "/redirected"}), times=1)
        page.click("#final-save")
        expect(page.locator("#final-verify")).to_be_visible()
        preserved()
        assert not redirects and saved() is None
        page.click("#final-verify")
        expect(status).not_to_contain_text("正在读取")
        preserved()

        writes = []

        def observe(request):
            if request.url == origin + "/api/materials" and request.post_data_json["action"] == "save":
                writes.append(request)
        page.on("request", observe)
        assert saved() is None
        page.click("#final-save")
        expect(status).to_contain_text("已保存 V1")
        versions = saved()["versions"]
        assert len(writes) == len(versions) == 1
        assert (versions[0]["content"], versions[0]["notes"]) == (draft, notes)
        print("Unrelated listener, redirect rejection, intact draft and one explicit save passed")

        branch = root / "branch"
        branch.mkdir()
        snapshot(root / "data.db", branch / "data.db")
        page.fill("#final-text", "原库第二版")
        page.click("#final-save")
        expect(status).to_contain_text("已保存 V2")
        stale = [page, page.context.new_page(), page.context.new_page()]
        for tab in stale[1:]:
            tab.goto(origin)
            tab.click("#material-open")
            tab.click('#material-kinds [data-kind="sentence"]')
            tab.click("#final-list button")
            expect(tab.locator("#final-title")).to_contain_text("V2")
        for tab in stale:
            tab.fill("#final-text", draft)
            tab.fill("#final-notes", notes + " edited")
            open_version_tools(tab)
            tab.select_option("#final-right", "1")
            expect(tab.locator("#final-restore")).to_be_visible()

    with backend(branch, port) as replacement:
        assert replacement == origin

        def mutate(action, **fields):
            response = page.request.post(origin + "/api/materials", headers={"Origin": origin},
                data=dict(action=action, kind="sentence", id=mid, **fields))
            assert response.ok, response.text()
            return response.json()

        mid = saved()["id"]
        current = mutate("save", base=1, content="新库第二版")["material"]
        for tab, action in zip(stale, ("save", "restore", "delete"), strict=True):
            if action != "save":
                tab.once("dialog", lambda d: d.accept())
            with tab.expect_response("**/api/materials/edit") as event:
                tab.click("#final-" + action)
            assert event.value.status == 409, (action, event.value.status)
            expect(tab.locator("#final-status")).to_contain_text("重新打开")
            expect(tab.locator("#final-text")).to_have_value(draft)
            expect(tab.locator("#final-notes")).to_have_value(notes + " edited")
            expect(tab.locator("#final-save")).to_be_disabled()
            assert saved() == current

        fresh = page.context.new_page()
        fresh.goto(origin)
        fresh.click("#material-open")
        fresh.click('#material-kinds [data-kind="sentence"]')
        fresh.click("#final-list button")
        expect(fresh.locator("#final-title")).to_contain_text("V2")
        fresh.fill("#final-text", "新库第三版")
        fresh.click("#final-save")
        expect(fresh.locator("#final-title")).to_contain_text("V3")
        open_version_tools(fresh)
        fresh.select_option("#final-right", "1")
        fresh.once("dialog", lambda d: d.accept())
        fresh.click("#final-restore")
        expect(fresh.locator("#final-title")).to_contain_text("V4")
        assert saved()["versions"][0]["content"] == draft
        assert [v["version"] for v in saved()["versions"]] == [4, 3, 2, 1]
        fresh.once("dialog", lambda d: d.accept())
        fresh.click("#final-delete")
        expect(fresh.locator("#final-list button")).to_have_count(0)
        assert saved() is None
        print("Divergent V2 rejected stale save, restore and delete. Fresh operations passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as folder, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=parser.parse_args().chromium)
        try:
            check(Path(folder), browser.new_context().new_page())
        finally:
            browser.close()
