"""Exercise workbench navigation in Chromium with isolated local data."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import expect

from tools.check_web_practice import TranslationEngine, run, web_server


SOURCE = "# Release checklist\n\nVerify `backup.db` before moving the local database."
TARGET = "# 发布清单\n\n移动本地数据库前，检查 `backup.db`。"


def snapshot(page, folder, name):
    if folder:
        page.screenshot(path=folder / f"{name}.png", animations="disabled")


def check(browser, origin, store, screenshot_dir):
    for source, target in [
        ("Resilience matters during interruptions.", "发生中断时，恢复能力很重要。"),
        ("Keep a local backup.", "保留一份本地备份。"),
    ]:
        store.material_request(dict(action="save", kind="sentence", base=0, source_text=source, content=target))
    store.material_request(dict(action="save", kind="word", base=0, source_text="resilience", content="恢复能力"))

    for name, width, height, reviewed in [("1440", 1440, 900, 0), ("small", 920, 700, 1)]:
        page = browser.new_page(viewport={"width": width, "height": height})
        external = []

        def intercept(route):
            if route.request.url.startswith(origin + "/"):
                route.continue_()
            else:
                external.append(route.request.url)
                route.abort()

        page.route("**/*", intercept)
        page.goto(origin)
        nav = page.get_by_role("navigation", name="工作台导航")
        expect(nav).to_be_in_viewport()
        assert page.evaluate("document.documentElement.scrollWidth") == width
        learning = nav.get_by_role("button", name="学习")
        translate = nav.get_by_role("link", name="翻译")
        library = nav.get_by_role("button", name="资料库")
        page.locator("#source-input").fill(SOURCE)
        page.keyboard.press("Control+Enter")
        expect(page.locator("#gear1-prose code")).to_have_text("backup.db")
        page.evaluate("scrollTo(0, 0)")
        expect(page.locator("#submit-btn")).to_be_in_viewport(ratio=1)
        snapshot(page, screenshot_dir, "workbench-" + name)

        page.locator("#toggle-shelf-btn").click()
        expect(page.locator("#shelf-body")).to_be_hidden()
        learning.focus()
        page.keyboard.press("Enter")
        expect(page.locator("#tab-learning")).to_be_focused()
        expect(page.locator("#learn-daily")).to_be_in_viewport()
        expect(nav).to_be_in_viewport()
        expect(page.locator("#learn-count")).to_contain_text(f"{reviewed} /")
        if name == "1440":
            snapshot(page, screenshot_dir, "workbench-learning")

        page.locator("#learn-lookup").click()
        expect(page.locator("#ipa-word")).to_be_focused()
        page.locator("#ipa-word").fill("resilience")
        page.locator("#ipa-word").press("Enter")
        expect(page.locator("#ipa-result")).to_contain_text("恢复能力")
        learning.click()
        page.locator("#learn-daily").click()
        expect(page.locator("#daily-count")).to_contain_text(f"今日已练 {reviewed} 条")
        page.locator("#daily-reveal").click()
        if not reviewed:
            page.locator('[data-rating="good"]').click()
            expect(page.locator("#daily-count")).to_contain_text("今日已练 1 条")
        page.keyboard.press("Escape")
        expect(page.locator("#learn-daily")).to_be_focused()

        library.click()
        expect(page.get_by_role("dialog", name="个人材料库")).to_be_visible()
        expect(page.locator("#final-list button")).to_have_count(1)
        expect(page.locator("#final-list button")).to_contain_text("resilience")
        if name == "small":
            snapshot(page, screenshot_dir, "workbench-library")
        page.keyboard.press("Escape")
        expect(library).to_be_focused()
        translate.click()
        expect(page.locator("#main-content")).to_be_focused()
        expect(page.locator("#source-input")).to_have_value(SOURCE)
        expect(page.locator("#gear1-prose code")).to_have_text("backup.db")
        page.locator("#source-preview-btn").click()
        expect(page.locator("#source-preview code")).to_have_text("backup.db")
        learning.click()
        translate.click()
        expect(page.locator("#source-preview code")).to_have_text("backup.db")
        assert page.url.rstrip("/") == origin
        assert not external, external
        page.close()
        print(f"{width}×{height}: keyboard navigation, Markdown, lookup, daily progress and library")

    page = browser.new_page()
    page.add_init_script("""
        window.chrome.webview = new EventTarget();
        window.receiveFromDesktop = data =>
            window.chrome.webview.dispatchEvent(new MessageEvent("message", {data}));
    """)
    page.goto(origin + "/#materials")
    expect(page.locator("#final-list button")).to_have_count(2)
    page.locator("#final-close").click()
    page.evaluate("source => window.receiveFromDesktop({mode: 'study', source})", SOURCE)
    page.locator("#nav-learn").click()
    page.locator("#nav-translate").click()
    expect(page.locator("#source-input")).to_have_value(SOURCE)
    assert page.evaluate("location.hash") == "#materials"
    page.goto(origin + "/static/desktop.html")
    expect(page.get_by_role("navigation", name="工作台导航")).to_have_count(0)
    print("Legacy #materials deep link, WebView2 message simulation and separate desktop reader")


def word_fixture(word):
    assert word == "resilience"
    return {"word": word, "readings": [], "meaning": "恢复能力"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with (TemporaryDirectory() as folder, patch.object(Path, "home", return_value=Path(folder)),
          patch.object(TranslationEngine, "_run_turn", return_value=(TARGET, {}, "fixture")),
          patch.object(web_server.pronunciation, "lookup", side_effect=word_fixture),
          patch.object(web_server.phonetics, "transcribe", return_value=[])):
        run(Path(folder), args.chromium, lambda browser, origin, store: check(browser, origin, store, args.screenshots))
