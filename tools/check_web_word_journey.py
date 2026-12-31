"""Exercise the learning-to-dictionary-to-review journey in real Chromium."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import expect

from tools.check_web_navigation import snapshot
from tools.check_web_practice import TranslationEngine, run, web_server


DRAFT = "Unsaved workbench draft."


def check(browser, origin, store, screenshots):
    for width, height, word, definition, reviewed in [
        (1440, 900, "resilience", "恢复力", 0),
        (800, 600, "feedback", "反馈", 1),
    ]:
        page = browser.new_page(viewport={"width": width, "height": height})
        external = []

        def local_only(route):
            if route.request.url.startswith(origin + "/"):
                route.continue_()
            else:
                external.append(route.request.url)
                route.abort()

        page.route("**/*", local_only)
        page.goto(origin)
        page.locator("#source-input").fill(DRAFT)
        field = page.locator("#ipa-word")
        meaning = page.locator("#ipa-result .ipa-meaning")
        result_action = page.locator("#ipa-result .ipa-save-word")
        daily = page.locator("#learn-daily")
        books = page.locator("#learn-books")
        review = page.locator("#final-study-word")
        editor = page.get_by_role("dialog")
        nav = page.get_by_role("navigation", name="工作台导航")

        # Direct query while the form is near or beyond the bottom of the viewport.
        field.fill(word)
        field.press("Enter")
        expect(meaning).to_contain_text(definition)
        expect(meaning).to_be_in_viewport(ratio=1)
        expect(field).to_be_focused()
        meaning_y = meaning.bounding_box()["y"]
        assert meaning_y > nav.bounding_box()["height"]
        snapshot(page, screenshots, f"lookup-after-{width}")

        nav.get_by_role("button", name="学习").click()
        expect(daily).to_be_in_viewport(ratio=1)
        expect(books).to_be_in_viewport(ratio=1)
        books.click()
        expect(editor).to_have_accessible_name("词书中心")
        page.keyboard.press("Escape")
        expect(books).to_be_focused()
        page.locator("#learn-lookup").click()
        expect(field).to_be_focused()
        # The distinct selection tool still opens the manual route for a multi-word draft.
        page.get_by_role("button", name="收录选词", exact=True).click()
        expect(page.locator("#material-key")).to_be_focused()
        expect(page.locator("#material-key")).to_have_value("")
        page.keyboard.press("Escape")
        field.press("Enter")
        expect(meaning).to_be_in_viewport(ratio=1)
        page.keyboard.press("Tab")
        expect(page.get_by_role("button", name="查询", exact=True)).to_be_focused()
        page.keyboard.press("Tab")
        expect(result_action).to_be_focused()
        page.keyboard.press("Enter")
        expect(page.locator("#final-source")).to_have_text(word)
        expect(page.locator("#final-text")).to_have_value(meaning.inner_text())
        expect(review).to_be_hidden()
        note = page.locator("#final-notes")
        note.fill("Synthetic study note.")
        page.locator("#final-save").click()
        expect(page.locator("#final-status")).to_have_text("已保存 V1")
        expect(review).to_be_in_viewport(ratio=1)
        if not reviewed:
            snapshot(page, screenshots, "word-saved-after")

        note.fill("Keep this unsaved draft.")
        page.once("dialog", lambda prompt: prompt.dismiss())
        review.click()
        expect(note).to_have_value("Keep this unsaved draft.")
        expect(editor).to_have_accessible_name("生词本 · V1")
        note.fill("Synthetic study note.")
        review.click()
        expect(editor).to_have_accessible_name("每日复习")
        expect(page.locator("#daily-source")).to_have_text(word)
        expect(page.locator("#daily-reveal")).to_be_focused()
        expect(page.locator("#daily-count")).to_contain_text(f"今日已练 {reviewed} 条")
        page.locator("#daily-reveal").press("Enter")
        expect(page.locator("#daily-text")).to_contain_text("Synthetic study note.")
        page.locator('[data-rating="good"]').click()
        expect(page.locator("#daily-count")).to_contain_text(f"今日已练 {reviewed + 1} 条")
        page.keyboard.press("Escape")
        expect(result_action).to_be_focused()
        nav.get_by_role("button", name="学习").click()
        daily.click()
        expect(page.locator("#daily-count")).to_contain_text(f"今日已练 {reviewed + 1} 条")
        page.keyboard.press("Escape")
        nav.get_by_role("link", name="翻译").click()
        expect(page.locator("#source-input")).to_have_value(DRAFT)
        assert not external, external
        assert page.evaluate("document.documentElement.scrollWidth") == width
        page.close()
        print(f"{width}×{height}: meaning at y={meaning_y:.0f}, keyboard collection, note, review and return passed")

    page = browser.new_page(viewport={"width": 800, "height": 600})
    page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin + "/") else route.abort())
    page.goto(origin)
    pending = []
    page.route("**/api/phonetics", lambda route: pending.append(route))
    save = page.locator("#ipa-result .ipa-save-word")
    for word, dialog_open in [("focus", False), ("clarity", True)]:
        field = page.locator("#ipa-word")
        field.fill(word)
        with page.expect_request("**/api/phonetics"):
            field.press("Enter")
        page.keyboard.press("Tab")
        page.keyboard.press("Tab")
        expect(save).to_be_focused()
        if dialog_open:
            page.keyboard.press("Enter")
            expect(page.locator("#final-source")).to_have_text(word)
        pending.pop().continue_()
        expect(page.locator("#ipa-result .ipa-pair")).to_have_count(1)
        if dialog_open:
            page.keyboard.press("Escape")
        expect(save).to_be_focused()
    page.close()
    print("Delayed phonetics preserves both keyboard focus and the dialog opener")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with (TemporaryDirectory() as folder, patch.object(Path, "home", return_value=Path(folder)),
          patch.object(TranslationEngine, "_run_turn", side_effect=AssertionError("unexpected model call")),
          patch.object(web_server.phonetics, "transcribe", side_effect=lambda word: [{"text": word}])):
        run(Path(folder), args.chromium, lambda browser, origin, store: check(browser, origin, store, args.screenshots))
