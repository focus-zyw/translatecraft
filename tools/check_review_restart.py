"""Exercise favorite review after a same-port restart with an unrelated database."""

import argparse
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

from tools.check_web_history import history
from tools.check_web_temporary import TranslationEngine, backend, speech_config, web_server
from translatecraft.cache import TranslationResult
from translatecraft.storage import TranslationStore


def seed(database, source, *, pending=False):
    with closing(TranslationStore(database)) as store:
        key = store.record(TranslationResult(source, "en2zh", 1, "fixture", "例", "例"))
        assert key == 1 and store.set_starred(key, True)
        if pending:
            store.save_review([dict(id=key, grade="pending")])
        return store.review_state()


def check(browser, root):
    old_db, new_db = root/"old.db", root/"new.db"
    old_source = "Old synthetic favorite"
    new_source = "New synthetic favorite"
    seed(old_db, old_source)
    replacement = seed(new_db, new_source, pending=True)
    with backend(root, old_db) as origin:
        grade = history(browser, origin, 1)
        grade.click("#review-start")
        expect(grade.locator("#review-source")).to_have_text(old_source)
        expect(grade.locator("#review-save")).to_contain_text("已保存")
        old_review = grade.request.get(origin + "/api/review").json()
        start = history(browser, origin, 1)
        resume = history(browser, origin, 1)
        expect(resume.locator("#review-resume")).to_contain_text("剩 1 条")

    with backend(root, new_db, port=urlparse(origin).port) as restarted:
        assert restarted == origin
        # The replacement's pending card has the same ID and revision.
        assert replacement[0] == old_review["revision"]
        assert old_review["cards"][0]["id"] == replacement[1][0]["id"] == 1
        # Model an earlier grade whose request arrives only after the listener is replaced.
        delayed = grade.request.post(origin + "/api/review", headers={
            "X-TranslateCraft-History-Generation": old_review["generation"],
        }, data={"base": old_review["revision"], "request_id": "a"*32,
                 "cards": [{"id": 1, "grade": "known"}]})
        assert delayed.status == 409 and delayed.json()["code"] == "history_restarted"
        start.once("dialog", lambda dialog: dialog.accept())
        start.click("#review-start")
        expect(start.locator("#toast")).to_contain_text("服务已重启")
        expect(start.locator("#review")).not_to_be_visible()
        expect(start.locator("#history-list")).to_contain_text(new_source)

        resume.click("#review-resume")
        expect(resume.locator("#toast")).to_contain_text("服务已重启")
        expect(resume.locator("#review")).not_to_be_visible()
        resume.click("#review-resume")
        expect(resume.locator("#review-source")).to_have_text(new_source)
        resume.click("#review-close")

        grade.click("#review-action")
        with grade.expect_response(lambda response: response.url.endswith("/api/review")
                                   and response.request.method == "POST") as stale:
            grade.click("#review-action")
        assert stale.value.status == 409
        expect(grade.locator("#review-save")).to_contain_text("服务已重启")
        expect(grade.locator("#review-action")).to_be_disabled()
        with closing(TranslationStore(new_db)) as store:
            assert store.review_state() == replacement
            assert not store.learning_counts()[0]
        grade.click("#review-close")
        expect(grade.locator("#history-list")).to_contain_text(new_source)
        grade.click("#review-resume")
        expect(grade.locator("#review-source")).to_have_text(new_source)
        grade.click("#review-action")
        grade.click("#review-action")
        expect(grade.locator("#review-save")).to_contain_text("已保存")
        with closing(TranslationStore(new_db)) as store:
            assert not store.load_review()
            assert list(store.learning_counts()[0].values()) == [(1, 0)]
        for page in (start, resume, grade):
            page.close()


def check_temporary(browser, root):
    source = "Page-only synthetic favorite."
    calls = []

    def provider(*, prompt, **kwargs):
        assert source in prompt
        calls.append(prompt)
        return "例", {}, "fixture"

    with patch.object(TranslationEngine, "_run_turn", side_effect=provider), backend(root) as origin:
        page = history(browser, origin, 0)
        page.fill("#source-input", source)
        page.click("#submit-btn")
        expect(page.locator("#history-list")).to_contain_text(source)
        page.click(".history-star-btn")
        expect(page.locator("#review-start")).to_be_enabled()
        writes = []
        page.on("request", lambda req: writes.append(req) if req.method == "POST"
                and req.url.endswith("/api/review") else None)
        page.click("#review-start")
        expect(page.locator("#review-save")).to_have_text("仅本次页面有效")
        page.click("#review-close")
        page.click("#review-resume")
        expect(page.locator("#review-source")).to_have_text(source)
        page.click("#review-close")
        assert not writes and len(calls) == 1

    # In-page review can resume even while the temporary backend is offline.
    page.click("#review-resume")
    expect(page.locator("#review-source")).to_have_text(source)
    expect(page.locator("#review-save")).to_have_text("仅本次页面有效")
    page.click("#review-close")
    new_db = root/"durable.db"
    replacement = seed(new_db, "Synthetic durable favorite")
    with backend(root, new_db, port=urlparse(origin).port) as restarted:
        assert restarted == origin
        page.click("#review-start")
        expect(page.locator("#toast")).to_contain_text("服务已重启")
        expect(page.locator("#review")).not_to_be_visible()
        expect(page.locator("#history-list")).to_contain_text("Synthetic durable favorite")
        # Neither the rejected stale Start nor a canceled fresh Start can discard
        # the old page-only progress.
        page.once("dialog", lambda dialog: dialog.dismiss())
        with page.expect_event("dialog"):
            page.click("#review-start")
        page.click("#review-resume")
        expect(page.locator("#review-source")).to_have_text(source)
        expect(page.locator("#review-save")).to_have_text("仅本次页面有效")
        page.click("#review-close")
        assert not writes
        with closing(TranslationStore(new_db)) as store:
            assert store.review_state() == replacement
            assert not store.learning_counts()[0]
        page.once("dialog", lambda dialog: dialog.accept())
        page.click("#review-start")
        expect(page.locator("#review-source")).to_have_text("Synthetic durable favorite")
        expect(page.locator("#review-save")).to_contain_text("已保存")
        assert len(writes) == 1
        page.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as folder, sync_playwright() as pw:
        root = Path(folder)
        browser = pw.chromium.launch(executable_path=parser.parse_args().chromium)
        context = browser.new_context()
        blocked = []

        def local_requests(route):
            if urlparse(route.request.url).hostname == "127.0.0.1":
                route.continue_()
            else:
                blocked.append(route.request.url)
                route.abort()

        context.route("**/*", local_requests)
        try:
            with (patch.object(Path, "home", return_value=root),
                  patch.object(speech_config, "RATE_FILE", root/"rate"),
                  patch.object(web_server, "azure_available", return_value=False),
                  patch.object(web_server, "warm_azure")):
                check(context, root)
                check_temporary(context, root)
                assert not blocked, "Unexpected browser request outside the fixture"
        finally:
            browser.close()
    print("Stale favorite starts, resumes and grades rejected; durable and page-only review passed")
