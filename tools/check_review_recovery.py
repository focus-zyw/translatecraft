"""Verify favorite grade recovery against real local commits and interrupted HTTP replies."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect

from tools.check_web_history import history
from tools.check_web_practice import run
from translatecraft.cache import TranslationResult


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
            route.abort("failed")

    a.route("**/api/review", drop)
    for done in (1, 2):
        a.click("#review-action")
        a.click("#review-action")
        expect(a.locator("#review-save")).to_contain_text("已核对")
        assert methods == ["POST", "GET"] * done, methods
        assert list(store.learning_counts()[0].values()) == [(done, 0)]
    assert store.load_review() == []
    a.unroute("**/api/review", drop)
    a.click("#review-close")
    print("Lost intermediate and final replies verified without replay")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
