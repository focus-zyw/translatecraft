"""Run with python -m tools.check_harper (Playwright and local Chrome required)."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from tests.test_reading_tutor import _make_engine
from translatecraft.web_server import WorkbenchServer


def translation(route):
    request = route.request.post_data_json
    variants = [
        {"index": str(i), "label": "Version", "text": text}
        for i, text in enumerate(["This is a sentance.", "She go to school.", "It is is fine."], 1)
    ]
    result = {
        "direction": "zh2en", "source_text": request["text"], "gear": request["gear"],
        "translation": variants[0]["text"], "variants": variants if request["gear"] == 2 else [],
        "model": "fixture",
    }
    route.fulfill(body=json.dumps({"type": "result", "result": result}) + "\n",
                  content_type="application/x-ndjson")


def check(page, origin, workers):
    page.route("**/api/translate/stream", translation)
    page.goto(origin)
    source = page.locator("#source-input")
    original = "This is a sentance. She go to school. It is is fine. Use `mispeling`."
    source.fill(original)
    chips = page.locator("#proof-source .proof-chip")
    expect(chips).to_have_text(["sentance", "go", "is is"], timeout=15000)
    rect = page.locator("#proof-overlay .proof-mark").first.bounding_box()
    page.mouse.click(rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2)
    page.locator("#proof-source .proof-detail button").first.click()
    assert source.input_value().startswith("This is a sentence.")
    panel = page.locator("#proof-source")
    panel.get_by_text("全部接受（2）").click()
    expect(source).to_have_value("This is a sentence. She goes to school. It is fine. Use `mispeling`.")
    panel.get_by_text("撤销修改").click()
    expect(source).to_have_value(original.replace("sentance", "sentence"))
    panel.get_by_text("撤销修改").click()
    expect(source).to_have_value(original)
    chips.first.click()
    panel.get_by_text("忽略", exact=True).click()
    panel.get_by_text("全部接受（2）").click()
    expect(source).to_have_value("This is a sentance. She goes to school. It is fine. Use `mispeling`.")
    long_text = "It is is fine.\n\n" * 40
    source.fill(long_text)
    source.evaluate("el => el.setSelectionRange(14, 14)")
    panel.get_by_text("全部接受（40）").click()
    expect(source).to_have_value("It is fine.\n\n" * 40)
    assert source.evaluate("el => el.selectionStart === 11 && el.selectionEnd === 11")
    panel.get_by_text("撤销修改").click()
    expect(source).to_have_value(long_text)
    assert source.evaluate("el => el.selectionStart === 14 && el.selectionEnd === 14")
    source.fill("我喜欢英语。")
    expect(panel).to_be_hidden()
    page.click("#submit-btn")
    page.click("#gear1-prose .proof-mark")
    page.locator("#proof-result .proof-detail button").first.click()
    expect(page.locator("#gear1-prose")).to_have_text("This is a sentence.")
    page.locator("#proof-result").get_by_text("撤销修改").click()
    expect(page.locator("#gear1-prose")).to_have_text("This is a sentance.")
    page.click("#upgrade-gear2-btn")
    expect(page.locator(".variant-card .proof-mark")).to_have_count(3)
    row = page.locator(".variant-card").nth(1)
    row.locator(".proof-mark").click()
    row.get_by_text("AI 中文解释").click()
    expect(page.locator("#tutor-thread")).to_contain_text("whose")
    assert any("She go to school." in p and "goes" in p and "中文" in p
               for worker in workers for p in worker.prompts)
    row.locator(".proof-detail button").first.click()
    expect(row.locator(".variant-body")).to_have_text("She goes to school.")
    expect(page.locator(".variant-body").first).to_contain_text("sentance")
    first = page.locator(".variant-card").first
    first.get_by_text("全部接受（1）").click()
    row.get_by_text("撤销修改").click()
    expect(row.locator(".variant-body")).to_have_text("She go to school.")
    expect(first.locator(".variant-body")).to_have_text("This is a sentence.")
    check_preferences(page, source, chips)
    source.fill("This is a sentance.")
    expect(chips).to_have_count(1)
    page.evaluate("""() => {
        document.querySelector('#dnt-input').value = 'sentance';
        document.querySelector('#dnt-form').requestSubmit();
    }""")
    expect(page.locator("#dnt-list")).to_contain_text("sentance")
    expect(page.locator("#proof-source .proof-summary")).to_contain_text("未发现")
    page.evaluate("document.querySelector('#set-proof').click()")
    expect(page.locator("#proof-source")).to_be_hidden()
    page.reload()
    expect(page.locator("#set-proof")).not_to_be_checked()


def check_preferences(page, source, chips):
    sample = "The color of this colour is gray. I like Zzzyyxx."
    source.fill(sample)
    expect(chips).to_have_text(["colour", "Zzzyyxx"])
    chips.last.click()
    page.get_by_text("加入个人词典", exact=True).click()
    expect(chips).to_have_text(["colour"])
    page.click("#tab-settings")
    page.select_option("#proof-dialect", "uk")
    expect(chips).to_have_text(["color", "gray"])
    page.reload()
    source.fill(sample)
    expect(chips).to_have_text(["color", "gray"], timeout=15000)
    page.click("#tab-settings")
    expect(page.locator("#proof-dialect")).to_have_value("uk")
    page.get_by_role("button", name="移除 Zzzyyxx").click()
    expect(chips).to_have_text(["color", "gray", "Zzzyyxx"])
    page.fill("#proof-word", "Zzzyyxx")
    page.click("#proof-add button")
    expect(chips).to_have_text(["color", "gray"])
    page.select_option("#proof-dialect", "us")
    expect(chips).to_have_text(["colour"])


def main():
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        workers = []
        engine = _make_engine(tmp, workers)
        server = WorkbenchServer(engine.config, engine, port=0, icon_path=Path(tmp) / "tc.ico")
        origin = server.start()
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            check(browser.new_page(), origin, workers)
            browser.close()
        finally:
            server.stop()
            engine.close()


if __name__ == "__main__":
    main()
