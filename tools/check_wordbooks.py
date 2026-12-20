"""Run python -m tools.check_wordbooks with Playwright and Chrome."""
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.web_server import WorkbenchServer


def check(page, origin):
    page.goto(origin)
    page.click("#material-open")
    page.click("#material-books")
    expect(page.locator("#books-list article")).to_have_count(20)
    page.click("#books-next")
    expect(page.locator("#books-page")).to_contain_text("第 2 /")
    page.fill("#books-number", "4")
    page.press("#books-number", "Enter")
    expect(page.locator("#books-page")).to_contain_text("第 4 /")
    page.fill("#books-query", "significant")
    first = page.locator("#books-list article").first
    expect(first.locator("strong")).to_have_text("significant")
    first.get_by_text("标为掌握").click()
    expect(page.locator("#books-stats progress[value='1']")).to_have_count(6)
    expect(page.locator('[data-exam="all"] b')).to_have_text("<0.01%")
    page.click('[data-exam="ielts"]')
    expect(page.locator('[data-exam="ielts"]')).to_have_attribute("aria-pressed", "true")
    first.get_by_text("加入生词本").click()
    expect(first.get_by_text("已加入生词本")).to_be_disabled()
    page.click("#final-back")
    expect(page.locator("#final-list button")).to_contain_text("significant")
    page.reload()
    page.set_viewport_size({"width": 375, "height": 812})
    page.click("#tab-learning")
    page.click("#learn-books")
    page.select_option("#books-state", "known")
    expect(page.locator("#books-list article")).to_have_count(1)
    for selector in ("#final-dialog", "#books-list"):
        assert page.locator(selector).evaluate("el => el.scrollWidth === el.clientWidth")
    page.click('[data-exam="cet6"]')
    expect(page.locator('[data-exam="cet6"]')).to_have_attribute("aria-pressed", "true")
    first.get_by_text("已掌握").click()
    expect(page.locator("#books-list article")).to_have_count(0)
    expect(page.locator("#books-stats progress[value='0']")).to_have_count(6)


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
