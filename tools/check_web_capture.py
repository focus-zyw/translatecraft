"""Cross-source capture through synthetic clients and a real workbench editor."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect

from tools.check_web_history import history
from tools.check_web_practice import run
from translatecraft.cache import TranslationResult


def check(browser, origin, store):
    text = "Retry only once."
    store.record(TranslationResult(text, "en2zh", 1, "fixture", "一次", "一次"))
    editor = history(browser, origin, 1)
    cleanup = history(browser, origin, 1)
    identity = dict(kind="sentence", source_text=text, direction="en2zh")

    def extension(content):
        response = editor.request.post(origin + "/api/materials/collect",
            headers={"Origin": "chrome-extension://" + "a" * 32},
            data=dict(kind="sentence", english=text, chinese=content))
        assert response.ok and response.json() == {"saved": True}

    def desktop(**body):
        response = cleanup.request.post(origin + "/api/materials", headers={"Origin": origin}, data=body)
        assert response.ok, response.status
        return response.json()

    def saved():
        return desktop(action="get", **identity)["material"]

    def open_sentence(page):
        page.click("#material-open")
        page.click('#material-kinds [data-kind="sentence"]')
        expect(page.locator("#final-list button")).to_have_count(1)
        page.click("#final-list button")
        expect(page.locator("#final-source")).to_have_text(text)

    extension("只重试一次。")
    open_sentence(editor)
    editor.fill("#final-notes", "Saved note")
    editor.click("#final-save")
    expect(editor.locator("#final-title")).to_contain_text("V2")
    before = saved()
    editor.fill("#final-notes", "Still editing")
    assert desktop(action="capture", origin="hud", content="Duplicate", **identity) == {"created": False}
    extension("Duplicate")
    after = saved()
    assert sorted(after["origins"]) == ["extension", "hud", "web"], after["origins"]
    assert after["versions"] == before["versions"]
    clear = cleanup.locator("#clear-history-btn")
    clear.click()
    clear.click()
    expect(cleanup.locator("#toast")).to_contain_text("已清空未收藏")
    assert not store.list_records()
    cleanup.reload()
    cleanup.click("#tab-history")
    open_sentence(cleanup)
    for name in ("浏览器扩展", "悬浮窗", "工作台"):
        expect(cleanup.locator("#final-meta")).to_contain_text(name)
    expect(cleanup.locator("#final-notes")).to_have_value("Saved note")
    expect(editor.locator("#final-notes")).to_have_value("Still editing")
    assert saved() == after
    print("Cross-source duplicate, version history, draft and retrieval after cleanup passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
