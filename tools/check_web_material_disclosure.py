"""Check the material editor and its on-demand version tools in real Chromium."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import expect

from tools.check_web_navigation import snapshot
from tools.check_web_practice import TranslationEngine, run, web_server


def hold_revision(page):
    page.evaluate("""() => {
      const send = window.fetch;
      window.fetch = async (...args) => {
        const response = await send(...args);
        if (args[0] === '/api/materials/edit' && JSON.parse(args[1].body).action === 'revision'
            && !window.releaseRevision) {
          await new Promise(resolve => window.releaseRevision = resolve);
        }
        return response;
      };
    }""")


def check(browser, origin, store, screenshots):
    for width, height, word, reviewed in [(1440, 900, "resilience", 0), (800, 600, "feedback", 1)]:
        page = browser.new_page(viewport={"width": width, "height": height}, accept_downloads=True)
        outside, revisions = [], []

        def intercept(route):
            if not route.request.url.startswith(origin + "/"):
                outside.append(route.request.url)
                route.abort()
                return
            if route.request.url.endswith("/api/materials/edit") and route.request.post_data_json["action"] == "revision":
                revisions.append(route.request.post_data_json["version"])
            route.continue_()

        page.route("**/*", intercept)
        page.goto(origin)
        page.locator("#source-input").fill("An unsaved workbench draft.")
        page.locator("#nav-learn").click()
        page.locator("#learn-lookup").click()
        page.locator("#ipa-word").fill(word)
        page.locator("#ipa-word").press("Enter")
        collect = page.locator("#ipa-result .ipa-save-word")
        collect.click()
        dialog, title = page.locator("#final-dialog"), page.locator("#final-title")
        save, note = page.locator("#final-save"), page.locator("#final-notes")
        history = page.locator("#final-versions")
        toggle, status = page.locator("#final-version-summary"), page.locator("#final-status")
        unsaved = page.locator("#final-draft-state")

        expect(page.locator("#final-source")).to_have_text(word)
        expect(title).to_be_focused()
        expect(save).to_be_in_viewport(ratio=1)
        expect(toggle).to_be_hidden()
        note.fill("First note.")
        expect(unsaved).to_be_visible()
        page.locator("#final-dialog").evaluate("el => el.scrollTop = el.scrollHeight")
        expect(save).to_be_in_viewport(ratio=1)
        save.press("Enter")
        expect(status).to_have_text("已保存 V1")
        expect(title).to_be_focused()
        expect(unsaved).to_be_hidden()
        expect(save).to_be_in_viewport(ratio=1)
        assert not history.evaluate("(el) => el.open")
        expect(page.locator("#final-export")).to_be_hidden()
        expect(page.locator("#final-delete")).to_be_hidden()
        print(f"{width}×{height} V1:", dialog.evaluate("""el => ({
            clientHeight: el.clientHeight, scrollHeight: el.scrollHeight,
            disclosureHeight: Math.round(el.querySelector('details').getBoundingClientRect().height),
            saveY: Math.round(el.querySelector('#final-save').getBoundingClientRect().y),
            focus: document.activeElement.id
          })"""), flush=True)
        snapshot(page, screenshots, f"material-after-{width}")

        note.fill("Second note.")
        expect(unsaved).to_be_visible()
        save.click()
        expect(status).to_have_text("已保存 V2")
        expect(unsaved).to_be_hidden()
        assert not history.evaluate("(el) => el.open")
        assert revisions == []
        toggle.press("Enter")
        expect(toggle).to_be_focused()
        expect(page.locator("#final-export")).to_be_visible()
        with page.expect_download() as downloaded:
            page.locator("#final-export").click()
        exported = json.loads(downloaded.value.path().read_text(encoding="utf-8"))["versions"]
        assert [revision["notes"] for revision in exported] == ["Second note.", "First note."]

        hold_revision(page)
        page.locator("#final-right").select_option("1")
        page.wait_for_function("() => !!window.releaseRevision")
        toggle.press("Space")
        assert not history.evaluate("(el) => el.open")
        page.evaluate("releaseRevision()")
        expect(page.locator("#final-after")).to_have_text("")
        toggle.press("Enter")
        expect(page.locator("#final-after")).to_contain_text("First note.")
        assert revisions == [1, 1], revisions
        if width == 1440:
            page.locator("#final-restore").scroll_into_view_if_needed()
            snapshot(page, screenshots, "material-history-open")

        note.fill("Unsaved note.")
        page.once("dialog", lambda prompt: prompt.dismiss())
        page.keyboard.press("Escape")
        expect(note).to_have_value("Unsaved note.")
        page.once("dialog", lambda prompt: prompt.dismiss())
        page.locator("#final-back").click()
        expect(note).to_have_value("Unsaved note.")
        page.once("dialog", lambda prompt: prompt.dismiss())
        page.locator("#final-delete").click()
        expect(title).to_have_text("生词本 · V2")
        page.locator("#final-right").select_option("1")
        page.once("dialog", lambda prompt: prompt.accept())
        page.locator("#final-restore").click()
        expect(status).to_have_text("已恢复为 V3")
        expect(title).to_be_focused()
        expect(note).to_have_value("First note.")
        expect(unsaved).to_be_hidden()
        assert history.evaluate("(el) => el.open")

        page.locator("#final-study-word").click()
        expect(page.locator("#daily-count")).to_contain_text(f"今日已练 {reviewed} 条")
        expect(page.locator("#daily-source")).to_have_text(word)
        page.locator("#daily-reveal").click()
        page.locator("#daily-edit").click()
        expect(note).to_have_value("First note.")
        assert not history.evaluate("(el) => el.open")
        page.locator("#final-study-word").click()
        page.locator("#daily-reveal").click()
        expect(page.locator("#daily-text")).to_contain_text("First note.")
        page.locator('[data-rating="good"]').click()
        expect(page.locator("#daily-count")).to_contain_text(f"今日已练 {reviewed + 1} 条")
        page.keyboard.press("Escape")
        expect(collect).to_be_focused()
        expect(page.locator("#source-input")).to_have_value("An unsaved workbench draft.")
        assert not outside, outside
        page.close()
        print(f"{width}×{height}: V1/V2, export, canceled read, restore, drafts and review passed")

    page = browser.new_page(viewport={"width": 375, "height": 540})
    page.goto(origin)
    page.locator("#nav-library").click()
    page.locator('#material-kinds [data-kind="mistake"]').click()
    page.locator("#material-key").fill("He run.")
    page.locator("#material-key").press("Enter")
    page.locator("#final-text").fill("He runs.")
    page.locator("#final-save").click()
    expect(page.locator("#final-status")).to_have_text("已保存 V1")
    page.locator("#final-version-summary").press("Space")
    page.evaluate("""() => {
      const draft = document.querySelector("#final-text");
      draft.value = "She runs.";
      draft.dispatchEvent(new Event("input", {bubbles: true}));
      document.querySelector("#final-version-summary").click();
    }""")
    expect(page.locator("#mistake-after")).to_have_text("She runs.")
    page.locator("#final-text").focus()
    assert page.locator("#final-text").evaluate("""el => {
      const box = el.getBoundingClientRect();
      return document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2) === el;
    }""")
    page.close()
    print("375×540: keyboard focus stays visible and closing history keeps the mistake preview current")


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
