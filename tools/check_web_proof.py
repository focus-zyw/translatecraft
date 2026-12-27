"""Exercise local Harper corrections and saved alternatives against the workbench API."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import expect

from tools.check_web_practice import run
from tools.check_web_versions import download
from translatecraft.engine import TranslationEngine


def check_delayed(browser, origin):
    page = browser.new_context().new_page()
    page.set_default_timeout(15000)
    # Delay delivery only. The bundled WASM still computes every suggestion.
    page.add_init_script("""(() => {
      window.held = [];
      window.Worker = class extends Worker {
        constructor(url, options) {
          super(url, options);
          if (url.endsWith("/proof-worker.js")) this.addEventListener("message", event => {
            if (!window.holdProof) return;
            event.stopImmediatePropagation();
            held.push({ issues: event.data.issues, deliver: () => this.onmessage(event) });
          });
        }
      };
    })()""")
    page.goto(origin)
    other = page.context.new_page()
    other.goto(origin)
    other.click("#tab-settings")
    source = page.locator("#source-input")
    chips = page.locator("#proof-source .proof-chip")

    def delay(text):
        page.evaluate("window.holdProof = true")
        source.fill(text)
        page.wait_for_function("held.length > 0", timeout=30000)
        assert page.evaluate("held[0].issues.length > 0")
        page.evaluate("window.holdProof = false")

    delay("She go to school.")
    source.fill("It is is fine.")
    expect(chips).to_have_count(1)
    page.evaluate("held.shift().deliver()")
    panel = page.locator("#proof-source")
    panel.get_by_text("全部接受（1）").click()
    expect(source).to_have_value("It is fine.")
    panel.get_by_text("撤销修改").click()
    expect(source).to_have_value("It is is fine.")

    delay("This is a sentance.")
    other.fill("#proof-word", "sentance")
    other.click("#proof-add button")
    expect(other.locator("#proof-words")).to_contain_text("sentance")
    page.evaluate("held.shift().deliver()")
    expect(panel.locator(".proof-summary")).to_contain_text("未发现", timeout=3500)
    expect(chips).to_have_count(0)
    expect(source).to_have_value("This is a sentance.")
    page.click("#tab-settings")
    page.select_option("#proof-dialect", "uk")
    expect(other.locator("#proof-dialect")).to_have_value("uk")
    page.reload()
    page.click("#tab-settings")
    expect(page.locator("#proof-words")).to_contain_text("sentance")
    delay("She go to school.")
    other.uncheck("#set-proof")
    expect(page.locator("#set-proof")).not_to_be_checked()
    page.evaluate("held.shift().deliver()")
    expect(panel).to_be_hidden()
    expect(source).to_have_value("She go to school.")
    print("Late Harper results, undo, cross-tab dictionary and disabling passed")


def check(browser, origin, store):
    page = browser.new_page()
    page.set_default_timeout(8000)
    page.goto(origin)
    source = "我喜欢英语。"
    page.fill("#source-input", source)
    raw = "[1|First]\nThis is a sentance. It is is fine.\n[2|Second]\nShe go to school.\n[3|Third]\nIt is is fine."
    with patch.object(TranslationEngine, "_run_turn", return_value=(raw, {}, "fixture")):
        page.click("#gear2-btn")
        first, second, third = [page.locator(".variant-card").nth(i) for i in range(3)]
        first.locator(".proof-chip").filter(has_text="sentance").click(timeout=30000)
        first.get_by_text("忽略", exact=True).click()
        expect(first.locator(".proof-chip")).to_have_count(1)
        second.get_by_text("全部接受（1）").click()
        expect(second.locator(".variant-body")).to_have_text("She goes to school.")
        page.click("#view-raw-btn")
        page.click("#view-render-btn")
        first.get_by_text("全部接受").click()
        expect(first.locator(".variant-body")).to_have_text("This is a sentance. It is fine.", timeout=1200)
        expect(third.locator(".variant-body")).to_have_text("It is is fine.")

    page.click("#view-raw-btn")
    with patch.object(TranslationEngine, "_run_turn", return_value=("", {}, "fixture")):
        page.click("#regenerate-btn")
        expect(page.locator("#error-banner")).to_be_visible()
    expect(first.locator(".variant-body")).to_have_text("This is a sentance. It is fine.")
    expect(second.locator(".variant-body")).to_have_text("She goes to school.")
    second.get_by_text("保存此版").click()
    expect(page.locator("#final-text")).to_have_value("She goes to school.")
    page.click("#final-save")
    expect(page.locator("#final-title")).to_contain_text("V1")
    saved = download(page)
    assert saved == store.material_request(dict(action="get", id=saved["id"]))["material"]
    version = saved["versions"][0]
    assert version["generated"] == "She go to school." and version["content"] == "She goes to school."
    assert store.list_records()[0]["translation"] == "This is a sentance. It is is fine."
    page.fill("#final-text", "An unsaved revision.")
    page.press("#final-text", "Alt+g")
    page.once("dialog", lambda dialog: dialog.dismiss())
    page.click("#final-close")
    expect(page.locator("#final-text")).to_have_value("An unsaved revision.")
    assert store.material_request(dict(action="get", id=saved["id"]))["material"] == saved
    page.once("dialog", lambda dialog: dialog.accept())
    page.click("#final-close")
    second.get_by_text("撤销修改").click()
    expect(second.locator(".variant-body")).to_have_text("She go to school.")
    expect(first.locator(".variant-body")).to_have_text("This is a sentance. It is fine.")
    expect(third.locator(".variant-body")).to_have_text("It is is fine.")
    print("Harper ignore, sibling corrections, failed replacement and explicit save passed")
    check_delayed(browser, origin)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp, patch.object(TranslationEngine, "_run_turn", side_effect=AssertionError):
        run(Path(tmp), parser.parse_args().chromium, check)
