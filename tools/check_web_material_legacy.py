"""Exercise a stale editor against a same-port replacement using legacy write rules."""
import argparse
from contextlib import closing
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

from tools.check_web_temporary import backend, speech_config, web_server
from tools.check_web_versions import open_version_tools
from translatecraft.storage import TranslationStore

MATERIALS = re.compile(r"/api/materials(?:/edit)?$")
ACTIONS = ("save", "restore", "delete")


def open_existing(browser, origin, prefix, action):
    page = browser.new_page()
    page.goto(origin)
    page.click("#material-open")
    page.click('#material-kinds [data-kind="sentence"]')
    page.locator("#final-list button").filter(has_text=f"{prefix} test {action}.").click()
    expect(page.locator("#final-title")).to_contain_text("V2")
    return page


def seed(path, prefix):
    with closing(TranslationStore(path)) as store:
        for action in ACTIONS:
            row = store.material_request(dict(action="save", kind="sentence", base=0,
                                               source_text=f"{prefix} test {action}.", content="第一版"))["material"]
            store.material_request(dict(action="save", kind="sentence", id=row["id"], base=1, content="第二版"))


def check(root, browser):
    old, new = root / "old.db", root / "replacement.db"
    seed(old, "Original")
    seed(new, "Replacement")
    cls = web_server._WorkbenchHandler
    post, read, send = cls.do_POST, cls._read_json_body, cls._send_json
    legacy = False
    writes = []

    def old_route(handler):
        if legacy and handler.path == "/api/materials/edit":
            handler._read_json_body()
            handler.send_error(404)
            return
        return post(handler)

    def old_rules(handler, *args):
        data = read(handler, *args)
        handler.fixture_editor_read = data.get("action") == "get" and data.get("editor_view")
        handler.fixture_material_list = data.get("action") == "search"
        if data.get("action") in ACTIONS:
            writes.append(handler.path)
            if legacy and handler.path == "/api/materials":
                data.pop("base_token", None)
        return data

    def legacy_reply(handler, data, status=200):
        if legacy and status == 200 and (getattr(handler, "fixture_editor_read", False)
                                         or getattr(handler, "fixture_material_list", False)):
            data = {k: v for k, v in data.items() if k != "generation"}
        return send(handler, data, status)

    with (patch.object(cls, "do_POST", old_route), patch.object(cls, "_read_json_body", old_rules),
          patch.object(cls, "_send_json", legacy_reply)):
        with backend(root, old) as origin:
            pages = [open_existing(browser, origin, "Original", action) for action in ACTIONS]
            for page, action in zip(pages, ACTIONS, strict=True):
                page.fill("#final-text", "未保存草稿")
                page.fill("#final-notes", "Fixture draft note")
                if action != "save":
                    open_version_tools(page)
                if action == "restore":
                    page.select_option("#final-right", "1")
                    expect(page.locator("#final-restore")).to_be_visible()
        legacy = True
        with backend(root, new, port=urlparse(origin).port) as replacement:
            assert replacement == origin
            outcomes = []
            for page, action in zip(pages, ACTIONS, strict=True):
                if action != "save":
                    page.once("dialog", lambda dialog: dialog.accept())
                with page.expect_response(MATERIALS) as response:
                    page.click("#final-" + action)
                outcomes.append(response.value.status)
            with closing(TranslationStore(new)) as store:
                rows = [store.material_request(dict(action="get", id=i, kind="sentence"))["material"] for i in (1, 2, 3)]
            versions = [row["current_version"] if row else None for row in rows]
            assert (outcomes, versions) == ([404, 404, 404], [2, 2, 2]), (outcomes, versions)
            assert writes == ["/api/materials/edit"] * 3, writes
            for page in pages:
                expect(page.locator("#final-status")).to_contain_text("更新服务")
                expect(page.locator("#final-text")).to_have_value("未保存草稿")
                expect(page.locator("#final-notes")).to_have_value("Fixture draft note")
                expect(page.locator("#final-save")).to_be_disabled()

            read_only = browser.new_page()
            read_only.goto(origin)
            read_only.click("#material-open")
            read_only.click('#material-kinds [data-kind="sentence"]')
            row = read_only.locator("#final-list button").filter(has_text="Replacement test save.")
            expect(row).to_be_disabled()
            expect(read_only.locator("#final-status")).to_contain_text("缺少可核对的标识")

        with closing(TranslationStore(new)) as store, store._conn as conn:
            conn.execute("DELETE FROM study_revisions WHERE material_id=1 AND version=2")
        legacy = False
        with backend(root, new, port=urlparse(origin).port) as current:
            assert current == origin
            page = open_existing(browser, origin, "Replacement", "save")
            before = page.request.post(origin + "/api/materials", headers={"Origin": origin},
                data=dict(action="get", kind="sentence", id=1, editor_view=True)).json()
            assert before["material"]["revision_token"] == ""
            # An incomplete read cannot downgrade an existing row to generic creation.
            missing_id = dict(before, material={k: v for k, v in before["material"].items() if k != "id"})
            page.click("#final-back")
            page.route("**/api/materials/edit", lambda route: route.fulfill(json=missing_id), times=1)
            page.locator("#final-list button").filter(has_text="Replacement test save.").click()
            expect(page.locator("#final-status")).to_contain_text("所选条目不一致")
            expect(page.locator("#final-editor")).to_be_hidden()

            page = open_existing(browser, origin, "Replacement", "save")
            page.fill("#final-text", "明确确认的新译文")
            page.route("**/api/materials/edit", lambda route: route.fulfill(
                status=307, headers={"Location": origin + "/api/materials"}), times=1)
            page.click("#final-save")
            expect(page.locator("#final-status")).to_contain_text("未确认")
            expect(page.locator("#final-text")).to_have_value("明确确认的新译文")
            assert writes == ["/api/materials/edit"] * 3, writes

            page = open_existing(browser, origin, "Replacement", "save")
            page.fill("#final-text", "明确确认的新译文")
            page.route("**/api/materials/edit", lambda route: route.fulfill(
                json=dict(before, unchanged=True)), times=1)
            page.click("#final-save")
            expect(page.locator("#final-status")).to_contain_text("未确认")
            expect(page.locator("#final-text")).to_have_value("明确确认的新译文")
            expect(page.locator("#final-save")).to_be_disabled()
            page.route("**/api/materials/edit", lambda route: route.fulfill(
                json=dict(before, material=dict(before["material"], id=2))), times=1)
            page.click("#final-verify")
            expect(page.locator("#final-status")).to_contain_text("无法确认材料状态")
            expect(page.locator("#final-text")).to_have_value("明确确认的新译文")
            page.click("#final-verify")
            expect(page.locator("#final-status")).to_contain_text("已保留草稿")

            page = open_existing(browser, origin, "Replacement", "save")
            page.fill("#final-text", "明确确认的新译文")
            with page.expect_request("**/api/materials/edit") as request:
                page.click("#final-save")
            assert request.value.post_data_json["base_token"] == ""
            expect(page.locator("#final-title")).to_contain_text("V3")
            with closing(TranslationStore(new)) as store:
                saved = store.material_request(dict(action="get", id=1, kind="sentence"))["material"]
            assert saved["versions"][0]["content"] == "明确确认的新译文" and len(saved["versions"]) == 3
    print("Legacy server rejects stale edits; current backend accepts valid empty tokens and detects incomplete replies")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as folder, sync_playwright() as pw:
        root = Path(folder)
        browser = pw.chromium.launch(executable_path=parser.parse_args().chromium)
        try:
            with (patch.object(Path, "home", return_value=root),
                  patch.object(speech_config, "RATE_FILE", root / "rate"),
                  patch.object(web_server, "azure_available", return_value=False),
                  patch.object(web_server, "warm_azure")):
                check(root, browser)
        finally:
            browser.close()
