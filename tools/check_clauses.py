"""Run python -m tools.check_clauses with Playwright, Chrome and en_core_web_sm."""
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from tests.test_reading_tutor import _make_engine
from translatecraft.web_server import WorkbenchServer


def check(page, origin):
    page.set_default_timeout(20000)
    page.goto(origin)
    source = page.locator("#source-input")
    source.fill("I know that the engineer who designed the system left because he was unhappy. "
                "The book that I read was good.")
    page.click("#grammar-btn")
    buttons = page.locator("#clause-list button")
    expect(buttons).to_have_count(4, timeout=20000)
    card = page.locator("#clause-card")
    page.locator("#grammar-text .clause-word", has_text="who").click()
    expect(card).to_contain_text("不可直接省略")
    expect(page.locator('[data-focus="antecedent"]')).to_have_text(["the", "engineer"])
    expect(page.locator('[data-focus="link"]')).to_have_text("who")
    buttons.first.click()
    expect(card.locator("p")).to_have_text("that the engineer who designed the system left because he was unhappy")
    expect(page.locator('[data-focus="antecedent"]')).to_have_count(0)
    page.click("#grammar-core")
    expect(card).to_be_hidden()
    page.click("#grammar-all")
    page.set_viewport_size({"width": 375, "height": 812})
    buttons.last.click()
    expect(card).to_contain_text("可以省略")
    expect(page.locator('[data-focus="antecedent"]')).to_have_text(["The", "book"])
    assert card.evaluate("el => el.clientWidth === el.scrollWidth")
    buttons.last.click()
    expect(card).to_be_hidden()
    page.click("#syntax-structure")
    tree = page.locator("#syntax-tree")
    expect(tree).to_be_visible()
    nodes = tree.locator(".syntax-node")
    expect(nodes).to_have_count(16)
    page.click("#grammar-core")
    obj = nodes.filter(has_text="宾语the system")
    obj.click()
    expect(page.locator(".syntax-hit")).to_have_text(["the", "system"])
    assert source.evaluate("el => el.value.slice(el.selectionStart, el.selectionEnd)") == "the system"
    obj.click()
    expect(page.locator(".syntax-hit")).to_have_count(0)
    page.click("#syntax-clauses")
    expect(nodes).to_have_count(4)
    page.click("#syntax-clauses")
    page.click("#syntax-expand")
    expect(tree.locator(".syntax-node:visible")).to_have_count(1)
    page.click("#syntax-expand")
    page.select_option("#syntax-sentence", index=1)
    nodes.filter(has_text="宾语 · 含引导词that").click()
    expect(page.locator(".syntax-hit")).to_have_text(["that"])
    assert source.evaluate("el => el.selectionStart === el.value.lastIndexOf('that')")
    assert tree.evaluate("el => el.clientWidth === el.scrollWidth")
    buttons.last.click()
    expect(page.locator(".syntax-hit")).to_have_count(0)
    source.fill("Hello.")
    expect(page.locator("#clause-panel")).to_be_hidden()
    expect(page.locator("#syntax-panel")).to_be_hidden()
    source.fill("Had I known the truth, I would have helped. It was John who broke the window.")
    page.click("#grammar-btn")
    chips = page.locator("#syntax-patterns button")
    explanation = page.locator("#syntax-explanation")
    expect(chips).to_have_count(3)
    chips.filter(has_text="条件倒装").click()
    expect(explanation).to_contain_text("省去 if")
    expect(page.locator(".syntax-hit")).to_have_text(["Had", "I", "known", "the", "truth"])
    chips.filter(has_text="虚拟语气").click()
    nodes.filter(has_text="假设结果").click()
    assert source.evaluate("el => el.value.slice(el.selectionStart, el.selectionEnd)") == "I would have helped"
    expect(explanation).to_contain_text("过去完成时")
    page.click("#syntax-clauses")
    expect(explanation).to_be_hidden()
    chips.filter(has_text="强调句").click()
    nodes.filter(has_text="强调焦点").click()
    expect(page.locator(".syntax-hit")).to_have_text(["John"])
    assert source.evaluate("el => el.value.slice(el.selectionStart, el.selectionEnd)") == "John"
    expect(explanation).to_contain_text("强调焦点")
    assert tree.evaluate("el => el.clientWidth === el.scrollWidth")
    page.click("#syntax-clear")
    expect(explanation).to_be_hidden()
    expect(page.locator(".syntax-hit")).to_have_count(0)
    source.fill("We left.")
    expect(chips).to_have_count(0)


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
