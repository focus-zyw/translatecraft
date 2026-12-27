"""Check library sorting, quick query changes and concurrent revisions."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect

from tools.check_web_practice import run
from translatecraft.cache import TranslationResult


def check(browser, origin, store):
    a, b = browser.new_page(), browser.new_page()

    def api(action, **fields):
        response = b.request.post(origin + "/api/materials", headers={"Origin": origin},
                                  data=dict(action=action, **fields))
        assert response.ok, response.status
        return response.json()

    ids = []
    for i in range(21):
        item = api("save", kind="final", origin="extension", source_text=f"Sample {i:02}",
                   direction="en2zh", base=0, content=f"Result {i:02}", generated="Fixture",
                   gear=1, variant="A")["material"]
        ids.append(item["id"])
    extra = api("capture", kind="sentence", origin="hud", source_text="Sample sentence")
    assert extra["created"]
    api("capture", kind="sentence", origin="extension", source_text="Sample sentence")
    store.record(TranslationResult("Sample history", "en2zh", 1, "fixture", "记录", "记录"))
    first = api("library", query="sample", origin="extension")
    assert first["more"] and [x["id"] for x in first["items"]] == ids[:0:-1]
    last = api("library", query="sample", origin="extension", offset=20)
    assert not last["more"]
    assert [x["source_text"] for x in last["items"]] == ["Sample 00", "Sample sentence"]
    assert api("library", origin="hud")["items"] == last["items"][1:]
    assert api("library", offset=20)["items"][-1]["kind"] == "history"

    for page in (a, b):
        page.goto(origin)
        page.click("#tab-history")
        page.click("#final-open")
        expect(page.locator("#final-list button")).to_have_count(20)
    b.click("#final-next")
    expect(b.locator("#final-list button")).to_have_count(1)
    b.click("#final-list button")
    expect(b.locator("#final-source")).to_have_text("Sample 00")
    # Activate the old Next button within the query debounce interval.
    with a.expect_response(lambda r: r.url.endswith("/api/materials")) as search:
        a.evaluate("""() => {
            const query = document.querySelector('#final-query');
            query.value = 'Result 00';
            query.dispatchEvent(new Event('input', {bubbles:true}));
            document.querySelector('#final-next').click();
        }""")
    assert search.value.request.post_data_json["offset"] == 0, search.value.request.post_data_json
    expect(a.locator("#final-list button")).to_have_count(1)
    b.fill("#final-text", "Revised")
    b.click("#final-save")
    expect(b.locator("#final-title")).to_contain_text("V2")
    assert not api("library", query="Result 00")["items"]
    assert api("library", origin="extension")["items"][0]["id"] == ids[0]
    a.click("#final-list button")
    expect(a.locator("#final-text")).to_have_value("Revised")
    expect(a.locator("#final-right")).to_have_value("1")
    expect(a.locator("#final-after")).to_have_text("Result 00")
    a.fill("#final-text", "Local draft")
    b.fill("#final-text", "Newer revision")
    b.click("#final-save")
    expect(b.locator("#final-title")).to_contain_text("V3")
    a.click("#final-save")
    expect(a.locator("#final-status")).to_contain_text("材料已被更新")
    expect(a.locator("#final-text")).to_have_value("Local draft")
    assert api("library", kind="final", id=ids[0])["items"][0]["content"] == "Newer revision"
    # A generated-only hit must show the old generated text against its own final.
    api("save", id=ids[0], base=3, generated="Only in draft", content="Fourth", gear=1, variant="A")
    api("save", id=ids[0], base=4, generated="Fresh", content="Fifth", gear=1, variant="A")
    b.click("#final-back")
    b.fill("#final-query", "only in draft")
    expect(b.locator("#final-list button")).to_have_count(1)
    b.click("#final-list button")
    expect(b.locator("#final-left")).to_have_value("generated")
    expect(b.locator("#final-right")).to_have_value("4")
    expect(b.locator("#final-before")).to_have_text("Only in draft")
    expect(b.locator("#final-after")).to_have_text("Fourth")
    expect(b.locator("#final-text")).to_have_value("Fifth")
    print("Filtered pages, query reset, historical content and generated matches, conflicting draft passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
