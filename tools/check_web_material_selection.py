"""Verify a browser search row cannot open an unrelated same-ID material."""
import argparse
from contextlib import closing
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

from tools.check_web_temporary import backend, speech_config, web_server
from translatecraft.storage import TranslationStore

MATERIALS = re.compile(r"/api/materials(?:/edit)?$")


def seed(path, name):
    with closing(TranslationStore(path)) as store:
        row = store.material_request(dict(action="save", kind="sentence", base=0,
                                           source_text=name + " example.", content=name + " V1"))["material"]
        assert row["id"] == 1


def check(root, browser):
    old, new = root / "old.db", root / "replacement.db"
    seed(old, "Original")
    seed(new, "Replacement")
    with closing(TranslationStore(new)) as store, store._conn as conn:
        conn.execute("DELETE FROM study_revisions WHERE material_id=1")
    page = browser.new_page()
    row = page.locator("#final-list button")
    status = page.locator("#final-status")
    editor = page.locator("#final-editor")

    with backend(root, old) as origin:
        page.goto(origin)
        page.click("#material-open")
        page.click('#material-kinds [data-kind="sentence"]')
        expect(row).to_contain_text("Original")
    with backend(root, new, port=urlparse(origin).port) as replacement:
        assert replacement == origin
        with page.expect_response(MATERIALS) as selected:
            row.click()
        if selected.value.ok:
            expect(page.locator("#final-source")).to_have_text("Replacement example.")
        assert selected.value.status == 409, (selected.value.status, page.locator("#final-source").text_content())
        expect(editor).to_be_hidden()
        expect(row).to_contain_text("Original")
        expect(status).to_contain_text("重新")
        page.click("#material-refresh")
        expect(row).to_contain_text("Replacement")
        page.route("**/api/materials/edit", lambda route: route.fulfill(status=404, body="unsupported"), times=1)
        row.click()
        expect(status).to_contain_text("更新服务")
        expect(editor).to_be_hidden()
        expect(row).to_contain_text("Replacement")
        with closing(TranslationStore(new)) as store:
            store.material_request(dict(action="save", kind="sentence", id=1, base=1, content="Replacement V2"))
        current = page.request.post(origin + "/api/materials/edit", headers={"Origin": origin},
                                    data=dict(action="get", kind="sentence", id=1, editor_view=True)).json()
        for malformed in (dict(current["material"], source_text="Replacement example. Wrong"),
                          dict(current["material"], revision_token="")):
            page.route("**/api/materials/edit", lambda route: route.fulfill(
                json=dict(current, material=malformed)), times=1)
            row.click()
            expect(status).to_contain_text("所选条目不一致")
            expect(editor).to_be_hidden()
            expect(row).to_contain_text("Replacement")
        with page.expect_request("**/api/materials/edit") as allowed:
            row.click()
        assert allowed.value.post_data_json["base_token"] == ""
        expect(page.locator("#final-text")).to_have_value("Replacement V2")

        with closing(TranslationStore(new)) as store:
            store.material_request(dict(action="save", kind="sentence", base=0,
                                        source_text="Other selection.", content="Other content"))
        page.click("#final-back")
        expect(row).to_have_count(2)
        page.evaluate("""() => {
            const send = window.fetch;
            window.fetch = async (url, options) => {
                const response = await send(url, options);
                if (url === '/api/materials/edit' && JSON.parse(options.body).id === 1)
                    await new Promise(resolve => window.releaseOldSelection = resolve);
                return response;
            };
        }""")
        row.filter(has_text="Replacement").click()
        page.wait_for_function("() => !!window.releaseOldSelection")
        row.filter(has_text="Other selection").click()
        expect(page.locator("#final-text")).to_have_value("Other content")
        page.fill("#final-text", "New draft")
        page.evaluate("releaseOldSelection()")
        expect(page.locator("#final-source")).to_have_text("Other selection.")
        expect(page.locator("#final-text")).to_have_value("New draft")
    print("Old search row rejected after backend replacement; fresh selection opens its newer revision")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as folder, sync_playwright() as pw:
        root = Path(folder)
        browser = pw.chromium.launch(executable_path=parser.parse_args().chromium)
        try:
            with (patch.object(Path, "home", return_value=root),
                  patch.object(speech_config, "RATE_FILE", root / "rate"),
                  patch.object(web_server, "azure_available", return_value=False),
                  patch.object(web_server, "warm_azure")):
                check(root, browser)
        finally:
            browser.close()
