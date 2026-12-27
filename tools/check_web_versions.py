"""Check saved versions and drafts in independent workbench browser contexts."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect

from tools.check_web_practice import run


def open_material(browser, origin):
    page = browser.new_page()
    page.set_default_timeout(6000)
    page.goto(origin)
    page.click("#tab-history")
    page.click("#final-open")
    page.click("#final-list button")
    expect(page.locator("#final-title")).to_contain_text("V2")
    return page


def download(page):
    with page.expect_download() as event:
        page.click("#final-export")
    return json.loads(event.value.path().read_text(encoding="utf-8"))


def check(browser, origin, store):
    first = store.material_request(dict(action="save", base=0, source_text="示例", direction="zh2en",
                                        generated="Sample", model="fixture", gear=1, variant="A",
                                        content="Example."))["material"]
    mid = first["id"]

    def saved():
        return store.material_request(dict(action="get", id=mid))["material"]

    store.material_request(dict(action="save", base=1, id=mid, content="Second example."))
    a, b = open_material(browser, origin), open_material(browser, origin)
    assert download(a) == saved()
    b.fill("#final-text", "Unpublished draft")
    a.select_option("#final-right", "1")
    a.once("dialog", lambda d: d.dismiss())
    a.click("#final-restore")
    assert saved()["current_version"] == 2
    a.once("dialog", lambda d: d.accept())
    a.click("#final-restore")
    expect(a.locator("#final-title")).to_contain_text("V3")
    latest = saved()
    assert latest["versions"][0]["restored_from"] == 1
    assert latest["versions"][0]["content"] == "Example."
    exported = download(b)
    assert [v["version"] for v in exported["versions"]] == [3, 2, 1]
    assert exported == latest
    expect(b.locator("#final-text")).to_have_value("Unpublished draft")
    b.select_option("#final-right", "1")
    b.once("dialog", lambda d: d.accept())
    b.click("#final-restore")
    expect(b.locator("#final-status")).to_contain_text("材料已被更新")
    expect(b.locator("#final-text")).to_have_value("Unpublished draft")
    assert saved() == latest
    print("Saved export, restore confirmation and stale draft protection passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
