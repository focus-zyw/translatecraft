"""Verify sentence IPA, contextual word selection and saved word snapshots in Chromium."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from playwright.sync_api import expect

from tools.check_web_practice import run, web_server
from translatecraft.engine import TranslationEngine


def check_reopened(page):
    started, release = Event(), Event()
    attempts = 0

    def transcribe(text):
        nonlocal attempts
        if text == "car":
            attempts += 1
            if attempts == 1:
                started.set()
                assert release.wait(30)
                raise ValueError("obsolete lookup")
        return [{"text": text, "us": "kɑr", "uk": "kɑː", "space": ""}]

    # Await the actual button handler so the delayed response is fully consumed
    # before checking both the current DOM and the next cache hit.
    with patch.object(web_server.phonetics, "transcribe", side_effect=transcribe):
        page.fill("#source-input", "car")
        try:
            page.evaluate("""() => {
              window.firstLookup = document.querySelector("#ipa-sentence-btn").onclick();
            }""")
            assert started.wait(5)
            page.evaluate("""async () => {
              const input = document.querySelector("#source-input");
              for (let i = 0; i <= 30; i++) {
                input.value = i === 30 ? "car" : "sample" + i;
                input.dispatchEvent(new Event("input", {bubbles: true}));
                await document.querySelector("#ipa-sentence-btn").onclick();
              }
            }""")
            assert attempts == 2
        finally:
            release.set()
        page.evaluate("window.firstLookup")
        row = page.locator("#ipa-sentence .ipa-cell")
        expect(row).to_contain_text("kɑr")
        page.click("#ipa-sentence-btn")
        page.click("#ipa-sentence-btn")
        expect(row).to_contain_text("kɑr")
        assert attempts == 2
    print("Reopened sentence retained its latest result and cache after late failure")


def check(browser, origin, store):
    ctx = browser.new_context()
    ctx.add_init_script("""window.Audio = class {
        load() {}
        removeAttribute() {}
        pause() {}
        async play() { this.onplaying?.(); this.onended?.(); }
    }""")
    a, b = ctx.new_page(), ctx.new_page()
    for tab in (a, b):
        tab.set_default_timeout(8000)
        tab.goto(origin)
    b.click("#tab-settings")
    source = "I read what she read."
    started, release = Event(), Event()

    def transcribe(text):
        assert text == source
        started.set()
        assert release.wait(15)
        return [dict(text=word, tag=tag, us=ipa, uk=ipa, space=" ",
                     sources={"us": "Misaki", "uk": "Misaki"})
                for word, tag, ipa in [("I", "PRP", "aɪ"), ("read", "VBP", "riːd"),
                                       ("what", "WP", "wɒt"), ("she", "PRP", "ʃi"),
                                       ("read", "VBD", "rɛd")]] + [dict(text=".", punct=True, space="")]

    a.fill("#source-input", source)
    cells = a.locator("#ipa-sentence button")
    first, last = cells.nth(1), cells.nth(4)
    pair = a.locator("#ipa-result .ipa-pair > span")
    with patch.object(web_server.phonetics, "transcribe", side_effect=transcribe) as calls:
        try:
            a.click("#ipa-sentence-btn")
            assert started.wait(5)
            b.select_option("#proof-dialect", "uk")
            expect(a.locator("#ipa-dialect")).to_have_value("uk")
        finally:
            release.set()
        expect(last.locator("span").first).to_have_attribute("data-dialect", "uk")
        first.click()
        expect(pair.first).to_contain_text("/riːd/")
        last.click()
        expect(pair.first).to_contain_text("/rɛd/")
        expect(a.locator("#ipa-result")).to_contain_text("语境选音 · 过去式")
        a.select_option("#ipa-dialect", "us")
        expect(last).to_have_attribute("aria-pressed", "true")
        expect(first).to_have_attribute("aria-pressed", "false")
        expect(pair.first).to_have_attribute("data-dialect", "us")
        expect(a.locator("#ipa-result button").first).to_have_text("美式朗读")

        b.click("#ipa-dictionary-btn")
        b.fill("#ipa-entry", "Read")
        b.fill("#ipa-us", "/riːt/")
        b.click("#ipa-edit button[type=submit]")
        expect(b.locator("#ipa-save-status")).to_contain_text("已保存")
        for cell in (first, last):
            expect(cell.locator(".ipa-personal")).to_have_text("riːt")
        expect(pair.first).to_contain_text("/riːt/")
        expect(pair.last).to_contain_text("/rɛd/")
        expect(last).to_have_attribute("aria-pressed", "true")
        # IPA changes display only. The mocked speech endpoint must receive
        # the original word and the accent corresponding to each button.
        for index, lang in enumerate(("en-US", "en-GB")):
            with a.expect_response(lambda r: r.url.endswith("/api/speech") and
                                    r.request.method == "POST") as audio:
                a.locator("#ipa-result button").nth(index).click()
            assert audio.value.ok
            payload = audio.value.request.post_data_json
            assert (payload["text"], payload["lang"]) == ("read", lang)
        a.click("#ipa-result .ipa-save-word")
        expect(a.locator("#final-context")).to_have_value(source)
        expect(a.locator("#final-us")).to_have_value("riːt")
        expect(a.locator("#final-uk")).to_have_value("rɛd")
        a.click("#final-save")
        expect(a.locator("#final-title")).to_contain_text("V1")
        a.click("#final-close")
        b.locator("#ipa-entries").get_by_text("移除").click()
        expect(pair.first).to_contain_text("/rɛd/")
        expect(first.locator("span").first).to_have_text("riːd")
        assert calls.call_count == 1
        saved = store.material_request(dict(action="get", kind="word", source_text="read",
                                            direction="en2zh"))["material"]["versions"][0]
        assert (saved["context"], saved["us"], saved["uk"]) == (source, "riːt", "rɛd")
    check_reopened(a)
    ctx.close()
    print("Delayed sentence, repeated word selection, override and saved IPA snapshot passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp, patch.object(TranslationEngine, "_run_turn", side_effect=AssertionError):
        run(Path(tmp), parser.parse_args().chromium, check)
