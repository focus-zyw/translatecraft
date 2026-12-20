"""Run python -m tools.check_pronunciation with the phonetics extra, Playwright and Chrome."""

from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from tests.test_reading_tutor import _make_engine
from translatecraft.web_server import WorkbenchServer


def check(page, origin):
    page.set_default_timeout(20000)
    page.goto(origin)
    source = page.locator("#source-input")
    source.fill("Quorblax and getHTTPResponse use ScriptableObject.")
    page.wait_for_selector("#proof-source .proof-summary")
    source.hover(position={"x": 55, "y": 32})
    expect(page.locator("#ipa-card .ipa-source")).to_have_text(
        ["eSpeak NG（推测）"] * 2, timeout=20000)
    page.click("#ipa-card .ipa-custom")
    expect(page.locator("#ipa-entry")).to_have_value("Quorblax")
    page.fill("#ipa-uk", "/kwɔːblaks/")
    page.click("#ipa-edit button[type=submit]")
    page.wait_for_selector("#ipa-entries strong")
    page.click("#ipa-dictionary-close")

    page.click("#ipa-sentence-btn")
    cells = page.locator(".ipa-cell")
    expect(cells.first.locator(".ipa-personal")).to_have_count(1)
    expect(cells.first.locator(".ipa-predicted")).to_have_count(1)
    cells.nth(2).click()
    expect(page.locator("#ipa-result .ipa-parts")).to_have_text("get · HTTP · Response")
    cells.nth(4).click()
    page.click("#ipa-result .ipa-breakdown summary")
    part = page.locator("#ipa-result .ipa-part").first
    expect(part).to_contain_text("eSpeak NG")
    part.locator("button").click()
    expect(page.locator("#ipa-entry")).to_have_value("Scriptable")
    page.fill("#ipa-us", "ˈskɹɪptəbəl")
    page.click("#ipa-edit button[type=submit]")
    page.click("#ipa-dictionary-close")
    expect(cells.nth(4).locator(".ipa-personal")).to_have_count(1)
    expect(page.locator("#ipa-result .ipa-source").first).to_have_text("个人词典 + Misaki")
    page.click("#ipa-result .ipa-custom")
    page.fill("#ipa-us", "test")
    page.click("#ipa-edit button[type=submit]")
    page.click("#ipa-dictionary-close")
    expect(cells.nth(4).locator("[data-dialect=us]")).to_have_text("test")

    page.reload()
    page.set_viewport_size({"width": 375, "height": 812})
    page.fill("#ipa-word", "ScriptableObject")
    page.press("#ipa-word", "Enter")
    page.wait_for_selector("#ipa-result .ipa-parts")
    expect(page.locator("#ipa-result .ipa-source").first).to_have_text("个人词典")
    page.click("#ipa-dictionary-btn")
    dialog = page.locator("#ipa-dictionary")
    assert dialog.evaluate("el => el.clientWidth === el.scrollWidth")
    item = page.locator("#ipa-entries > div").filter(has_text="ScriptableObject")
    item.locator(".btn-subtle").click()
    expect(page.locator("#ipa-us")).to_have_value("test")
    item.locator(".btn-ghost").click()
    page.click("#ipa-dictionary-close")
    expect(page.locator("#ipa-result .ipa-source").first).to_have_text("个人词典 + Misaki")


def main():
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        engine = _make_engine(tmp)
        server = WorkbenchServer(engine.config, engine, port=0, icon_path=Path(tmp) / "tc.ico")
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
