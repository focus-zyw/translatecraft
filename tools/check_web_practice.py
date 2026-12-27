"""Exercise two real workbench pages with local HTTP, temporary SQLite and controlled audio."""

import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from playwright.sync_api import expect, sync_playwright

from translatecraft import learning, practice, speech_config
from translatecraft.cache import TranslationResult
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from tools.check_practice_clients import SOURCE, TARGET

with patch.dict(sys.modules, {"translatecraft.win32_integration": Mock()}):
    from translatecraft import web_server


KEY = practice.material_id("en-US", SOURCE, TARGET)


def open_review(browser, origin):
    page = browser.new_page()
    page.set_default_timeout(6000)
    page.on("dialog", lambda dialog: dialog.accept())
    page.add_init_script("""window.Audio = class {
        constructor(src) { this.src = src; }
        load() {}
        removeAttribute() {}
        async play() { window.playing = this; this.onplaying?.(); }
        pause() { if (window.playing === this) window.playing = null; }
    }""")
    page.goto(origin)
    page.click("#tab-history")
    page.click("#review-start")
    page.click("#review-action")
    page.click("#practice summary")
    expect(page.locator("#practice-order")).to_have_value("both")
    expect(page.locator("#practice-rounds")).to_have_value("1")
    expect(page.locator("#practice-gap")).to_have_value("0")
    return page


def finish_side(page, target=False):
    page.wait_for_function("!!window.playing")
    expect(page.locator("#speak-target.is-playing" if target else "#speak-source.is-playing")).to_be_visible()
    page.evaluate("window.playing.onended()")


def check(browser, origin, store):
    sample = TranslationResult(SOURCE, "en2zh", 1, "demo", TARGET, TARGET)
    store.set_starred(store.record(sample), True)
    practice.exchange({"prefs": {"order": "both", "rounds": 1, "gap": 0}})
    a = open_review(browser, origin)
    a.click("#practice-start")
    finish_side(a)
    a.wait_for_function("!!window.playing")
    a.click("#speech-stop")
    expect(a.locator("#practice-resume")).to_be_visible()
    first = practice.exchange({"key": KEY})
    assert first["progress"]["done"] == 1, first

    b = open_review(browser, origin)
    b.click("#practice-resume")
    b.wait_for_function("!!window.playing")
    a.click("#practice-start")
    finish_side(a)
    a.wait_for_function("!!window.playing")
    a.click("#speech-stop")
    expect(a.locator("#practice-resume")).to_be_visible()
    second = practice.exchange({"key": KEY})
    assert second["session"] != first["session"] and second["progress"]["done"] == 1
    with b.expect_response(lambda r: r.url.endswith("/api/practice") and r.status == 409):
        finish_side(b, target=True)
    expect(b.locator("#speech-info")).to_contain_text("未确认")
    expect(b.locator("#practice-resume")).to_be_visible()
    assert practice.exchange({"key": KEY}) == second

    writes = []

    def drop_reply(route):
        body = route.request.post_data_json
        if "progress" not in body:
            route.continue_()
            return
        response = route.fetch()
        writes.append((response.status, body["session"], body["progress"]["done"]))
        route.abort("failed")

    b.route("**/api/practice", drop_reply)
    b.click("#practice-resume")
    finish_side(b, target=True)
    expect(b.locator("#practice-saved")).to_contain_text("上次训练已完成")
    assert writes == [(200, second["session"], 2)], writes
    assert practice.exchange({"key": KEY})["progress"]["done"] == 2
    assert learning.summary(None)["lifetime"] == 3
    expect(b.locator("#speech-info")).to_contain_text("训练完成")
    print("Workbench resume, stale session rejection and lost acknowledgement passed")


def run(root, executable, scenario=check):
    cfg = AppConfig(config_path=root/"config.json", db_path=root/"data.db", glossary_path=root/"terms.json")
    engine = TranslationEngine(cfg)
    server = web_server.WorkbenchServer(cfg, engine, port=0, icon_path=root/"test.ico")
    try:
        with (patch.object(speech_config, "RATE_FILE", root/"rate"),
              patch.object(web_server, "is_launch_at_startup_enabled", return_value=False),
              patch.object(web_server, "azure_available", return_value=False),
              patch.object(web_server, "warm_azure"),
              patch.object(web_server, "synthesize", return_value=("audio/wav", b"fixture")),
              sync_playwright() as pw):
            browser = pw.chromium.launch(executable_path=executable, headless=True)
            try:
                scenario(browser, server.start(), engine.store)
            finally:
                browser.close()
    finally:
        server.stop()
        engine.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium)
