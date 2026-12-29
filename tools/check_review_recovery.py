"""Verify favorite grade recovery against real local commits and interrupted HTTP replies."""

import argparse
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from playwright.sync_api import expect

from tools.check_web_history import history
from tools.check_web_practice import run
from translatecraft.cache import TranslationResult

REVIEW_REQUESTS = re.compile(r"/api/review(?:/commit)?$")


def check(browser, origin, store):
    for text in ("Alpha", "Beta"):
        store.set_starred(store.record(TranslationResult(text, "en2zh", 1, "fixture", "例", "例")), True)
    a = history(browser, origin, 2)
    a.click("#review-start")
    expect(a.locator("#review-save")).to_contain_text("已保存")
    methods = []

    def drop(route):
        methods.append(route.request.method)
        if route.request.method == "GET":
            route.continue_()
        else:
            assert route.fetch().status == 200
            if methods.count("POST") == 1:
                route.abort("failed")
            else:
                route.fulfill(status=502)

    a.route(REVIEW_REQUESTS, drop)
    for done in (1, 2):
        a.click("#review-action")
        a.click("#review-action")
        expect(a.locator("#review-save")).to_contain_text("已核对")
        assert methods == ["POST", "GET"] * done, methods
        assert list(store.learning_counts()[0].values()) == [(done, 0)]
    assert store.load_review() == []
    a.unroute(REVIEW_REQUESTS, drop)
    a.click("#review-close")
    a.click("#review-start")
    expect(a.locator("#review-save")).to_contain_text("已保存")
    before = store.review_state()
    held = []
    methods.clear()

    def hold_first(route):
        methods.append(route.request.method)
        if len(methods) == 1:
            held.append(route)
        else:
            route.continue_()

    a.route(REVIEW_REQUESTS, hold_first)
    a.click("#review-action")
    with a.expect_request("**/api/review/commit"):
        a.click("#review-action")
    # Grade the next card before the first write has a response.
    a.click("#review-action")
    a.click("#review-action")
    held.pop().abort("failed")
    expect(a.locator("#review-save")).to_contain_text("未确认")
    assert methods == ["POST", "GET"], methods
    assert store.review_state() == before
    assert list(store.learning_counts()[0].values()) == [(2, 0)]
    a.unroute(REVIEW_REQUESTS, hold_first)
    a.click("#review-close")
    expect(a.locator("#review-resume")).to_have_text("继续复习 · 剩 2 条")

    # Withhold the reply after commit. A separate client replaces that round
    # before the timeout, so the old client must not adopt its revision.
    a.click("#review-resume")
    a.click("#review-action")
    methods.clear()
    a.route(REVIEW_REQUESTS, hold_first)
    with a.expect_request("**/api/review/commit"):
        a.click("#review-action")
    stalled = held.pop()
    response = stalled.fetch()
    assert response.status == 200
    b = history(browser, origin, 2)
    b.once("dialog", lambda dialog: dialog.accept())
    b.click("#review-start")
    expect(b.locator("#review-save")).to_contain_text("已保存")
    b.click("#review-action")
    b.click("#review-again")
    expect(b.locator("#review-save")).to_contain_text("已保存")
    replacement = store.review_state()
    assert [card["grade"] for card in replacement[1]] == ["retry", "pending"]
    expect(a.locator("#review-save")).to_contain_text("未确认", timeout=15000)
    expect(a.locator("#review-action")).to_be_disabled()
    assert methods == ["POST", "GET"], methods
    stalled.fulfill(response=response)
    a.unroute(REVIEW_REQUESTS, hold_first)
    a.click("#review-close")
    expect(a.locator("#review-resume")).to_have_text("继续复习 · 剩 1 条")
    a.click("#review-resume")
    expect(a.locator("#review-action")).to_be_enabled()
    expect(a.locator("#review-source")).to_have_text(replacement[1][1]["source_text"])
    assert store.review_state() == replacement
    assert list(store.learning_counts()[0].values()) == [(3, 1)]
    print("Dropped, stalled and superseded favorite saves verified without replay")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
