"""Cross midnight with a ten-minute retry, a lost reply and a competing grade."""

import argparse
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import expect

from tools.check_web_practice import run
from translatecraft import learning, spaced_review


def check(browser, origin, store):
    start = datetime(2026, 1, 10, 23, 55)
    store.material_request(dict(action="save", kind="word", source_text="focus", content="集中", base=0))
    with (patch.object(spaced_review, "datetime", wraps=datetime) as clock,
          patch.object(learning, "date", wraps=date) as calendar):
        def at(minutes):
            clock.now.return_value = start + timedelta(minutes=minutes)
            calendar.today.return_value = clock.now.return_value.date()

        at(0)
        a = browser.new_page()
        a.clock.install(time=start.astimezone())
        a.goto(origin)
        a.click("#tab-learning")
        a.click("#learn-daily")
        a.click("#daily-reveal")
        a.click('[data-rating="again"]')
        count = a.locator("#daily-count")
        expect(count).to_have_text("今日已练 1 条 · 到期 0 · 新材料 0")
        assert store.material_request(dict(action="daily"))["upcoming"] == int(start.timestamp()) + 600

        # Leave the queue open through both wake-ups without manually refreshing.
        at(6)
        a.clock.fast_forward(360000)
        expect(count).to_have_text("今日已练 0 条 · 到期 0 · 新材料 0")
        at(11)
        a.clock.fast_forward(300000)
        expect(count).to_have_text("今日已练 0 条 · 到期 1 · 新材料 0")
        b = browser.new_page()
        b.clock.install(time=clock.now.return_value.astimezone())
        b.goto(origin)
        b.click("#tab-learning")
        b.click("#learn-daily")
        for page in (a, b):
            page.set_default_timeout(6000)
            expect(page.locator("#daily-source")).to_have_text("focus")
            page.click("#daily-reveal")

        actions = []

        def drop_reply(route):
            action = route.request.post_data_json["action"]
            actions.append(action)
            if action == "rate":
                assert route.fetch().ok
                route.abort()
            else:
                route.continue_()

        a.route("**/api/materials{,/rate}", drop_reply)
        a.click('[data-rating="good"]')
        expect(a.locator("#final-status")).to_contain_text("评分结果未确认")
        with b.expect_response("**/api/materials/rate") as duplicate:
            b.click('[data-rating="again"]')
        assert duplicate.value.status == 409
        for page in (a, b):
            page.click("#daily-refresh")
            expect(page.locator("#daily-count")).to_have_text("今日已练 1 条 · 到期 0 · 新材料 0")
            page.click("#final-close")
            expect(page.locator("#learn-count")).to_have_text("1 / 10 项")
            expect(page.locator("#learn-stats")).to_contain_text("累计 2 项")
        assert actions == ["rate", "daily"], actions
        assert store.learning_counts()[0] == {"2026-01-10": (0, 1), "2026-01-11": (1, 0)}
        assert store.material_request(dict(action="daily"))["upcoming"] == int(datetime(2026, 1, 13).timestamp())
        print("Automatic midnight reset, retry, lost response, duplicate and learning totals passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
