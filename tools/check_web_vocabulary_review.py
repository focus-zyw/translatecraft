"""Exercise vocabulary review across two clients and a workbench restart."""

import argparse
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect

from tools.check_web_practice import run
from tools.check_web_versions import open_version_tools
from translatecraft.storage import TranslationStore


def library(browser, origin):
    page = browser.new_page()
    page.set_default_timeout(8000)
    page.goto(origin)
    page.click("#tab-history")
    page.click("#material-open")
    return page


def vocabulary(page):
    page.click("#material-books")
    page.fill("#books-query", "focus")
    row = page.locator("#books-list article").first
    expect(row.locator("strong")).to_have_text("focus")
    return row


def collect(browser, origin, store):
    a, b = library(browser, origin), library(browser, origin)
    rows = [vocabulary(page) for page in (a, b)]
    for row in rows:
        expect(row.get_by_text("加入生词本", exact=True)).to_be_enabled()
    rows[0].get_by_text("加入生词本", exact=True).click()
    expect(rows[0].get_by_text("已加入生词本")).to_be_disabled()
    a.click("#final-back")
    a.click("#final-list button")
    a.fill("#final-notes", "Synthetic memory cue")
    a.click("#final-save")
    expect(a.locator("#final-title")).to_contain_text("V2")
    # A stale collection from B must preserve A's notes and version.
    rows[1].get_by_text("加入生词本", exact=True).click()
    expect(rows[1].get_by_text("已加入生词本")).to_be_disabled()
    a.click("#final-close")
    a.click("#tab-learning")
    a.click("#learn-daily")
    expect(a.locator("#daily-count")).to_have_text("今日已练 0 条 · 到期 0 · 新材料 1")
    a.click("#daily-reveal")
    expect(a.locator("#daily-text")).to_contain_text("Synthetic memory cue")
    a.click('[data-rating="good"]')
    expect(a.locator("#daily-empty")).to_contain_text("下次复习时间")
    upcoming = store.material_request(dict(action="daily"))["upcoming"]
    assert upcoming
    rows[1].get_by_text("标为掌握", exact=True).click()
    expect(rows[1].get_by_text("✓ 已掌握")).to_be_visible()
    assert store.material_request(dict(action="daily"))["upcoming"] == upcoming


def check_totals(store, deleted):
    daily = store.material_request(dict(action="daily"))
    assert daily["reviewed"] == 1 and not daily["card"] and not daily["new"]
    assert (daily["upcoming"] is None) == deleted
    assert list(store.learning_counts()[0].values()) == [(1, 0)]
    word = store.material_request(dict(action="wordbooks", query="focus"))["items"][0]
    assert word["word"] == "focus" and word["known"] and word["saved"] != deleted


def remove(browser, origin, store):
    check_totals(store, False)
    a, b = library(browser, origin), library(browser, origin)
    for page in (a, b):
        page.click("#final-list button")
        expect(page.locator("#final-title")).to_contain_text("V2")
        expect(page.locator("#final-notes")).to_have_value("Synthetic memory cue")
    b.fill("#final-notes", "Unpublished draft")
    a.once("dialog", lambda dialog: dialog.accept())
    open_version_tools(a)
    a.click("#final-delete")
    expect(a.locator("#final-library")).to_be_visible()
    b.click("#final-save")
    expect(b.locator("#final-status")).to_contain_text("材料已被更新或删除")
    expect(b.locator("#final-notes")).to_have_value("Unpublished draft")
    a.click("#material-daily")
    expect(a.locator("#daily-count")).to_have_text("今日已练 1 条 · 到期 0 · 新材料 0")
    expect(a.locator("#daily-empty")).to_contain_text("还没有材料")
    a.click("#final-back")
    row = vocabulary(a)
    expect(row.get_by_text("✓ 已掌握")).to_be_visible()
    expect(row.get_by_text("加入生词本", exact=True)).to_be_enabled()
    check_totals(store, True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    executable = parser.parse_args().chromium
    with TemporaryDirectory() as tmp:
        for phase in (collect, remove):
            run(Path(tmp), executable, phase)
        with closing(TranslationStore(Path(tmp) / "data.db")) as reopened:
            check_totals(reopened, True)
        print("Vocabulary review, notes, mastery, restart and deletion passed")
