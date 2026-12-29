"""Measure workbench history opening and full export with synthetic Unicode revisions."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from playwright.sync_api import expect

from tools.check_web_practice import run


def check(browser, origin, store):
    generated = "示例译文" * 15000
    for base in range(32):
        result = store.material_request(dict(action="save", base=base, source_text="Fixture",
            direction="en2zh", generated=generated, gear=1, model="fixture", variant="A",
            content=generated + f" V{base+1}"))
    expected = result["material"]
    page = browser.new_page()
    page.set_default_timeout(15000)
    session = page.context.new_cdp_session(page)

    def heap():
        session.send("HeapProfiler.collectGarbage")
        return int(session.send("Runtime.getHeapUsage")["usedSize"])

    def report(label, response, start):
        elapsed = round((monotonic() - start) * 1000)
        size = int(response.value.headers["content-length"])
        print(label, size, "HTTP bytes,", elapsed, "ms,", heap() - initial, "retained JS bytes since list")
        return size

    page.goto(origin)
    page.click("#tab-history")
    page.click("#final-open")
    expect(page.locator("#final-list button")).to_be_visible()
    initial = heap()
    start = monotonic()
    with page.expect_response("**/api/materials/edit") as response:
        page.click("#final-list button")
    expect(page.locator("#final-title")).to_contain_text("V32")
    opened = report("Open", response, start)
    assert page.input_value("#final-text") == expected["versions"][0]["content"]
    for _ in range(3):
        page.click("#final-back")
        with page.expect_response(lambda r: r.url.endswith("/api/materials") and
                                  r.request.post_data_json.get("query") == "v17"):
            page.fill("#final-query", "v17")
        expect(page.locator("#final-list button")).to_be_visible()
        start = monotonic()
        with page.expect_response("**/api/materials/edit") as response:
            page.click("#final-list button")
        expect(page.locator("#final-right")).to_have_value("17")
        expect(page.locator("#final-restore")).to_be_visible()
        matched = report("Search open", response, start)
        assert matched <= 2 * opened
        assert page.text_content("#final-after") == expected["versions"][-17]["content"]
        assert page.text_content("#final-before") == expected["versions"][0]["content"]
        assert page.input_value("#final-text") == expected["versions"][0]["content"]
    page.fill("#final-text", "Unsaved draft")
    start = monotonic()
    with page.expect_response("**/api/materials/edit") as response, page.expect_download() as event:
        page.click("#final-export")
    path = event.value.path()
    exported = report("Export", response, start)
    assert opened * 20 < exported
    assert json.loads(path.read_text(encoding="utf-8")) == expected
    # Hold an old selection after HTTP completion while a new comparison wins.
    page.evaluate("""() => {
        const send = window.fetch;
        window.fetch = async (...args) => {
            const response = await send(...args);
            if (args[0] === '/api/materials/edit' && JSON.parse(args[1].body).version === 1) {
                await new Promise(resolve => window.releaseFirst = resolve);
            }
            return response;
        };
    }""")
    page.select_option("#final-right", "1")
    page.wait_for_function("() => !!window.releaseFirst")
    with page.expect_response("**/api/materials/edit") as response:
        page.select_option("#final-right", "2")
    assert int(response.value.headers["content-length"]) < opened
    expect(page.locator("#final-restore")).to_contain_text("恢复 V2")
    page.evaluate("releaseFirst()")
    page.select_option("#final-left", "3")
    page.wait_for_function("document.querySelector('#final-before').textContent.endsWith(' V3')")
    assert page.text_content("#final-after") == expected["versions"][-2]["content"]
    assert page.text_content("#final-before") == expected["versions"][-3]["content"]
    assert page.input_value("#final-text") == "Unsaved draft"
    page.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
