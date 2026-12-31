"""Exercise local Harper corrections and saved alternatives against the workbench API."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import expect

from tools.check_web_practice import run, web_server
from tools.check_web_versions import download
from translatecraft.engine import TranslationEngine


def check_toggle_failure(browser, origin):
    context = browser.new_context()
    a, b = context.new_page(), context.new_page()
    for tab in (a, b):
        tab.goto(origin)
        tab.click("#tab-settings")
    for saved, dialect in ((True, "uk"), (False, "us")):
        a.evaluate("""() => {
          const write = Storage.prototype.setItem;
          window.attempts = 0;
          Storage.prototype.setItem = function(key, value) {
            if (key === "tc_proof") {
              window.attempts++;
              throw new DOMException("fixture", "QuotaExceededError");
            }
            return write.call(this, key, value);
          };
        }""")
        toggle = a.locator("#set-proof")
        toggle.click()
        expect(a.locator("#toast")).to_contain_text("无法保存英文检查", timeout=1500)
        assert toggle.is_checked() == saved
        a.select_option("#proof-dialect", dialect)
        expect(b.locator("#proof-dialect")).to_have_value(dialect)
        assert b.is_checked("#set-proof") == saved
        assert a.evaluate("window.attempts") == 1
        a.reload()
        a.click("#tab-settings")
        assert toggle.is_checked() == saved
        toggle.click()
        expect(b.locator("#set-proof")).to_be_checked(checked=not saved)
    context.close()
    print("Failed enable and disable, reload and explicit retry passed")


def check_storage_failure(browser, origin):
    context = browser.new_context()
    a, b = context.new_page(), context.new_page()
    for tab in (a, b):
        tab.goto(origin)
        tab.click("#tab-settings")
    a.evaluate("""() => {
      const write = Storage.prototype.setItem;
      window.blockWrites = true;
      Storage.prototype.setItem = function(key, value) {
        if (window.blockWrites && key === "tc_proof_preferences")
          throw new DOMException("fixture", "QuotaExceededError");
        return write.call(this, key, value);
      };
    }""")
    a.fill("#proof-word", "LexDraft")
    a.click("#proof-add button")
    expect(a.locator("#toast")).to_contain_text("无法保存")
    expect(a.locator("#proof-word")).to_have_value("LexDraft", timeout=1000)
    assert a.evaluate("localStorage.getItem('tc_proof_preferences')") is None
    b.fill("#proof-word", "LexOther")
    b.click("#proof-add button")
    expect(a.locator("#proof-words")).to_contain_text("LexOther")
    expect(a.locator("#proof-word")).to_have_value("LexDraft")
    # Exercise the real word lookup and rendered rows, stubbing only optional G2P.
    def expect_order(tab, key):
        row = tab.locator("#ipa-result .ipa-pair > span").first
        expect(row).to_have_attribute("data-dialect", key)
        expect(row).to_contain_text("/kɑr/" if key == "us" else "/kɑː/")
        expect(tab.locator("#ipa-result button").filter(has_text="式朗读").first).to_have_text(
            "美式朗读" if key == "us" else "英式朗读")

    token = {"text": "car", "us": "kɑr", "uk": "kɑː", "sources": {"us": "fixture", "uk": "fixture"}}
    with patch.object(web_server.phonetics, "transcribe", return_value=[token]) as transcribe:
        for tab in (a, b):
            tab.fill("#ipa-word", "car")
            tab.click("#ipa-form button[type=submit]")
            expect_order(tab, "us")
        assert transcribe.call_count == 2
    a.evaluate("window.blockWrites = false")
    a.select_option("#proof-dialect", "uk")
    expect(b.locator("#proof-dialect")).to_have_value("uk")
    expect(b.locator("#ipa-dialect")).to_have_value("uk", timeout=1000)
    expect_order(a, "uk")
    expect_order(b, "uk")
    assert b.evaluate("JSON.parse(localStorage.tc_proof_preferences).words") == ["LexOther"]
    a.click("#proof-add button")
    expect(a.locator("#proof-word")).to_have_value("")
    expect(b.locator("#proof-words")).to_contain_text("LexDraft")
    # A later, unrelated save must not silently replay either failed operation.
    a.evaluate("window.blockWrites = true")
    a.fill("#proof-word", "LexFresh")
    a.get_by_role("button", name="移除 LexOther").click()
    expect(a.locator("#toast")).to_contain_text("无法保存偏好")
    a.select_option("#proof-dialect", "us")
    expect(a.locator("#proof-dialect")).to_have_value("uk")
    expect(a.locator("#ipa-dialect")).to_have_value("uk", timeout=1000)
    expect(a.locator("#toast")).to_contain_text("请稍后重试")
    expect_order(a, "uk")
    expect(a.locator("#proof-words")).to_contain_text("LexOther")
    expect(a.locator("#proof-word")).to_have_value("LexFresh")
    a.evaluate("window.blockWrites = false")
    a.click("#proof-add button")
    expect(b.locator("#proof-words")).to_contain_text("LexFresh")
    a.reload()
    assert a.evaluate("JSON.parse(localStorage.tc_proof_preferences)") == {
        "dialect": "uk", "words": ["LexOther", "LexDraft", "LexFresh"]}
    # An unreadable dictionary must not be replaced with a new tab's empty snapshot.
    c = context.new_page()
    c.add_init_script("""
        const read = Storage.prototype.getItem;
        Storage.prototype.getItem = function(key) {
          if (key === "tc_proof_preferences") throw new DOMException("fixture", "SecurityError");
          return read.call(this, key);
        };
    """)
    c.goto(origin)
    c.click("#tab-settings")
    c.fill("#proof-word", "LexBlocked")
    c.click("#proof-add button")
    expect(c.locator("#toast")).to_contain_text("无法保存")
    expect(c.locator("#proof-word")).to_have_value("LexBlocked")
    assert a.evaluate("JSON.parse(localStorage.tc_proof_preferences)") == {
        "dialect": "uk", "words": ["LexOther", "LexDraft", "LexFresh"]}
    a.click("#tab-settings")
    a.get_by_role("button", name="移除 LexOther").click()
    expect(b.locator("#proof-words")).not_to_contain_text("LexOther")
    a.select_option("#proof-dialect", "us")
    expect(b.locator("#proof-dialect")).to_have_value("us")
    expect_order(b, "us")
    assert b.evaluate("JSON.parse(localStorage.tc_proof_preferences)") == {
        "dialect": "us", "words": ["LexDraft", "LexFresh"]}
    context.close()
    print("Failed dictionary write, draft retention and explicit retry passed")


def check_dictionary(browser, origin):
    context = browser.new_context()
    # Hold notifications only. Both tabs still read and write the same real localStorage.
    context.add_init_script("""
        window.addEventListener("storage", event => {
          if (event.key === "tc_proof_preferences") event.stopImmediatePropagation();
        });
    """)
    a, b = context.new_page(), context.new_page()
    for tab in (a, b):
        tab.goto(origin)
        tab.click("#tab-settings")

    def add(tab, word):
        tab.fill("#proof-word", word)
        tab.click("#proof-add button")
        expect(tab.locator("#proof-words")).to_contain_text(word)

    def saved():
        return a.evaluate("JSON.parse(localStorage.getItem('tc_proof_preferences'))")

    add(a, "LexAlpha")
    add(b, "LexBravo")
    assert saved()["words"] == ["LexAlpha", "LexBravo"], saved()
    a.get_by_role("button", name="移除 LexAlpha").click()
    expect(a.locator("#proof-words")).not_to_contain_text("LexAlpha")
    b.select_option("#proof-dialect", "uk")
    b.wait_for_function("JSON.parse(localStorage.tc_proof_preferences).dialect === 'uk'")
    add(a, "LexCharlie")
    assert saved() == {"dialect": "uk", "words": ["LexBravo", "LexCharlie"]}, saved()
    b.reload()
    b.click("#tab-settings")
    expect(b.locator("#proof-dialect")).to_have_value("uk")
    expect(b.locator("#proof-words button")).to_have_text(["LexBravo ×", "LexCharlie ×"])
    # Queue both submissions behind a real exclusive lock before either can commit.
    a.evaluate("""() => {
      navigator.locks.request("tc_proof_preferences", () => new Promise(resolve => {
        window.unlock = resolve;
      }));
    }""")
    a.wait_for_function("!!window.unlock")
    try:
        for tab, word in ((a, "LexDelta"), (b, "LexEcho")):
            tab.fill("#proof-word", word)
            tab.click("#proof-add button")
        a.fill("#proof-word", "UnsentDraft")
        assert saved()["words"] == ["LexBravo", "LexCharlie"]
    finally:
        a.evaluate("unlock()")
    a.wait_for_function("JSON.parse(localStorage.tc_proof_preferences).words.length === 4")
    assert set(saved()["words"]) == {"LexBravo", "LexCharlie", "LexDelta", "LexEcho"}
    expect(a.locator("#proof-word")).to_have_value("UnsentDraft")
    context.close()
    print("Cross-tab dictionary additions, removal and dialect persisted despite stale tabs")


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
    check_toggle_failure(browser, origin)
    check_storage_failure(browser, origin)
    check_dictionary(browser, origin)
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
