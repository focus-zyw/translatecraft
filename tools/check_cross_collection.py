"""Run with Playwright Chromium, using a temporary profile and no online translation."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.web_server import WorkbenchServer


EN = "The application will regain focus when the dialog closes."
ZH = "对话框关闭时，应用程序会重新获得焦点。"


def translate(items, *, on_item, **kwargs):
    assert kwargs["record_history"] is False
    for item in items:
        on_item(dict(item, translation=EN if item["text"] == ZH else ZH))
    return items


def check(context, server, engine):
    context.set_default_timeout(10000)
    sw = context.service_workers[0] if context.service_workers else context.wait_for_event("serviceworker")
    sw.evaluate("port => chrome.storage.local.set({port})", server.port)
    reader = context.new_page()
    reader.route("https://example.test/**", lambda r: r.fulfill(
        content_type="text/html", body=f'<html lang="en"><body><p>{EN}</p></body></html>'))
    reader.goto("https://example.test/reading?private=yes")
    reader.locator("p").hover()
    reader.keyboard.press("Alt+t")
    save = reader.get_by_role("button", name="收藏例句")
    expect(save).to_be_visible(timeout=10000)
    find = lambda: engine.store.material_request(dict(action="search", kind="sentence"))["items"]
    assert not find()
    save.evaluate("el => el.click()")
    reader.wait_for_timeout(150)
    assert not find()
    save.click()
    expect(reader.locator("tc-collection-status")).to_have_text("已收藏至例句本")
    assert find()[0]["source_text"] == EN and find()[0]["content"] == ZH
    assert not engine.store.list_records()
    workbench = context.new_page()
    workbench.goto(server.url + "/#materials")
    expect(workbench.locator("#final-list button")).to_have_count(1)
    workbench.click("#final-list button")
    expect(workbench.locator("#final-meta")).to_contain_text("浏览器扩展")
    workbench.fill("#final-notes", "保留我的个人笔记")
    workbench.click("#final-save")
    expect(workbench.locator("#final-title")).to_have_text("例句本 · V2")
    workbench.click("#final-back")
    reader.bring_to_front()
    reader.goto("https://example.test/reverse")
    reader.locator("p").evaluate("(p, text) => p.textContent = text", ZH)
    reader.locator("p").hover()
    reader.keyboard.press("Alt+t")
    save.click()
    expect(reader.locator("tc-collection-status")).to_have_text("已收藏至例句本")
    assert len(find()) == 1 and find()[0]["current_version"] == 2
    workbench.bring_to_front()
    workbench.click("#material-refresh")
    workbench.click("#final-list button")
    expect(workbench.locator("#final-notes")).to_have_value("保留我的个人笔记")
    workbench.click("#final-back")
    # Chromium's native menu isn't part of the page DOM. Invoke the actual registered
    # handler in the service worker with the same selection payload.
    for kind, text, name in [("word", "focus", "生词本"), ("expression", "regain focus", "表达库")]:
        sw.evaluate("""async ([kind, text]) => {
          const [tab] = await chrome.tabs.query({url: 'https://example.test/*'});
          await handleContextMenu({menuItemId:'tc-collect-' + kind, selectionText:text}, tab);
        }""", [kind, text])
        expect(reader.locator("tc-collection-status")).to_have_text("已收藏至" + name)
        workbench.click(f'[data-kind="{kind}"]')
        expect(workbench.locator("#final-list button")).to_contain_text(text)
        workbench.click("#final-list button")
        expect(workbench.locator("#final-source")).to_have_text(text)
        if kind == "word":
            assert workbench.input_value("#final-us")
        workbench.click("#final-back")


def main():
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        root = Path(tmp)
        cfg = AppConfig(glossary_path=root / "glossary.json", db_path=root / "test.db", web_port=0)
        engine = TranslationEngine(cfg)
        engine.translate_batch = translate
        server = WorkbenchServer(cfg, engine, port=0, icon_path=root / "tc.ico")
        server.start()
        ext = Path(__file__).resolve().parents[1] / "extension"
        try:
            context = pw.chromium.launch_persistent_context(
                str(root / "browser"), channel="chromium", headless=True,
                executable_path=os.getenv("TC_CHROMIUM"),
                args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            try:
                check(context, server, engine)
            finally:
                context.close()
        finally:
            server.stop()
            engine.close()


if __name__ == "__main__":
    main()
