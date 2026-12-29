"""Check temporary history and independent practice storage with synthetic data."""
import argparse
from contextlib import closing, contextmanager
from pathlib import Path
import socket
import sqlite3
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from tools.check_web_practice import AppConfig, TranslationEngine, finish_side, practice, speech_config, web_server


@contextmanager
def backend(root, database=None, *, port=0):
    cfg = AppConfig(config_path=root/"config.json", glossary_path=root/"terms.json", db_path=database)
    engine = TranslationEngine(cfg)
    server = web_server.WorkbenchServer(cfg, engine, port=port, icon_path=root/"test.ico")
    try:
        yield server.start()
    finally:
        server.stop()
        engine.close()


def check(root, browser):
    source = "Synthetic source " + uuid4().hex + "."
    target = "Synthetic result " + uuid4().hex + "."
    key = practice.material_id("en-US", source, target)
    blocked, calls = [], []
    connect = socket.socket.connect

    def local(sock, address):
        if address[0] != "127.0.0.1":
            blocked.append("server")
            raise AssertionError("external request")
        return connect(sock, address)

    def provider(*, prompt, **kwargs):
        assert source in prompt
        calls.append(prompt)
        return target, {}, "fixture"

    def open_page(origin):
        page = browser.new_page()
        page.set_default_timeout(6000)
        def intercept(route):
            if route.request.url.startswith(origin + "/"):
                route.continue_()
            else:
                blocked.append("browser")
                route.abort()
        page.route("**/*", intercept)
        page.add_init_script("""window.Audio = class {
          load() {} removeAttribute() {} pause() { window.playing = null; }
          async play() { window.playing = this; this.onplaying?.(); }
        }""")
        page.goto(origin, wait_until="networkidle")
        page.click("#tab-history")
        return page

    def translate(page):
        page.fill("#source-input", source)
        page.click("#submit-btn")
        expect(page.locator("#gear1-prose")).to_contain_text(target)
        expect(page.locator("#history-list")).to_contain_text(source)

    with (patch.object(Path, "home", return_value=root), patch.object(speech_config, "RATE_FILE", root/"rate"),
          patch.object(socket.socket, "connect", local), patch.object(TranslationEngine, "_run_turn", side_effect=provider),
          patch.object(web_server, "is_launch_at_startup_enabled", return_value=False),
          patch.object(web_server, "azure_available", return_value=False), patch.object(web_server, "warm_azure"),
          patch.object(web_server, "synthesize", return_value=("audio/wav", b"fixture"))):
        with backend(root) as origin:
            page = open_page(origin)
            expect(page.locator("#history-list")).to_contain_text("暂无记录")
            hint = page.locator(".history-toolbar-right .telemetry-text")
            expect(hint).to_contain_text("临时模式")
            expect(hint).to_contain_text("跟读进度另存本机")
            expect(page.locator("#history-list")).not_to_contain_text("持久化")
            translate(page)
            page.click("#submit-btn")
            expect(page.locator("#latency-badge")).to_contain_text("缓存命中")
            assert len(calls) == 1
            assert not page.request.get(origin+"/api/review").json()["persistent"]
            page.click(".history-star-btn")
            expect(page.locator(".history-star-btn")).to_have_attribute("aria-pressed", "true")
            expect(page.locator("#toast")).to_contain_text("临时收藏")
            page.click("#final-create")
            expect(page.locator("#final-status")).to_contain_text("临时模式")
            page.click("#final-close")
            expect(page.locator("#source-input")).to_have_value(source)
            expect(page.locator("#gear1-prose")).to_contain_text(target)
            for endpoint, payload, ref in [
                ("materials", dict(action="save", kind="sentence", source_text=source, content=target, base=0), origin),
                ("materials/collect", dict(kind="sentence", english=source, chinese=target), "chrome-extension://"+"a"*32),
            ]:
                response = page.request.post(origin+"/api/"+endpoint, data=payload, headers={"Origin": ref})
                assert response.status == 503 and "临时模式" in response.json()["error"]
            page.click("#practice summary")
            page.select_option("#practice-gap", "0")
            page.click("#practice-start")
            finish_side(page)
            page.wait_for_function("!!window.playing")
            page.click("#speech-stop")
            expect(page.locator("#practice-resume")).to_be_visible()
            page.close()
        assert practice.exchange({"key": key})["progress"]["done"] == 1
        with backend(root) as origin:
            page = open_page(origin)
            expect(page.locator("#history-list")).to_contain_text("暂无记录")
            assert not page.request.get(origin+"/api/history").json()["items"]
            translate(page)
            assert len(calls) == 2
            page.click("#practice summary")
            expect(page.locator("#practice-resume")).to_be_visible()
            page.click("#practice-resume")
            page.wait_for_function("!!window.playing")
            with closing(sqlite3.connect(root/"practice.sqlite3")) as lock:
                lock.execute("BEGIN IMMEDIATE")
                finish_side(page, target=True)
                expect(page.locator("#practice-saved")).to_contain_text("未能保存")
            page.click("#speech-stop")
            expect(page.locator("#practice-saved")).to_contain_text("已练 1/4")
            storage = page.evaluate("JSON.stringify([localStorage, sessionStorage])")
            assert source not in storage and target not in storage
            page.close()
        assert practice.exchange({"key": key})["progress"]["done"] == 1
        for file in root.rglob("*"):
            if file.is_file():
                data = file.read_bytes()
                assert all(text.encode() not in data for text in (source, target)), file.name
        database = root/"persistent.db"
        with backend(root, database) as origin:
            page = open_page(origin)
            expect(page.locator("#history-list")).to_contain_text("暂无记录")
            expect(page.locator(".history-toolbar-right")).to_contain_text("SQLite")
            translate(page)
            page.click("#final-create")
            page.click("#final-save")
            expect(page.locator("#final-status")).to_contain_text("已保存 V1")
            page.close()
        with backend(root, database) as origin:
            page = open_page(origin)
            expect(page.locator("#history-list")).to_contain_text(source)
            result = page.request.post(origin+"/api/materials", headers={"Origin": origin},
                data=dict(action="get", source_text=source, direction="en2zh", kind="final"))
            assert result.json()["material"]["versions"][0]["content"] == target
            page.close()
        assert len(calls) == 3 and not blocked, blocked
        print("Temporary history/cache restart, collection refusal, practice resume and explicit persistent save passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as folder, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=parser.parse_args().chromium)
        try:
            check(Path(folder), browser)
        finally:
            browser.close()
