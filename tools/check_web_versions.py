"""Check saved versions and drafts in independent workbench browser contexts."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect

from tools.check_web_practice import run


def open_material(browser, origin, version=2):
    page = browser.new_page()
    page.set_default_timeout(6000)
    page.goto(origin)
    page.click("#tab-history")
    page.click("#final-open")
    page.click("#final-list button")
    expect(page.locator("#final-title")).to_contain_text(f"V{version}")
    return page


def open_version_tools(page):
    if not page.locator("#final-versions").evaluate("details => details.open"):
        page.locator("#final-version-summary").click()


def download(page):
    open_version_tools(page)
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
    a, b, stale_delete = [open_material(browser, origin) for _ in range(3)]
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

    # A stale delete must not remove the newer revision.
    stale_delete.fill("#final-text", "Unpublished deletion draft")
    open_version_tools(stale_delete)
    stale_delete.once("dialog", lambda d: d.accept())
    with stale_delete.expect_response("**/api/materials/edit") as response:
        stale_delete.click("#final-delete")
    assert response.value.status == 409
    assert saved() == latest
    expect(stale_delete.locator("#final-text")).to_have_value("Unpublished deletion draft")

    # V3 already equals V1. V2, in contrast, should create a new revision.
    versions = []

    def lose_reply(route):
        response = route.fetch()
        assert response.status == 200
        versions.append(response.json()["material"]["current_version"])
        route.abort("failed")

    for version, expected in [(1, 3), (2, 4)]:
        a.select_option("#final-right", str(version))
        a.route("**/api/materials/edit", lose_reply, times=1)
        a.once("dialog", lambda d: d.accept())
        a.click("#final-restore")
        expect(a.locator("#final-verify")).to_be_visible()
        if version == 2:
            a.fill("#final-text", "Newer work")
            a.click("#final-verify")
            expect(a.locator("#final-status")).to_contain_text("已保留草稿")
            expect(a.locator("#final-text")).to_have_value("Newer work")
            a.fill("#final-text", "Example.")
        a.click("#final-verify")
        expect(a.locator("#final-status")).to_contain_text(f"已核对本机保存版本 V{expected}")
        expect(a.locator("#final-verify")).to_be_hidden()
    a.route("**/api/materials/edit", lose_reply, times=1)
    a.click("#final-save")
    expect(a.locator("#final-verify")).to_be_visible()
    a.click("#final-verify")
    expect(a.locator("#final-status")).to_contain_text("已核对本机保存版本 V4")
    assert versions == [3, 4, 4]
    latest = saved()
    assert latest["versions"][0]["restored_from"] == 2
    assert download(a) == latest

    a.once("dialog", lambda d: d.dismiss())
    a.click("#final-delete")
    assert saved() == latest
    actions = []

    def lose_delete(route):
        action = route.request.post_data_json["action"]
        actions.append(action)
        if action == "delete":
            if committed:
                assert route.fetch().status == 200
            route.abort("failed")
        else:
            route.continue_()

    for committed in (False, True):
        if committed:
            a = open_material(browser, origin, version=4)
            open_version_tools(a)
        a.route("**/api/materials/edit", lose_delete)
        a.once("dialog", lambda d: d.accept())
        a.click("#final-delete")
        expect(a.locator("#final-verify")).to_have_text("核对删除结果")
        a.fill("#final-text", f"Draft after disconnect {committed}")
        a.click("#final-verify")
        expect(a.locator("#final-status")).to_contain_text("已不存在" if committed else "仍在本机")
        expect(a.locator("#final-text")).to_have_value(f"Draft after disconnect {committed}")
        assert saved() == (None if committed else latest)
        expect(a.locator("#final-delete" if not committed else "#final-save")).to_be_disabled()
    assert actions == ["delete", "get", "delete", "get"], actions
    b.click("#final-export")
    expect(b.locator("#final-status")).to_contain_text("材料已被删除")
    expect(b.locator("#final-text")).to_have_value("Unpublished draft")
    print("Saved history, stale revisions, cancellation and lost deletion responses passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
