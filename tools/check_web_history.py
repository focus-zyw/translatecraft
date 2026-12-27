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
    a.route("**/api/history", lambda route: route.fulfill(status=503), times=1)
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
    print("Stale history, confirmation expiry, selective cleanup and retained materials passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
