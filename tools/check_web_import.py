"""Offline Chromium acceptance for file decoding and the translation JSON size limit."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import expect

from tools.check_web_practice import run
from translatecraft.cache import TranslationResult
from translatecraft.engine import TranslationEngine


def check(browser, origin, store):
    page = browser.new_page()
    page.set_default_timeout(8000)
    requests = []
    endpoint = origin + "/api/translate/stream"
    page.on("request", lambda req: requests.append(req.url) if req.url == endpoint else None)
    source = page.locator("#source-input")
    toast = page.locator("#toast")
    calls = []

    def translate(engine, text, **kwargs):
        calls.append(text)
        return TranslationResult(text, "en2zh", 1, "fixture", "完成", "完成")

    def load(name, data):
        toast.evaluate("t => t.textContent=''")
        page.set_input_files("#md-file-input", dict(name=name, mimeType="text/plain", buffer=data))
        expect(toast).not_to_have_text("")

    with patch.object(TranslationEngine, "translate", translate):
        store.record(TranslationResult("history", "en2zh", 1, "fixture", "历史", "历史"))
        before = store.list_records()
        page.goto(origin)
        source.fill("Draft")
        for bad in (b"x\xff", b"\xff\xfeA", b"x" * 500001):
            load("bad.txt", bad)
            assert source.input_value() == "Draft"
        for name, data, text in [
            ("escape.md", b'# ' + b'"' * 499998, '# ' + '"' * 499998),
            ("unicode.txt", b"\xff\xfe" + ("中" * 249999).encode("utf-16le"), "中" * 249999),
        ]:
            load(name, data)
            expect(toast).to_contain_text("已导入")
            page.click("#submit-btn")
            banner = page.locator("#error-banner")
            expect(banner).to_be_visible()
            print(name, len(data), banner.text_content(), len(requests), "requests")
            assert "512000" in banner.text_content() and "分段" in banner.text_content()
            assert source.input_value() == text and not calls and not requests
            assert store.list_records() == before

        for name, data, text in [
            ("valid.md", b"# " + b"x" * 499998, "# " + "x" * 499998),
            ("utf8.txt", "中文�".encode("utf-8-sig"), "中文�"),
            ("utf16.txt", b"\xfe\xff" + "中文".encode("utf-16be"), "中文"),
        ]:
            load(name, data)
            with page.expect_response(endpoint):
                page.click("#submit-btn")
            expect(page.locator("#output-live")).to_have_attribute("aria-busy", "false")
            assert calls[-1] == text and source.input_value() == text
        assert len(calls) == len(requests) == 3

        for size, expected in [(512000, 200), (512001, 413)]:
            status, message = page.evaluate("""async size => {
                const body = JSON.stringify({text:'fixture'}).padEnd(size);
                const r = await fetch('/api/translate/stream', {method:'POST',
                    headers:{'Content-Type':'application/json'}, body});
                return [r.status, await r.text()];
            }""", size)
            print(size, status)
            assert status == expected
            if expected == 413:
                assert "512000" in message and "分段" in message
        assert calls[3:] == ["fixture"]
        page.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
