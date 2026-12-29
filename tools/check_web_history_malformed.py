"""Verify malformed history cannot authorize clearing unseen replacement records."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

from tools.check_review_restart import seed
from tools.check_web_history import history
from tools.check_web_temporary import backend, web_server


def check(browser, root):
    old, new = root/"old.sqlite3", root/"new.sqlite3"
    seed(old, "Original visible row")
    seed(new, "Unseen replacement row")
    with backend(root, old) as origin:
        page = history(browser, origin, 1)
        expect(page.locator("#history-list")).to_contain_text("Original visible row")

    with backend(root, new, port=urlparse(origin).port) as restarted:
        assert restarted == origin
        api = origin + "/api/history"
        page.request.post(api + "/star", data={"id": 1, "starred": False})
        snapshot = page.request.get(api).json()
        assert len(snapshot["items"]) == 1 and not snapshot["items"][0]["starred"]
        clear = page.locator("#clear-history-btn")
        writes = []
        page.on("request", lambda req: writes.append(req.url) if req.method != "GET" and "/api/history" in req.url else None)
        for malformed in ([None], [snapshot["items"][0], {"id": 2}], None):
            page.route("**/api/history", lambda route: route.fulfill(json=dict(snapshot, items=malformed)), times=1)
            page.click("#tab-history")
            expect(page.locator("#toast")).to_contain_text("互译记录加载失败")
            expect(page.locator("#history-list")).to_contain_text("Original visible row")
            expect(clear).to_be_disabled()
            expect(page.locator(".history-star-btn")).to_be_disabled()
            expect(page.locator("#review-start")).to_be_disabled()
            clear.dispatch_event("click")
            clear.dispatch_event("click")
            assert not writes
            assert page.request.get(api).json() == snapshot
        page.click("#tab-history")
        expect(page.locator("#history-list")).to_contain_text("Unseen replacement row")
        expect(clear).to_be_enabled()
        clear.click()
        clear.click()
        expect(page.locator(".history-row")).to_have_count(0)
        assert len(writes) == 1 and not page.request.get(api).json()["items"]
        page.close()
    print("Malformed replacement lists stayed read-only; explicit clear after refresh passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as folder, sync_playwright() as pw:
        root = Path(folder)
        browser = pw.chromium.launch(executable_path=parser.parse_args().chromium)
        try:
            with (patch.object(Path, "home", return_value=root),
                  patch.object(web_server, "azure_available", return_value=False),
                  patch.object(web_server, "warm_azure")):
                check(browser, root)
        finally:
            browser.close()
