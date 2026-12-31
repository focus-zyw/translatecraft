"""Two isolated Chromium clients, one temporary workbench and real material grades."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect

from tools.check_web_practice import run
from tools.check_web_versions import open_version_tools


def daily(browser, origin):
    page = browser.new_page()
    page.set_default_timeout(6000)
    page.on("dialog", lambda dialog: dialog.accept())
    page.goto(origin)
    page.click("#tab-learning")
    page.click("#learn-daily")
    expect(page.locator("#daily-source")).to_have_text("Example 0.")
    return page


def grade(page, total):
    page.click("#daily-reveal")
    page.click('[data-rating="good"]')
    expect(page.locator("#daily-count")).to_have_text(f"今日已练 {total} 条 · 到期 0 · 新材料 {10-total}")


def check(browser, origin, store):
    def request(action="daily", **fields):
        return store.material_request(dict(action=action, kind="sentence", **fields))

    for i in range(11):
        request("save", base=0, source_text=f"Example {i}.", content=f"例句 {i}。")
    mid = request()["card"]["id"]
    a, b = daily(browser, origin), daily(browser, origin)
    for page in (a, b):
        page.click("#daily-reveal")
        page.click("#daily-edit")
        expect(page.locator("#final-text")).to_have_value("例句 0。")
    a.fill("#final-notes", "Keep this note")
    a.click("#final-save")
    expect(a.locator("#final-title")).to_contain_text("V2")
    b.fill("#final-notes", "Other draft")
    b.click("#final-save")
    expect(b.locator("#final-status")).to_contain_text("材料已被更新")
    expect(b.locator("#final-notes")).to_have_value("Other draft")
    for page in (a, b):
        page.click("#final-close")
        page.click("#learn-daily")
        page.click("#daily-reveal")
        expect(page.locator("#daily-text")).to_contain_text("Keep this note")

    # Hold B's older attempt while A commits. Both requests came from real clicks.
    held = []
    b.route("**/api/materials/rate", lambda route: held.append(route), times=1)
    with b.expect_request("**/api/materials/rate"):
        b.click('[data-rating="hard"]')
    a.click('[data-rating="good"]')
    expect(a.locator("#daily-source")).to_have_text("Example 1.")
    with b.expect_response("**/api/materials/rate") as response:
        held.pop().continue_()
    assert response.value.status == 409
    expect(b.locator("#final-status")).to_contain_text("请刷新复习队列")
    expect(b.locator("#daily-ratings")).to_be_hidden()
    b.click("#daily-refresh")
    expect(b.locator("#daily-source")).to_have_text("Example 1.")
    assert request()["reviewed"] == 1
    assert list(store.learning_counts()[0].values()) == [(1, 0)]

    b.click("#final-back")
    b.locator('#final-list button').filter(has_text="Example 0.").click()
    b.fill("#final-notes", "After grading")
    b.click("#final-save")
    expect(b.locator("#final-title")).to_contain_text("V3")
    assert request("get", id=mid)["material"]["versions"][0]["notes"] == "After grading"
    assert request()["reviewed"] == 1 and request()["new"] == 9
    open_version_tools(b)
    b.click("#final-delete")
    expect(b.locator("#final-list button")).to_have_count(10)
    assert request("get", id=mid)["material"] is None
    b.click("#material-daily")
    expect(b.locator("#daily-count")).to_have_text("今日已练 1 条 · 到期 0 · 新材料 9")
    # Drop the response only after the real server has committed the grade.
    actions = []

    def lose_grade(route):
        action = route.request.post_data_json["action"]
        actions.append(action)
        if action == "rate":
            response = route.fetch()
            assert response.status == 200
            route.abort("failed")
        else:
            route.continue_()

    a.route("**/api/materials{,/rate}", lose_grade)
    a.click("#daily-reveal")
    a.click('[data-rating="good"]')
    expect(a.locator("#final-status")).to_contain_text("评分结果未确认")
    expect(a.locator("#daily-ratings")).to_be_hidden()
    expect(a.locator("#daily-refresh")).to_be_focused()
    assert request()["reviewed"] == 2
    a.click("#daily-refresh")
    expect(a.locator("#daily-source")).to_have_text("Example 2.")
    assert actions == ["rate", "daily"], actions
    a.unroute("**/api/materials{,/rate}", lose_grade)
    for total in range(3, 11):
        grade(a, total)
    b.click("#daily-refresh")
    for page in (a, b):
        expect(page.locator("#daily-empty")).to_contain_text("队列已完成")
        expect(page.locator("#daily-count")).to_have_text("今日已练 10 条 · 到期 0 · 新材料 0")
        page.click("#final-close")
        expect(page.locator("#learn-count")).to_have_text("10 / 10 项", timeout=8000)
    assert request()["card"] is None
    assert list(store.learning_counts()[0].values()) == [(10, 0)]
    print("Two-window notes conflict, grading conflict, deletion, daily cap and totals passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
