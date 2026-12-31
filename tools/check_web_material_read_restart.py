"""Prove an old browser editor cannot read history from a replacement database."""
import argparse
from contextlib import closing
import json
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


def seed(path, name):
    with closing(TranslationStore(path)) as store:
        first = store.material_request(dict(action="save", kind="sentence", base=0,
                                             source_text=name + " example.", content=name + " V1"))["material"]
        assert first["id"] == 1
        return store.material_request(dict(action="save", kind="sentence", id=1,
                                           base=1, content=name + " V2"))["material"]


def open_editor(browser, origin, source):
    page = browser.new_page()
    page.goto(origin)
    page.click("#material-open")
    page.click('#material-kinds [data-kind="sentence"]')
    page.locator("#final-list button").filter(has_text=source).click()
    expect(page.locator("#final-title")).to_contain_text("V2")
    return page


def check(root, browser):
    old, new = root / "old.db", root / "replacement.db"
    seed(old, "Original")
    seed(new, "Replacement")
    # Exercise a pre-token revision with the current strict reader.
    with closing(TranslationStore(new)) as store:
        with store._conn as conn:
            conn.execute("DELETE FROM study_revisions WHERE material_id=1 AND version=2")
        replacement = store.material_request(dict(action="get", kind="sentence", id=1))["material"]
    assert replacement["revision_token"] == ""
    with backend(root, old) as origin:
        page = open_editor(browser, origin, "Original")
        page.fill("#final-text", "Unpublished draft")
        page.fill("#final-notes", "Unpublished notes")
        open_version_tools(page)
    with backend(root, new, port=urlparse(origin).port) as current:
        assert current == origin
        downloads = []
        page.on("download", lambda download: downloads.append(download))
        with page.expect_response(MATERIALS) as read:
            page.select_option("#final-right", "1")
        if read.value.ok:
            expect(page.locator("#final-after")).to_have_text("Replacement V1")
        wrong_comparison = page.locator("#final-after").text_content()
        with page.expect_response(MATERIALS) as export:
            page.click("#final-export")
        if export.value.ok:
            expect(page.locator("#final-status")).to_contain_text("已导出")
        else:
            expect(page.locator("#final-status")).to_contain_text("重新打开材料")
        wrong_export = json.loads(downloads[0].path().read_text(encoding="utf-8"))["source_text"] if downloads else None
        assert (read.value.status, export.value.status, wrong_export) == (409, 409, None), (
            read.value.status, export.value.status, wrong_comparison, wrong_export)
        expect(page.locator("#final-after")).not_to_contain_text("Replacement")
        expect(page.locator("#final-text")).to_have_value("Unpublished draft")
        expect(page.locator("#final-notes")).to_have_value("Unpublished notes")

        fresh = open_editor(browser, origin, "Replacement")
        open_version_tools(fresh)
        requests = []
        fresh.on("request", lambda request: requests.append(urlparse(request.url).path) if MATERIALS.search(request.url) else None)
        fresh.on("download", lambda download: downloads.append(download))
        # A missing route or redirect cannot fall back to the unguarded read.
        fresh.route("**/api/materials/edit", lambda route: route.fulfill(status=404, body="unsupported"), times=1)
        fresh.select_option("#final-right", "1")
        expect(fresh.locator("#final-diff-note")).to_contain_text("重新选择版本")
        assert requests == ["/api/materials/edit"], requests
        requests.clear()
        fresh.route("**/api/materials/edit", lambda route: route.fulfill(
            status=307, headers={"Location": origin + "/api/materials"}), times=1)
        fresh.click("#final-export")
        expect(fresh.locator("#final-status").and_(fresh.locator(".final-error"))).to_be_visible()
        assert requests == ["/api/materials/edit"] and not downloads, (requests, downloads)
        fresh.select_option("#final-right", "edit")
        fresh.select_option("#final-right", "1")
        expect(fresh.locator("#final-after")).to_have_text("Replacement V1")
        archive = fresh.request.post(origin + "/api/materials/edit", headers={"Origin": origin}, data={
            "action": "get", "kind": "sentence", "id": 1
        }).json()
        for wrong in (dict(replacement, versions=replacement["versions"][:1]), dict(replacement, revision_token="a" * 32)):
            fresh.route("**/api/materials/edit", lambda route: route.fulfill(
                json=dict(archive, material=wrong)), times=1)
            fresh.click("#final-export")
            expect(fresh.locator("#final-status")).to_contain_text("重新打开材料")
            assert not downloads
        with fresh.expect_download() as exported:
            fresh.click("#final-export")
        assert json.loads(exported.value.path().read_text(encoding="utf-8")) == replacement
    print("Stale editor cannot expose replacement comparison or download; a fresh editor can read both")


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
