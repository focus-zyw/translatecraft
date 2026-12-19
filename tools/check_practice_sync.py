"""Verify preference and checkpoint handoff using an isolated MV3 browser profile."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

from tools.check_practice_clients import SOURCE, TARGET
from translatecraft import practice, speech_config
from translatecraft.cache import TranslationResult
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.hud_ui import GhostHudApp
from translatecraft.web_server import WorkbenchServer, _WorkbenchHandler


original_post = _WorkbenchHandler.do_POST


def fixture_post(handler):
    if handler.path.startswith("/api/warmup"):
        return handler._send_json({})
    if handler.path != "/api/translate/batch":
        return original_post(handler)
    payload = handler._read_json_body()
    handler.send_response(200)
    handler.end_headers()
    for item in payload["items"]:
        result = {"type": "item", "item": {"id": item["id"], "translation": TARGET}}
        handler.wfile.write((json.dumps(result) + "\n").encode())
    handler.wfile.write(b'{"type":"done"}\n')


def run(root, executable):
    from playwright.sync_api import sync_playwright, expect

    key = practice.material_id("en-US", SOURCE, TARGET)
    cfg = AppConfig(config_path=root/"config.json", db_path=root/"data.db",
                    glossary_path=root/"terms.json", auto_copy_gear1=False)
    engine = TranslationEngine(cfg)
    server = WorkbenchServer(cfg, engine, port=0, icon_path=root/"test.ico")
    sample = TranslationResult(SOURCE, "en2zh", 1, "demo", TARGET, TARGET)
    engine.store.set_starred(engine.store.record(sample), True)
    speech_config.save_rate(1.25)
    ext = Path(__file__).resolve().parents[1]/"extension"

    def open_hud():
        app = GhostHudApp(config=cfg, engine=engine)
        app._pinned = True
        app._current_source = SOURCE
        app._effective_direction = "en2zh"
        app._render_result(sample)
        app.show()
        app._toggle_practice()
        app.root.update()
        return app

    def review(page):
        page.goto(server.url)
        page.on("dialog", lambda d: d.accept())
        page.click("#tab-history")
        page.click("#review-start")
        page.click("#review-action")
        page.click("#practice summary")

    def saved(done):
        item = practice.exchange({"key": key})["progress"]
        assert item == {"done": done, "order": "reverse", "rounds": 3}, item
        print("Persisted", done, "of 6", flush=True)

    def hud_wait(needle):
        deadline = monotonic() + 15
        while monotonic() < deadline:
            hud.root.update()
            event = hud._ui_queue.get(timeout=10)
            hud._handle_queue_event(*event)
            if needle in hud.speech_label.cget("text"):
                return
        raise AssertionError(needle)

    hud = None
    try:
        origin = server.start()
        with sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(
                root/"profile", executable_path=executable, channel="chromium", headless=False,
                ignore_default_args=["--mute-audio"],
                args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            try:
                worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
                worker.evaluate("port => chrome.storage.local.set({port})", server.port)
                work = ctx.new_page()
                work.goto(origin)
                work.click("#tab-learning")
                work.fill("#learn-goal", "7")
                work.click("#learn-form button")
                expect(work.locator("#learn-count")).to_have_text("0 / 7 项")
                review(work)
                work.select_option("#practice-gap", "0")
                work.wait_for_timeout(350)
                page = ctx.new_page()
                page.route(origin+"/article", lambda r: r.fulfill(
                    content_type="text/html", body=f"<article><p>{SOURCE}</p></article>"))
                page.goto(origin+"/article")
                page.wait_for_timeout(650)
                page.locator("p").hover()
                page.keyboard.press("Alt+t")
                block = page.locator("tc-bilingual-block")
                block.get_by_text("跟读", exact=True).click()
                expect(block.get_by_label("跟读留白")).to_have_value("0")
                # Playwright select_option emits synthetic change events. The
                # extension accepts only genuine input for shared preferences.
                block.get_by_label("顺序").press("ArrowDown")
                expect(block.get_by_label("顺序")).to_have_value("reverse")
                for _ in range(40):
                    if practice.exchange({})["prefs"].get("order") == "reverse":
                        break
                    page.wait_for_timeout(50)
                hud = open_hud()
                assert hud.practice_options["order"] == "reverse", hud.practice_options
                hud.rounds_btn.event_generate("<ButtonRelease-1>", x=4, y=4)
                hud.hide()
                hud.root.destroy()
                hud = None
                work.bring_to_front()
                expect(work.locator("#practice-rounds")).to_have_value("3", timeout=6500)
                expect(work.locator("#practice-order")).to_have_value("reverse")
                work.click("#practice-start")
                expect(work.locator("#speech-info")).to_contain_text("1/3 轮 · 原文", timeout=15000)
                work.click("#speech-stop")
                work.wait_for_timeout(400)
                saved(1)
                page.bring_to_front()
                block.get_by_text("继续训练", exact=True).click(timeout=6500)
                expect(block.get_by_label("朗读状态")).to_contain_text("1/3 轮 · 原文")
                expect(block.get_by_label("朗读状态")).to_contain_text("2/3 轮 · 译文")
                block.get_by_text("停止", exact=True).click()
                page.wait_for_timeout(400)
                saved(2)
                hud = open_hud()
                assert hud.resume_btn.winfo_ismapped()
                hud.resume_btn.event_generate("<ButtonRelease-1>", x=4, y=4)
                hud_wait("2/3 轮 · 译文 · 朗读中")
                hud_wait("2/3 轮 · 原文 · 朗读中")
                hud.hide()
                saved(3)
                work.close()
                page.close()
                server.stop()
                server.start()
                work = ctx.new_page()
                review(work)
                work.click("#practice-resume")
                expect(work.locator("#speech-info")).to_contain_text("2/3 轮 · 原文")
                expect(work.locator("#speech-info")).to_contain_text("训练完成", timeout=18000)
                expect(work.locator("#practice-saved")).to_contain_text("上次训练已完成")
                saved(6)
                assert not work.locator("#practice-resume").is_visible()
                work.click("#review-action")
                expect(work.locator("#review-save")).to_contain_text("已保存")
                work.click("#review-close")
                work.click("#tab-learning")
                expect(work.locator("#learn-count")).to_have_text("7 / 7 项")
                expect(work.locator("#learn-detail")).to_contain_text("跟读 6 · 记住了 1")
                expect(work.locator("#learn-status")).to_contain_text("已达成")
                work.set_viewport_size({"width": 375, "height": 740})
                assert work.locator("#panel-learning").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
                print("Learning goal, 6 training sides + 1 review and narrow layout passed")
                print("Preference sync, restart and three-way handoff passed")
            finally:
                ctx.close()
    finally:
        if hud:
            hud.hide()
            hud.root.destroy()
        server.stop()
        engine.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        with patch.object(speech_config, "RATE_FILE", root/"rate"), patch.object(_WorkbenchHandler, "do_POST", fixture_post):
            run(root, args.chromium)
