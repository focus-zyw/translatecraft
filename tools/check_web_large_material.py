"""Save and export large Unicode revisions against a temporary workbench database."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import expect

from tools.check_web_practice import run
from tools.check_web_versions import download
from translatecraft.cache import TranslationResult
from translatecraft.engine import TranslationEngine


def check(browser, origin, store):
    page = browser.new_page()
    page.set_default_timeout(6000)
    source = "Example. " * 9999 + "End."
    generated = "翻译稿。" * 24000
    draft = generated + "（修订）"
    page.goto(origin)
    with patch.object(TranslationEngine, "translate", return_value=TranslationResult(
            source, "en2zh", 1, "fixture", generated, generated)):
        page.fill("#source-input", source)
        page.click("#submit-btn")
        page.click("#final-create")
    field = page.locator("#final-text")
    expect(field).to_be_visible()
    assert field.input_value() == generated
    field.fill(draft)
    page.click("#final-save")
    status = page.locator("#final-status")
    expect(status).not_to_contain_text("正在写入")
    print(status.text_content())
    assert field.input_value() == draft
    assert "已保存 V1" in status.text_content()
    first = download(page)
    assert first["source_text"] == source
    assert first["versions"][0]["generated"] == generated
    assert first["versions"][0]["content"] == draft
    key = dict(action="get", id=first["id"])
    # Programmatic drafts (e.g. generated text) can exceed textarea maxlength.
    invalid = "长" * 100001
    field.evaluate("""(el, value) => {
        el.value = value;
        el.dispatchEvent(new Event('input', {bubbles:true}));
    }""", invalid)
    page.click("#final-save")
    expect(status).to_contain_text("100000")
    assert field.input_value() == invalid
    assert store.material_request(key)["material"] == first
    revised = draft + "二"
    field.fill(revised)
    page.click("#final-save")
    expect(status).to_contain_text("已保存 V2")
    saved = download(page)
    assert [v["content"] for v in saved["versions"]] == [revised, draft]
    assert all(v["generated"] == generated for v in saved["versions"])
    assert store.material_request(key)["material"] == saved
    page.close()
    print("Large final, rejected draft, explicit revision and full export passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
