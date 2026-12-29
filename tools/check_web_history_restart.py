"""Check that a stale workbench cannot mutate reused history IDs after restart."""

import argparse
from contextlib import closing
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

from tools.check_web_history import history, row
from tools.check_web_temporary import TranslationEngine, backend, speech_config, web_server
from translatecraft.cache import TranslationResult
from translatecraft.storage import TranslationStore


def check(browser, root, database):
    old_source = "Synthetic history before restart."
    new_source = "Synthetic history after restart."
    calls = []
    external_requests = []
    connect = socket.socket.connect

    def connect_locally(sock, address):
        if address[0] != "127.0.0.1":
            external_requests.append("server")
            raise AssertionError("Fixture server attempted an outbound request")
        return connect(sock, address)

    def provider(*, prompt, **kwargs):
        source, = [text for text in (old_source, new_source) if text in prompt]
        calls.append(source)
        return "测试译文", {}, "fixture"

    def submit(page, source):
        page.fill("#source-input", source)
        page.click("#submit-btn")
        expect(row(page, source)).to_be_visible()

    with (patch.object(Path, "home", return_value=root),
          patch.object(socket.socket, "connect", connect_locally),
          patch.object(speech_config, "RATE_FILE", root/"rate"),
          patch.object(TranslationEngine, "_run_turn", side_effect=provider),
          patch.object(web_server, "is_launch_at_startup_enabled", return_value=False),
          patch.object(web_server, "azure_available", return_value=False),
          patch.object(web_server, "warm_azure")):
        old_database = root/"old.sqlite3" if database else None
        with backend(root, old_database) as origin:
            first = history(browser, origin, 0)
            submit(first, old_source)
            stale = [first, history(browser, origin, 1), history(browser, origin, 1)]
            assert first.request.get(origin + "/api/history").json()["items"][0]["id"] == 1
            if old_database:
                # Force an empty page 2 after restart while a stale page 1 is still displayed.
                with closing(TranslationStore(old_database)) as store:
                    for i in range(50):
                        store.record(TranslationResult(f"Synthetic filler {i}", "en2zh", 1,
                                                       "fixture", "测试", "测试"))
                stale[2].reload()
                stale[2].click("#tab-history")
                expect(stale[2].locator(".history-row")).to_have_count(50)
        with backend(root, database, port=urlparse(origin).port) as restarted:
            assert restarted == origin
            fresh = history(browser, origin, 0)
            submit(fresh, new_source)

            def items():
                return fresh.request.get(origin + "/api/history").json()["items"]

            assert [(item["id"], item["source_text"]) for item in items()] == [(1, new_source)]
            selectors = [".history-star-btn", ".history-del-btn", "#clear-history-btn"]
            for page, selector in zip(stale, selectors, strict=True):
                before = items()
                if selector == "#clear-history-btn":
                    if old_database:
                        page.route("**/api/history", lambda route: route.fulfill(status=503), times=1)
                        page.click("#history-next")
                        expect(page.locator("#toast")).to_contain_text("互译记录加载失败")
                        expect(page.locator(".history-row")).to_have_count(50)
                    page.click(selector)
                writes = []
                page.on("request", lambda req: writes.append(req.method)
                        if req.method != "GET" and "/api/history" in req.url else None)
                with page.expect_response(lambda resp: resp.request.method != "GET"
                                          and "/api/history" in resp.url) as outcome:
                    page.click(selector)
                assert outcome.value.status == 409, (selector, outcome.value.status, items())
                expect(page.locator("#toast")).to_contain_text("服务已重启")
                expect(row(page, new_source)).to_be_visible()
                assert items() == before and len(writes) == 1
                expect(first.locator("#source-input")).to_have_value(old_source)
            stale[0].click(".history-star-btn")
            expect(stale[0].locator(".history-star-btn")).to_have_attribute("aria-pressed", "true")
            assert items()[0]["starred"]
            stale[1].click(".history-del-btn")
            expect(stale[1].locator(".history-row")).to_have_count(0)
            assert not items()
            for page in [*stale, fresh]:
                page.close()
    assert calls == [old_source, new_source] and not external_requests


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as folder, sync_playwright() as pw:
        root = Path(folder)
        browser = pw.chromium.launch(executable_path=parser.parse_args().chromium)
        try:
            for database in (None, root/"new.sqlite3"):
                context = browser.new_context()
                external = []

                def allow_fixture_requests(route):
                    if urlparse(route.request.url).hostname == "127.0.0.1":
                        route.continue_()
                    else:
                        external.append(route.request.url)
                        route.abort()

                context.route("**/*", allow_fixture_requests)
                try:
                    check(context, root, database)
                    assert not external, "Fixture browser attempted an outbound request"
                finally:
                    context.close()
        finally:
            browser.close()
    print("Reused ID rejected for stale star, delete and clear; refreshed actions passed")
