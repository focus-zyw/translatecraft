"""Keep a workbench open while replacing its backend with an older API."""

import argparse
from contextlib import closing
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

from tools.check_review_restart import seed
from tools.check_web_history import history, row
from tools.check_web_temporary import backend, speech_config, web_server
from translatecraft.cache import TranslationResult
from translatecraft.storage import TranslationStore

REVIEW_REQUESTS = re.compile(r"/api/review(?:/commit)?$")


def check(browser, root):
    cls = web_server._WorkbenchHandler
    post, delete, send_json, verify = cls.do_POST, cls.do_DELETE, cls._send_json, cls._history_is_current
    legacy = redirect = hide_generation = False
    writes = []

    def post_or_delete(handler, original):
        if legacy and handler.path.startswith(("/api/history", "/api/review")):
            writes.append((handler.command, handler.path))
            if handler.path.endswith("/commit"):
                if redirect:
                    handler.send_response(307)
                    handler.send_header("Location", "/api/history/star" if "history" in handler.path else "/api/review")
                    handler.end_headers()
                else:
                    handler.send_error(404)
                return
        return original(handler)

    def reply(handler, payload, status=200):
        if legacy and hide_generation and handler.command == "GET" and handler.path.startswith(("/api/history", "/api/review")):
            payload = {key: value for key, value in payload.items() if key != "generation"}
        return send_json(handler, payload, status)

    def make_database(name, pending):
        path = root/f"{name}.db"
        seed(path, f"{name} favorite", pending=pending)
        with closing(TranslationStore(path)) as store:
            store.record(TranslationResult(f"{name} unstarred", "en2zh", 1, "fixture", "例", "例"))
        return path

    before_db = make_database("Original", False)
    after_db = make_database("Replacement", True)
    draft = "A synthetic draft kept in this tab."
    with (patch.object(cls, "do_POST", lambda handler: post_or_delete(handler, post)),
          patch.object(cls, "do_DELETE", lambda handler: post_or_delete(handler, delete)),
          patch.object(cls, "_history_is_current", new=lambda handler, **kwargs: legacy or verify(handler, **kwargs)),
          patch.object(cls, "_send_json", reply)):
        with backend(root, before_db) as origin:
            pages = [history(browser, origin, 2) for _ in range(4)]
            grade, star, remove, clear = pages
            for page in pages:
                page.fill("#source-input", draft)
            grade.click("#review-start")
            expect(grade.locator("#review-save")).to_contain_text("已保存")
            old = grade.request.get(origin + "/api/review").json()
            held = []

            def defer_grade(route):
                if route.request.method == "POST":
                    held.append(route)
                else:
                    route.continue_()

            grade.route(REVIEW_REQUESTS, defer_grade)
            grade.click("#review-action")
            with grade.expect_request(lambda req: req.method == "POST" and "/api/review" in req.url):
                grade.click("#review-action")
            grade.evaluate("void 0")
            assert held, "The grade was not held before server replacement"
        port = urlparse(origin).port
        legacy = True
        with backend(root, after_db, port=port) as restarted:
            assert restarted == origin
            with closing(TranslationStore(after_db)) as store:
                before_review = store.review_state()
                before_history = store.list_records()
                assert old["revision"] == before_review[0] and old["cards"][0]["id"] == before_review[1][0]["id"]
            with grade.expect_response(lambda res: res.request.method == "POST" and "/api/review" in res.url) as delayed:
                held.pop().continue_()
            assert delayed.value.status == 404, (delayed.value.status, writes)
            expect(grade.locator("#review-save")).to_contain_text("服务版本")
            grade.unroute(REVIEW_REQUESTS, defer_grade)
            grade.click("#review-close")

            redirect = True
            row(star, "Original favorite").locator(".history-star-btn").click()
            expect(star.locator("#toast")).to_contain_text("服务版本")
            redirect = False
            row(remove, "Original unstarred").locator(".history-del-btn").click()
            expect(remove.locator("#toast")).to_contain_text("服务版本")
            clear.click("#clear-history-btn")
            clear.click("#clear-history-btn")
            expect(clear.locator("#toast")).to_contain_text("服务版本")
            for page in pages:
                expect(page.locator("#history-list")).to_contain_text("Replacement favorite")
                expect(page.locator("#source-input")).to_have_value(draft)

            # Refresh from a service that still has generation metadata but only legacy writes.
            star.once("dialog", lambda dialog: dialog.accept())
            star.click("#review-start")
            expect(star.locator("#review-save")).to_contain_text("服务版本")
            star.click("#review-close")
            assert writes == [("POST", "/api/review/commit")] + [("POST", "/api/history/commit")]*3 + [
                ("POST", "/api/review/commit")], writes

            hide_generation = True
            no_generation = history(browser, origin, 2)
            expect(no_generation.locator("#history-storage")).to_contain_text("服务版本")
            expect(no_generation.locator("#review-start")).to_be_disabled()
            for button in no_generation.locator(".history-star-btn, .history-del-btn").all():
                expect(button).to_be_disabled()
            writes_before = writes.copy()
            no_generation.click("#clear-history-btn")
            expect(no_generation.locator("#toast")).to_contain_text("请先加载历史记录")
            expect(no_generation.locator("#clear-history-btn")).to_be_enabled()
            assert writes == writes_before
            no_generation.close()
            with closing(TranslationStore(after_db)) as store:
                assert store.review_state() == before_review and store.list_records() == before_history
                assert not store.learning_counts()[0]

    # Reconnect explicitly, then use the current list and saved round.
    with backend(root, after_db, port=port) as restarted:
        assert restarted == origin
        grade.click("#tab-history")
        expect(grade.locator("#history-list")).to_contain_text("Replacement favorite")
        grade.click("#review-resume")
        # The old displayed resume may have been detached from the restarted instance.
        if not grade.locator("#review").is_visible():
            expect(grade.locator("#toast")).to_contain_text("服务已重启")
            grade.click("#review-resume")
        expect(grade.locator("#review-source")).to_have_text("Replacement favorite")
        grade.click("#review-action")
        grade.click("#review-action")
        expect(grade.locator("#review-save")).to_contain_text("已保存")
        expect(grade.locator("#source-input")).to_have_value(draft)
        with closing(TranslationStore(after_db)) as store:
            assert list(store.learning_counts()[0].values()) == [(1, 0)]
        for page in pages:
            page.close()
    print("Queued grade, old endpoints, redirect, read-only fallback and explicit recovery passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as folder, sync_playwright() as pw:
        root = Path(folder)
        browser = pw.chromium.launch(executable_path=parser.parse_args().chromium)
        try:
            with (patch.object(Path, "home", return_value=root),
                  patch.object(speech_config, "RATE_FILE", root/"rate"),
                  patch.object(web_server, "azure_available", return_value=False),
                  patch.object(web_server, "warm_azure")):
                check(browser, root)
        finally:
            browser.close()
