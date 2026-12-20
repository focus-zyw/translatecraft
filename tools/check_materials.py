"""Run python -m tools.check_materials with Chrome and Playwright. No model calls."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from tools.check_harper import translation
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.web_server import WorkbenchServer


def check(page, origin):
    page.set_default_timeout(12000)
    page.route("**/api/translate/stream", translation)
    page.goto(origin)
    page.fill("#source-input", "她每天步行上学。")
    page.click("#submit-btn")
    page.click("#final-create")
    draft = page.locator("#final-text")
    expect(draft).to_have_value("This is a sentance.")
    page.click("#final-close")
    page.click("#upgrade-gear2-btn")
    second = page.locator(".variant-card").nth(1)
    second.locator(".proof-mark").click()
    second.locator(".proof-detail button").first.click()
    second.locator(".final-variant").click()
    expect(draft).to_have_value("She goes to school.")
    expect(page.locator("#final-before del")).to_have_text("go")
    expect(page.locator("#final-after ins")).to_have_text("goes")
    page.click("#final-save")
    expect(page.locator("#final-title")).to_contain_text("V1")
    page.click("#final-save")
    expect(page.locator("#final-status")).to_contain_text("未重复保存")
    draft.fill("She walks to school every day.")
    page.click("#final-save")
    expect(page.locator("#final-title")).to_contain_text("V2")
    page.click("#final-close")
    page.reload()
    page.click("#tab-history")
    page.click("#final-open")
    page.fill("#final-query", "GOES")
    page.click("#final-list button")
    expect(draft).to_have_value("She walks to school every day.")
    expect(page.locator("#final-right")).to_have_value("1")
    expect(page.locator("#final-status")).to_contain_text("关键词命中 V1")
    page.select_option("#final-left", "2")
    page.select_option("#final-right", "1")
    expect(page.locator("#final-after")).to_have_text("She goes to school.")
    page.set_viewport_size({"width": 375, "height": 812})
    assert page.locator("#final-dialog").evaluate("el => el.clientWidth === el.scrollWidth")
    page.once("dialog", lambda d: d.accept())
    page.click("#final-restore")
    expect(page.locator("#final-title")).to_contain_text("V3")
    expect(draft).to_have_value("She goes to school.")
    with page.expect_download() as exported:
        page.click("#final-export")
    versions = json.loads(exported.value.path().read_text(encoding="utf-8"))["versions"]
    assert [v["version"] for v in versions] == [3, 2, 1]
    assert versions[0]["generated"] == "She go to school."
    assert versions[0]["restored_from"] == 1
    page.select_option("#final-right", "2")
    expect(page.locator("#final-after")).to_have_text("She walks to school every day.")
    page.once("dialog", lambda d: d.accept())
    page.click("#final-delete")
    expect(page.locator("#final-status")).to_contain_text("未找到匹配的定稿")
    page.fill("#final-query", "")
    expect(page.locator("#final-status")).to_contain_text("还没有定稿")
    page.click("#final-close")
    check_books(page)


def check_books(page):
    sentence = "The application will regain focus."
    page.set_viewport_size({"width": 1200, "height": 960})
    page.fill("#source-input", sentence)
    page.click("#material-sentence")
    expect(page.locator("#final-source")).to_have_text(sentence)
    page.fill("#final-text", "应用程序将重新获得焦点。")
    page.click("#final-save")
    expect(page.locator("#final-title")).to_have_text("例句本 · V1")
    page.locator("#final-source").evaluate("""el => {
        const i = el.textContent.indexOf("regain");
        window.getSelection().setBaseAndExtent(el.firstChild, i, el.firstChild, i + 12);
    }""")
    page.click('[data-extract="expression"]')
    expect(page.locator("#final-source")).to_have_text("regain focus")
    expect(page.locator("#final-context")).to_have_value(sentence)
    page.fill("#final-text", "重新获得焦点")
    page.fill("#final-notes", "窗口切换")
    page.click("#final-save")
    expect(page.locator("#final-title")).to_have_text("表达库 · V1")
    page.fill("#final-notes", "应用前台")
    page.click("#final-save")
    expect(page.locator("#final-title")).to_have_text("表达库 · V2")
    page.click("#final-back")
    page.fill("#final-query", "窗口切换")
    page.click("#final-list button")
    expect(page.locator("#final-right")).to_have_value("1")
    page.once("dialog", lambda d: d.accept())
    page.click("#final-restore")
    expect(page.locator("#final-notes")).to_have_value("窗口切换")
    page.click("#final-close")
    page.locator("#source-input").evaluate("el => { el.focus(); el.setSelectionRange(21, 33); }")
    page.click("#material-expression")
    expect(page.locator("#final-title")).to_have_text("表达库 · V3")
    expect(page.locator("#final-notes")).to_have_value("窗口切换")
    page.click("#final-close")
    page.fill("#ipa-word", "focus")
    page.press("#ipa-word", "Enter")
    page.wait_for_selector("#ipa-result .ipa-pair", timeout=30000)
    page.click("#ipa-result .ipa-save-word")
    expect(page.locator("#final-title")).to_have_text("新建生词")
    assert page.input_value("#final-us") and page.input_value("#final-uk")
    page.fill("#final-context", sentence)
    page.click("#final-save")
    expect(page.locator("#final-title")).to_have_text("生词本 · V1")
    page.reload()
    page.set_viewport_size({"width": 375, "height": 812})
    page.click("#material-open")
    page.click("#final-list button")
    expect(page.locator("#final-context")).to_have_value(sentence)
    assert page.locator("#final-dialog").evaluate("el => el.clientWidth === el.scrollWidth")
    page.click("#final-back")
    page.click('[data-kind="sentence"]')
    expect(page.locator("#final-list button")).to_have_count(1)
    page.fill("#material-key", "It works.")
    page.press("#material-key", "Enter")
    expect(page.locator("#final-source")).to_have_text("It works.")
    page.click("#final-save")
    expect(page.locator("#final-title")).to_have_text("例句本 · V1")
    page.click("#final-back")
    page.click("#material-daily")
    expect(page.locator("#daily-reveal")).to_be_visible()
    expect(page.locator("#daily-answer")).to_be_hidden()
    expect(page.locator("#daily-ratings")).to_be_hidden()
    page.click("#daily-reveal")
    expect(page.locator('[data-rating="again"]')).to_contain_text("10 分钟后")
    assert page.locator("#final-dialog").evaluate("el => el.clientWidth === el.scrollWidth")
    page.click('[data-rating="good"]')
    expect(page.locator("#daily-count")).to_contain_text("今日已练 1 条")
    page.click("#final-close")
    page.reload()
    page.click("#tab-learning")
    page.click("#learn-daily")
    expect(page.locator("#daily-count")).to_contain_text("今日已练 1 条")
    page.click("#daily-reveal")
    page.click("#daily-edit")
    expect(page.locator("#final-editor")).to_be_visible()


def main():
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp)
        cfg = AppConfig(glossary_path=root / "glossary.json", db_path=root / "test.db", web_port=0)
        engine = TranslationEngine(cfg)
        server = WorkbenchServer(cfg, engine, port=0, icon_path=root / "tc.ico")
        origin = server.start()
        try:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            check(browser.new_page(), origin)
            browser.close()
        finally:
            server.stop()
            engine.close()


if __name__ == "__main__":
    main()
