"""Hold a daily grade across a same-port workbench replacement."""

import argparse
import re
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

from tools.check_web_temporary import backend, speech_config, web_server
from translatecraft.storage import TranslationStore

MATERIALS = re.compile(r"/api/materials(?:/rate)?$")


def seed(path, word):
    with closing(TranslationStore(path)) as store:
        store.material_request(dict(action="save", kind="word", source_text=word, content="合成释义", base=0))
        card = store.material_request(dict(action="daily"))["card"]
        assert (card["id"], card["current_version"], card["attempts"]) == (1, 1, 0)


def check(root, page):
    old, new = root / "old.sqlite3", root / "new.sqlite3"
    seed(old, "original")
    seed(new, "replacement")
    page.set_default_timeout(6000)
    held, grades = [], []

    def observe(request):
        if MATERIALS.search(request.url) and request.post_data_json["action"] == "rate":
            grades.append(request.url)

    page.on("request", observe)
    with backend(root, old) as origin:
        page.goto(origin)
        page.click("#tab-learning")
        page.click("#learn-daily")
        expect(page.locator("#daily-source")).to_have_text("original")
        page.click("#daily-reveal")
        page.route(MATERIALS, lambda route: held.append(route), times=1)
        with page.expect_request(MATERIALS):
            page.click('[data-rating="good"]')

    with backend(root, new, port=urlparse(origin).port) as restarted:
        assert restarted == origin

        def queue():
            response = page.request.post(origin + "/api/materials", data={"action": "daily"}, headers={"Origin": origin})
            assert response.ok
            return response.json()

        with page.expect_response(MATERIALS) as response:
            held.pop().continue_()
        after = queue()
        assert response.value.status == 409 and after["reviewed"] == 0, (response.value.status, after)
        expect(page.locator("#final-status")).to_contain_text("请刷新复习队列")
        expect(page.locator("#daily-ratings")).to_be_hidden()
        # Simulate an older backend returning an unguarded queue, or taking
        # over after a valid read. Neither path may trigger a legacy grade.
        legacy = after.copy()
        del legacy["generation"]
        page.route("**/api/materials", lambda r: r.fulfill(json=legacy), times=1)
        page.click("#daily-refresh")
        expect(page.locator("#final-status")).to_contain_text("版本不兼容")
        expect(page.locator("#daily-card")).to_be_hidden()
        page.click("#daily-refresh")
        expect(page.locator("#daily-source")).to_have_text("replacement")
        page.click("#daily-reveal")
        page.route("**/api/materials/rate", lambda r: r.fulfill(status=404, body="Not found"), times=1)
        page.click('[data-rating="good"]')
        expect(page.locator("#final-status")).to_contain_text("版本不兼容")
        expect(page.locator("#daily-ratings")).to_be_hidden()
        assert queue()["reviewed"] == 0
        # A redirect to the old route would preserve the body and commit a grade.
        page.click("#daily-refresh")
        page.click("#daily-reveal")
        page.route("**/api/materials/rate", lambda r: r.fulfill(
            status=307, headers={"Location": origin + "/api/materials"}), times=1)
        page.click('[data-rating="good"]')
        expect(page.locator("#final-status")).to_contain_text("评分结果未确认")
        expect(page.locator("#daily-ratings")).to_be_hidden()
        assert queue()["reviewed"] == 0
        page.click("#daily-refresh")
        expect(page.locator("#daily-source")).to_have_text("replacement")
        page.click("#daily-reveal")
        page.click('[data-rating="good"]')
        expect(page.locator("#daily-empty")).to_contain_text("队列已完成")
        assert queue()["reviewed"] == 1
        assert grades == [origin + "/api/materials/rate"] * 4, grades
    for path, expected in ((old, []), (new, [(1, 0)])):
        with closing(TranslationStore(path)) as store:
            assert list(store.learning_counts()[0].values()) == expected
    print("Stale daily grade rejected, explicit refresh and one fresh grade persisted")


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
                check(root, browser.new_page())
        finally:
            browser.close()
