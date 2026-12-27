"""Run the real content script and batch HTTP endpoint with a synthetic runtime port."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import expect

from tools.check_web_practice import run
from translatecraft.engine import TranslationEngine


def scenario(browser, origin, store, interrupt):
    ext = Path(__file__).resolve().parents[1] / "extension"
    first = f"This paragraph needs another translation attempt ({interrupt})."
    second = f"The second paragraph should stay readable ({interrupt})."
    body = "<main>" + "".join(f'<p id="p{i}">{text}</p>' for i, text in
                              enumerate([first, second, first, first])) + "</main>"
    page = browser.new_page()
    page.set_default_timeout(5000)
    page.route(origin + "/fixture", lambda r: r.fulfill(content_type="text/html", body=body))
    page.goto(origin + "/fixture")
    page.add_style_tag(path=ext / "content.css")
    page.evaluate("""() => {
        window.calls = [];
        window.chrome.runtime = {
            onMessage: {addListener(fn) {window.command = type => fn({type}, {}, () => {});}},
            sendMessage: async () => null,
            connect() {
                let deliver;
                return {
                    onMessage: {addListener(fn) {deliver = fn;}},
                    onDisconnect: {addListener() {}},
                    disconnect() {},
                    async postMessage(data) {
                        calls.push(data.items.map(item => item.text));
                        const res = await fetch('/api/translate/batch', {method:'POST',
                            headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
                        const events = (await res.text()).trim().split('\\n').map(s => JSON.parse(s));
                        const release = () => events.forEach(deliver);
                        if (calls.length === 1) release();
                        else window.release = release;
                    }
                };
            }
        };
    }""")
    page.add_script_tag(path=ext / "content.js")
    blocks = [page.locator(f"#p{i} tc-bilingual-block") for i in range(4)]
    with patch.object(TranslationEngine, "_run_turn", side_effect=[
        ("@@0@@ 不确定\n@@0@@ 重复\n@@1@@ 保留译文", {}, "fixture"),
        ("恢复译文", {}, "fixture"),
    ]) as provider:
        page.evaluate("command('TC_START_PAGE')")
        expect(blocks[1]).to_contain_text("保留译文")
        expect(page.locator(".tc-is-error")).to_have_count(3)
        assert page.evaluate("calls") == [[first, second]]
        blocks[0].click()
        page.wait_for_function("!!window.release")
        if interrupt:
            if interrupt == "stop":
                page.evaluate("command('TC_STOP_PAGE')")
            else:
                page.evaluate("window.dispatchEvent(new PageTransitionEvent('pagehide'))")
            # Deliver even though the runtime port has already been disconnected.
            page.evaluate("release()")
            expect(blocks[0]).to_be_hidden()
            expect(blocks[2]).to_be_hidden()
            assert "恢复译文" not in page.locator("main").text_content()
            assert page.evaluate("calls") == [[first, second], [first]]
            assert provider.call_count == 2
            page.close()
            return
        page.evaluate("document.querySelector('#p3').firstChild.data = 'Edited while pending.'")
        page.evaluate("release()")
        expect(blocks[0]).to_contain_text("恢复译文")
        expect(blocks[1]).to_contain_text("保留译文")
        expect(blocks[2]).to_contain_text("恢复译文")
        expect(blocks[3]).to_have_count(0)
        assert page.evaluate("calls") == [[first, second], [first]]
        assert provider.call_count == 2 and not store.list_records()
    page.close()


def check(browser, origin, store):
    for interrupt in (None, "stop", "pagehide"):
        scenario(browser, origin, store, interrupt)
    print("Extension partial success, retry, duplicate fan-out, edit, Stop and pagehide passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
