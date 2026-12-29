"""Check history cleanup and favorite review in isolated workbench windows."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect

from tools.check_web_practice import run
from translatecraft.cache import TranslationResult


def history(browser, origin, count):
    page = browser.new_page()
    page.set_default_timeout(6000)
    page.goto(origin)
    page.click("#tab-history")
    expect(page.locator(".history-row")).to_have_count(count)
    return page


def row(page, text):
    return page.locator(".history-row").filter(has_text=text)


def check(browser, origin, store):
    def record(text):
        return store.record(TranslationResult(text, "en2zh", 1, "fixture", "示例", "示例"))

    favorite = record("Favorite example")
    store.set_starred(favorite, True)
    record("Temporary example")
    record("Removed elsewhere")
    record("Already gone")
    material = store.material_request(dict(action="save", base=0, kind="sentence",
                                           source_text="Temporary example", content="示例", notes="Keep me"))["material"]
    card = store.material_request({"action": "daily"})["card"]
    store.material_request(dict(action="rate", id=card["id"], base=1, attempts=0, rating="good"))
    a, b = history(browser, origin, 4), history(browser, origin, 4)
    # A committed unstar followed by a failed read must leave the old list read-only.
    b.route("**/api/history", lambda route: route.fulfill(status=503), times=1)
    row(b, "Favorite example").get_by_label("取消收藏此记录").click()
    expect(b.locator("#toast")).to_contain_text("重新打开当前列表")
    expect(b.locator("#clear-history-btn")).to_be_disabled()
    expect(row(b, "Favorite example").get_by_label("取消收藏此记录")).to_be_disabled()
    assert not store.list_records(starred_only=True)
    store.set_starred(favorite, True)
    b.click("#tab-history")
    expect(b.locator("#clear-history-btn")).to_be_enabled()
    row(a, "Removed elsewhere").locator(".history-del-btn").click()
    expect(a.locator(".history-row")).to_have_count(3)
    row(b, "Removed elsewhere").get_by_label("收藏此记录", exact=True).click()
    expect(b.locator("#toast")).to_contain_text("记录已不存在")
    expect(b.locator(".history-row")).to_have_count(3)
    row(a, "Already gone").locator(".history-del-btn").click()
    expect(a.locator(".history-row")).to_have_count(2)
    row(b, "Already gone").locator(".history-del-btn").click()
    expect(b.locator("#toast")).to_contain_text("记录已不存在")
    expect(b.locator(".history-row")).to_have_count(2)

    clear = a.locator("#clear-history-btn")
    clear.click()
    expect(clear).to_contain_text("确认清空所有页")
    expect(clear).to_have_text("清空未收藏", timeout=5000)
    assert len(store.list_records()) == 2
    clear.click()
    a.route("**/api/history/commit", lambda route: route.fulfill(status=503), times=1)
    clear.click()
    expect(a.locator("#toast")).to_contain_text("未确认")
    assert len(store.list_records()) == 2
    clear.click()
    clear.click()
    expect(a.locator("#toast")).to_contain_text("已清空未收藏")
    expect(a.locator(".history-row")).to_have_count(1)
    assert [item["id"] for item in store.list_records()] == [favorite]
    assert store.material_request(dict(action="get", kind="sentence", id=material["id"]))["material"] == material
    assert store.material_request({"action": "daily"})["reviewed"] == 1
    assert list(store.learning_counts()[0].values()) == [(1, 0)]

    a.click("#review-start")
    expect(a.locator("#review-save")).to_contain_text("已保存")
    b.reload()
    expect(b.locator("#review-resume")).to_be_visible()
    b.click("#tab-history")
    before = store.review_snapshot()
    b.once("dialog", lambda dialog: dialog.dismiss())
    with b.expect_event("dialog") as warning:
        b.click("#review-start")
    assert "替换未完成" in warning.value.message
    expect(b.locator("#review")).not_to_be_visible()
    assert store.review_snapshot() == before
    b.click("#review-resume")
    for page in (a, b):
        expect(page.locator("#review-source")).to_have_text("Favorite example")
        page.click("#review-action")
    with a.expect_response("**/api/review/commit") as accepted:
        a.click("#review-again")
    assert accepted.value.status == 200
    with b.expect_response("**/api/review/commit") as rejected:
        b.click("#review-action")
    assert rejected.value.status == 409
    expect(b.locator("#review-save")).to_contain_text("其他窗口")
    assert list(store.learning_counts()[0].values()) == [(1, 1)]
    b.click("#review-close")
    expect(b.locator("#review-resume")).to_have_text("重练 1 条")
    expect(b.locator("#review-resume")).to_be_visible()
    b.click("#review-resume")
    expect(b.locator("#review-source")).to_have_text("Favorite example")
    expect(b.locator("#review-save")).to_contain_text("已保存")
    b.click("#review-action")
    b.click("#review-action")
    expect(b.locator("#review-save")).to_contain_text("已保存")
    assert store.load_review() == []
    assert list(store.learning_counts()[0].values()) == [(2, 1)]
    # A's history still lists the favorite. B removes it before A starts another round.
    a.click("#review-close")
    b.click("#review-close")
    b.click("#tab-history")
    row(b, "Favorite example").get_by_label("取消收藏此记录").click()
    expect(b.locator("#toast")).to_contain_text("已取消收藏")
    with a.expect_response("**/api/review/commit") as stale:
        a.click("#review-start")
    assert stale.value.status == 409, stale.value.status
    expect(a.locator("#review-save")).to_contain_text("其他窗口")
    a.click("#review-close")
    expect(a.locator("#review-start")).to_be_disabled()
    expect(row(a, "Favorite example").get_by_label("收藏此记录", exact=True)).to_be_visible()
    assert store.load_review() == []
    assert list(store.learning_counts()[0].values()) == [(2, 1)]
    print("History cleanup, retained materials, conflicting favorite grades and resume passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
