"""Exercise the study books against real local parsers and a deterministic tutor."""
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from tests.test_reading_tutor import _TutorFakeWorker, EN_SENTENCE
from tools.check_harper import translation
from tools.check_web_versions import open_version_tools
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.web_server import WorkbenchServer


def check(page, origin):
    page.set_default_timeout(20000)
    page.route("**/api/translate/stream", translation)
    page.goto(origin)

    def save(expected):
        page.click("#final-save")
        expect(page.locator("#final-title")).to_have_text(expected)
        page.click("#final-close")

    source = page.locator("#source-input")
    source.fill("The engineer who designed the system left.")
    page.click("#grammar-btn")
    page.click("#grammar-save")
    page.wait_for_selector("#final-editor")
    assert "主语" in page.input_value("#final-text")
    save("语法本 · V1")
    page.locator("#clause-list button").first.click()
    page.click("#clause-card .save-study")
    page.wait_for_selector("#final-editor")
    assert "先行词" in page.input_value("#final-text")
    save("语法本 · V1")
    page.click("#syntax-structure")
    page.locator(".syntax-node").filter(has_text="宾语the system").click()
    page.click("#syntax-save")
    page.wait_for_selector("#final-editor")
    assert "the system" in page.input_value("#final-text")
    save("语法本 · V1")
    source.fill("Had I known the truth, I would have helped.")
    page.click("#grammar-btn")
    page.locator("#syntax-patterns button").filter(has_text="虚拟语气").click()
    page.click("#syntax-explanation .save-study")
    page.wait_for_selector("#final-editor")
    assert "假设结果" in page.input_value("#final-text")
    save("语法本 · V1")
    source.fill(EN_SENTENCE)
    page.click("#tutor-analyze-btn")
    page.click("#tutor-save")
    expect(page.locator("#material-ai-body")).to_contain_text("调度器")
    save("语法本 · V1")
    page.fill("#tutor-question", "whose 指什么？")
    page.click("#tutor-send-btn")
    page.click("#tutor-thread .save-study")
    expect(page.locator("#material-ai-body")).to_contain_text("jobs")
    save("语法本 · V1")

    source.fill("This is a sentance. She go to school.")
    page.locator("#proof-source .proof-chip").filter(has_text="go").click()
    detail = page.locator("#proof-source .proof-detail")
    detail.get_by_text("加入错题本").click()
    expect(page.locator("#final-source")).to_have_text("She go to school.")
    expect(page.locator("#mistake-after ins")).to_have_text("goes")
    page.fill("#final-notes", "注意第三人称")
    save("错题本 · V1")
    expect(source).to_have_value("This is a sentance. She go to school.")
    detail.get_by_text("AI 中文解释").click()
    page.get_by_text("连同解释加入错题本").click()
    expect(page.locator("#final-notes")).to_have_value("注意第三人称")
    expect(page.locator("#material-ai-body")).to_contain_text("jobs")
    save("错题本 · V2")
    source.fill("她去上学。")
    page.click("#submit-btn")
    page.click("#upgrade-gear2-btn")
    row = page.locator(".variant-card").nth(1)
    row.locator(".proof-mark").click()
    row.get_by_text("加入错题本").click()
    expect(page.locator("#final-title")).to_have_text("错题本 · V2")
    page.click("#final-close")
    page.reload()
    page.set_viewport_size({"width": 375, "height": 812})
    page.click("#material-open")
    page.click('[data-kind="grammar"]')
    expect(page.locator("#final-list button")).to_have_count(6)
    page.click('[data-kind="mistake"]')
    page.fill("#final-query", "jobs")
    expect(page.locator("#final-status")).to_contain_text("按最近修改")
    page.click("#final-list button")
    page.wait_for_selector("#final-editor")
    expect(page.locator("#material-ai")).to_be_visible()
    assert page.locator("#final-dialog").evaluate("el => el.clientWidth === el.scrollWidth")
    open_version_tools(page)
    page.select_option("#final-right", "1")
    page.once("dialog", lambda d: d.accept())
    page.click("#final-restore")
    expect(page.locator("#final-title")).to_have_text("错题本 · V3")
    expect(page.locator("#material-ai")).to_be_hidden()


def main():
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp)
        cfg = AppConfig(glossary_path=root / "glossary.json", db_path=root / "test.db", web_port=0)
        engine = TranslationEngine(cfg, worker_factory=_TutorFakeWorker)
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
