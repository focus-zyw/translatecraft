"""Check Chromium wordbook actions against a same-port replacement database."""

import argparse
from contextlib import closing
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

from tools.check_web_temporary import backend, speech_config, web_server
from translatecraft import wordbooks
from translatecraft.storage import TranslationStore

MATERIALS = re.compile(r"/api/materials(?:/wordbooks)?$")
CATALOG = {"focus": ("测试释义", ["cet4"], 1, "FRQ")}


def check(root, browser):
    old, new = root / "old.db", root / "replacement.db"
    pages = [browser.new_page() for _ in range(2)]
    writes = []

    def observe(request):
        if MATERIALS.search(request.url) and request.post_data_json["action"] in ("mastery", "book_save"):
            writes.append(urlparse(request.url).path)

    for page in pages:
        page.on("request", observe)

    def button(page, label):
        return page.locator("#books-list").get_by_role("button", name=label, exact=True)

    def mark(page):
        return button(page, "标为掌握")

    def collect(page):
        return button(page, "加入生词本")

    held = []
    with backend(root, old) as origin:
        for page in pages:
            page.goto(origin)
            page.click("#tab-learning")
            page.click("#learn-books")
            expect(page.locator("#books-list strong")).to_have_text("focus")
        pages[0].route(MATERIALS, lambda route: held.append(route), times=1)
        with pages[0].expect_request(MATERIALS):
            mark(pages[0]).click()

    with backend(root, new, port=urlparse(origin).port) as replacement:
        assert origin == replacement
        with pages[0].expect_response(MATERIALS) as first:
            held.pop().continue_()
        with pages[1].expect_response(MATERIALS) as second:
            collect(pages[1]).click()
        with closing(TranslationStore(new)) as store:
            row, = store.material_request({"action": "wordbooks"})["items"]
        outcome = (first.value.status, second.value.status, row["known"], row["saved"])
        assert outcome == (409, 409, False, False), outcome
        for page in pages:
            expect(page.locator("#final-status")).to_contain_text("刷新词书")
            expect(page.locator("#books-list strong")).to_have_text("focus")
            expect(mark(page)).to_be_disabled()
            expect(collect(page)).to_be_disabled()

        page = pages[0]
        verify = page.locator("#books-verify")
        status = page.locator("#final-status")

        def read_only(message):
            expect(status).to_contain_text(message)
            expect(page.locator("#books-list strong")).to_have_text("focus")
            expect(mark(page)).to_be_disabled()
            expect(collect(page)).to_be_disabled()
            expect(verify).to_be_visible()

        snapshot = page.request.post(origin + "/api/materials", data={"action": "wordbooks"},
                                     headers={"Origin": origin}).json()
        legacy = {key: value for key, value in snapshot.items() if key != "generation"}
        for response, message in ((legacy, "不支持安全修改"), (dict(snapshot, items=[None]), "不完整")):
            page.route("**/api/materials", lambda route: route.fulfill(json=response), times=1)
            verify.click()
            read_only(message)
        assert len(writes) == 2, writes
        # A bad filter response cannot display the previous filter's active rows.
        page.route("**/api/materials", lambda route: route.fulfill(json=dict(snapshot, items=[])), times=1)
        page.select_option("#books-state", "known")
        expect(status).to_contain_text("不完整")
        expect(page.locator("#books-list article")).to_have_count(0)
        expect(verify).to_be_visible()
        page.route("**/api/materials", lambda route: route.fulfill(json=legacy), times=1)
        page.select_option("#books-state", "all")
        read_only("不支持安全修改")

        for fault, message in ((dict(status=404, body="not found"), "不支持安全修改"),
                               (dict(status=307, headers={"Location": origin + "/api/materials"}), "未确认"),
                               (dict(json=snapshot), "未确认")):
            verify.click()
            expect(mark(page)).to_be_enabled()
            page.route("**/api/materials/wordbooks", lambda route: route.fulfill(**fault), times=1)
            mark(page).click()
            read_only(message)
        assert writes == ["/api/materials/wordbooks"] * 5, writes
        with closing(TranslationStore(new)) as store:
            row, = store.material_request({"action": "wordbooks"})["items"]
            assert not row["known"] and not row["saved"]

        verify.click()
        expect(mark(page)).to_be_enabled()
        mark(page).click()
        expect(button(page, "✓ 已掌握")).to_be_visible()
        collect(page).click()
        expect(button(page, "已加入生词本")).to_be_disabled()
        assert writes == ["/api/materials/wordbooks"] * 7, writes
        with closing(TranslationStore(new)) as store:
            row, = store.material_request({"action": "wordbooks"})["items"]
            assert row["known"] and row["saved"]
    with closing(TranslationStore(old)) as store:
        row, = store.material_request({"action": "wordbooks"})["items"]
        assert not row["known"] and not row["saved"]
    print("Delayed mastery and stale collection reject replacement; explicit refresh enables fresh writes")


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
                  patch.object(web_server, "warm_azure"),
                  patch.object(wordbooks, "_catalog", return_value=CATALOG)):
                check(root, browser)
        finally:
            browser.close()
