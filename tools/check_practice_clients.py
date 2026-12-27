"""Opt-in HUD, unpacked extension and headless content-script practice checks."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import queue
from tempfile import TemporaryDirectory
import threading
from time import monotonic, sleep
from unittest.mock import patch

from translatecraft import speech_config, practice
from translatecraft.cache import TranslationResult
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine


SOURCE = "Open the book."
TARGET = "打开书。"


def check_hud(root, azure=False):
    from translatecraft.hud_ui import GhostHudApp

    cfg = AppConfig(config_path=root/"config.json", db_path=root/"data.db",
                    glossary_path=root/"terms.json", auto_copy_gear1=False)
    engine = TranslationEngine(cfg)
    hud = GhostHudApp(config=cfg, engine=engine)
    played = []
    started = monotonic()

    def click(button):
        hud.root.update()
        assert button.winfo_ismapped(), button
        assert button.winfo_rootx() + button.winfo_reqwidth() <= hud.root.winfo_rootx() + hud.root.winfo_width()
        button.event_generate("<ButtonRelease-1>", x=5, y=5)
        hud.root.update()

    def wait_for(label, timeout=20):
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            hud.root.update()
            try:
                kind, payload = hud._ui_queue.get(timeout=0.03)
            except queue.Empty:
                continue
            hud._handle_queue_event(kind, payload)
            message = hud.speech_label.cget("text")
            if azure and kind == "speech":
                print(round(monotonic() - started, 2), message, flush=True)
            if azure and "改用本机" in message:
                raise AssertionError(message)
            if message.endswith("朗读中"):
                played.append(message)
            if label in message:
                return
        raise AssertionError((label, hud.speech_label.cget("text"), played))

    try:
        hud._pinned = True
        hud._current_source = SOURCE
        hud._effective_direction = "en2zh"
        hud._render_result(TranslationResult(SOURCE, "en2zh", 1, "demo", TARGET, TARGET))
        hud.show()
        if azure:
            hud._cycle_provider()
            assert hud._speech_provider == "azure"
        click(hud.practice_btn)
        click(hud.gap_btn)
        click(hud.train_btn)
        wait_for("训练完成")
        assert [s.split(" · ")[1] for s in played] == ["原文", "译文"] * 2, played
        assert len(hud._speech._cache) == 2
        assert all(key[0] == ("azure" if azure else "local") for key in hud._speech._cache)
        click(hud.order_btn)
        click(hud.gap_btn)
        click(hud.train_btn)
        wait_for("请跟读")
        assert "译文" in played[-1]
        click(hud.pause_gap_btn)
        wait_for("已暂停")
        sleep(2.2)
        assert hud._ui_queue.empty()
        click(hud.pause_gap_btn)
        wait_for("请跟读")
        click(hud.skip_gap_btn)
        wait_for("朗读中")
        assert "原文" in played[-1]
        wait_for("请跟读")
        click(hud.order_btn)
        click(hud.gap_btn)
        click(hud.gap_btn)
        click(hud.gap_btn)
        click(hud.gap_btn)
        click(hud.train_btn)
        wait_for("训练完成")
        assert [s.split(" · ")[1] for s in played[-2:]] == ["原文", "原文"]
        click(hud.gap_btn)
        click(hud.train_btn)
        wait_for("请跟读")
        hud.hide()
        sleep(2.2)
        assert hud._ui_queue.empty()
        print("HUD:", "Azure" if azure else "local",
              "two rounds, cache, reverse order, source loop, gap controls and hide passed", flush=True)
    finally:
        hud.hide()
        hud.root.destroy()
        engine.close()


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        if self.path == "/api/speech/rate":
            self.send_header("Content-Type", "application/json")
            data = b'{"rate":1.5}'
        else:
            self.send_header("Content-Type", "text/html")
            data = f"<article><p>{SOURCE}</p></article>".encode()
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.path == "/api/practice":
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(practice.exchange(payload)).encode())
            return
        self.send_response(200)
        self.end_headers()
        if self.path == "/api/translate/batch":
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            for item in payload["items"]:
                result = {"type": "item", "item": {"id": item["id"], "translation": TARGET}}
                self.wfile.write((json.dumps(result) + "\n").encode())
            self.wfile.write(b'{"type":"done"}\n')


def check_extension(root, executable, mock_runtime=False):
    from playwright.sync_api import sync_playwright, expect

    ext = Path(__file__).resolve().parents[1] / "extension"
    with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server, sync_playwright() as pw:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        ctx = pw.chromium.launch_persistent_context(
            root/"profile", executable_path=executable, channel="chromium", headless=mock_runtime,
            ignore_default_args=[] if mock_runtime else ["--mute-audio"],
            args=[] if mock_runtime else [f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
        try:
            if not mock_runtime:
                worker = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
                worker.evaluate("port => chrome.storage.local.set({port})", server.server_port)
            page = ctx.new_page()
            page.set_default_timeout(10000)
            page.goto(f"http://127.0.0.1:{server.server_port}/article")
            if mock_runtime:
                page.expose_function("practiceKey", practice.material_id)
                page.add_style_tag(path=ext/"content.css")
                page.add_script_tag(path=Path(__file__).with_name("practice_fixture.js"))
                page.add_script_tag(path=ext/"content.js")
            page.wait_for_timeout(600)
            page.locator("p").hover()
            page.keyboard.press("Alt+t")
            block = page.locator("tc-bilingual-block")
            status = block.get_by_label("朗读状态")

            def click(name):
                block.get_by_role("button", name=name, exact=True).click()

            click("跟读")
            block.get_by_label("跟读留白").press("ArrowDown")
            expect(block.get_by_label("跟读留白")).to_have_value("0")
            click("开始训练")
            for turn in (1, 2):
                for side in ("原文", "译文"):
                    expect(status).to_contain_text(f"{turn}/2 轮 · {side} · 朗读中")
            expect(status).to_contain_text("训练完成")
            key = practice.material_id("en-US", SOURCE, TARGET)
            assert practice.exchange({"key": key})["progress"] == {"order": "both", "rounds": 2, "done": 4}
            block.get_by_label("顺序").press("ArrowDown")
            block.get_by_label("跟读留白").press("ArrowDown")
            click("开始训练")
            expect(status).to_contain_text("译文 · 请跟读")
            click("暂停")
            page.wait_for_timeout(2200)
            expect(status).to_contain_text("已暂停")
            click("继续")
            click("跳过")
            expect(status).to_contain_text("原文 · 朗读中")
            click("停止")
            page.wait_for_timeout(2400)
            expect(status).to_have_text("")
            block.get_by_label("顺序").press("End")
            block.get_by_label("跟读留白").press("ArrowUp")
            click("开始训练")
            for turn in (1, 2):
                expect(status).to_contain_text(f"{turn}/2 轮 · 译文 · 朗读中")
            expect(status).to_contain_text("训练完成")
            block.get_by_label("跟读留白").press("ArrowDown")
            click("开始训练")
            expect(status).to_contain_text("请跟读")
            if mock_runtime:
                page.evaluate("document.documentElement.dataset.hold = 'yes'")
                click("跳过")
                expect(status).to_contain_text("朗读中")
            page.locator("article").evaluate("el => el.remove()")
            if mock_runtime:
                assert page.evaluate("document.documentElement.dataset.cancelled === 'yes'")
            page.wait_for_timeout(2400)
            assert not page.evaluate("speechSynthesis.speaking || speechSynthesis.pending")
            if mock_runtime:
                assert practice.exchange({"key": key})["progress"] == {"order": "target", "rounds": 2, "done": 1}
            print("Content script (mock runtime):" if mock_runtime else "Extension:",
                  "two rounds, reverse, pause, skip, stop and removal passed", flush=True)
        finally:
            ctx.close()
            server.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    parser.add_argument("--mock-runtime", action="store_true",
                        help="Headless content script check with simulated extension messaging and speech")
    parser.add_argument("--azure", action="store_true", help="Use Azure quota for the two fixed HUD samples")
    parser.add_argument("--client", choices=["hud", "extension", "both"], default="both")
    args = parser.parse_args()
    if args.mock_runtime and args.client != "extension":
        parser.error("--mock-runtime requires --client extension")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        if args.client != "extension":
            with patch.object(speech_config, "RATE_FILE", root/"rate"):
                speech_config.save_rate(1.5)
                check_hud(root, args.azure)
        if args.client != "hud":
            with patch.object(speech_config, "RATE_FILE", root/"browser"/"rate"):
                check_extension(root, args.chromium, args.mock_runtime)
