"""Verify workbench examples and missing-Codex guidance without a configured provider."""

import argparse
from pathlib import Path
from socket import socket
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from tools.check_web_practice import AppConfig, TranslationEngine, web_server
from translatecraft.codex_worker import WorkerStreamError


def check(browser, origin, screenshot):
    for width, height in [(1440, 900), (800, 600)]:
        page = browser.new_page(viewport={"width": width, "height": height})
        external, translations = [], []

        def local_only(route):
            request = route.request
            if not request.url.startswith(origin + "/"):
                external.append(request.url)
                route.abort()
                return
            if request.url.endswith("/api/translate/stream"):
                translations.append(request.post_data_json)
            route.continue_()

        page.route("**/*", local_only)
        page.goto(origin)
        source = page.locator("#source-input")
        preview = page.locator("#source-preview")
        samples = page.get_by_role("group", name="填入示例")
        markdown = samples.get_by_role("button", name="Markdown 文档示例 · 预览")
        error = page.locator("#error-banner")

        # An example can be opened before any backend or model has been configured.
        markdown.press("Enter")
        expect(preview).to_be_visible()
        expect(preview).to_contain_text("并发幂等设计指南")
        expect(preview.get_by_role("table")).to_be_visible()
        expect(error).to_be_hidden()
        expect(page.locator("#output-live")).to_have_attribute("aria-busy", "false")
        expect(page.locator("#empty-state")).to_be_visible()
        assert translations == []
        if screenshot and width == 1440:
            page.screenshot(path=screenshot, animations="disabled")

        # A different example requires permission to replace the current draft.
        page.locator("#source-preview-btn").click()
        source.fill("Unsaved workbench draft.")
        plain = samples.get_by_role("button", name="短词命名")
        page.once("dialog", lambda prompt: prompt.dismiss())
        plain.click()
        expect(source).to_have_value("Unsaved workbench draft.")
        page.once("dialog", lambda prompt: prompt.accept())
        plain.click()
        expect(source).to_have_value("并发幂等锁")
        expect(preview).to_be_hidden()
        assert translations == []

        # Ctrl+Enter still sends the explicit request through the real local HTTP API.
        page.evaluate("window.scrollTo(0, 0)")
        source.press("Control+Enter")
        expect(error).to_contain_text("找不到本机 Codex CLI")
        expect(error).to_be_in_viewport(ratio=1)
        if width == 800:
            expect(error).to_be_focused()
        expect(error).not_to_contain_text("missing-codex-fixture")
        expect(source).to_have_value("并发幂等锁")
        assert [payload["text"] for payload in translations] == ["并发幂等锁"]
        settings = error.get_by_role("button", name="查看运行设置")
        settings.press("Enter")
        expect(page.locator("#tab-settings")).to_be_focused()
        model = page.locator("#set-g1-model")
        expect(model).to_have_value("fixture-model")
        model.fill("unsaved-model")
        settings.click()
        expect(model).to_have_value("unsaved-model")
        expect(page.locator("#settings-dirty-badge")).to_be_visible()
        expect(source).to_have_value("并发幂等锁")
        assert len(translations) == 1 and not external
        if width == 800:
            release = Event()

            def denied(**kwargs):
                assert release.wait(10)
                raise WorkerStreamError("unexpected status 403 Forbidden: fixture")

            with patch.object(TranslationEngine, "_run_turn", side_effect=denied):
                page.locator("#nav-translate").click()
                source.fill("Stay in the learning view after a delayed failure.")
                try:
                    source.press("Control+Enter")
                    expect(page.locator("#output-live")).to_have_attribute("aria-busy", "true")
                    page.locator("#nav-learn").click()
                    expect(page.locator("#tab-learning")).to_be_focused()
                finally:
                    release.set()
                expect(error).to_contain_text("HTTP 403")
                expect(page.locator("#tab-learning")).to_be_focused()
            assert len(translations) == 2 and not external
        page.close()
        print(f"{width}×{height}: zero automatic requests, preview, draft confirmation, explicit shortcut and settings passed")


def check_translation_failures(browser, origin):
    page = browser.new_page()
    outside = []
    attempts = []

    def local_only(route):
        if route.request.url.startswith(origin + "/"):
            route.continue_()
        else:
            outside.append(route.request.url)
            route.abort()

    failures = [
        ("unexpected status 401 Unauthorized: sign-in expired; /fixture/private-config; fixture-auth-marker",
         "HTTP 401", "重新登录 Codex"),
        ("unexpected status 403 Forbidden: /fixture/private-config; fixture-auth-marker",
         "HTTP 403", "账号和模型访问权限"),
        ('unexpected status 404 Not Found: {"error":{"code":"model_not_found","message":"fixture-auth-marker"}}',
         "模型不可用", "核对模型名称"),
        ("The model does not exist or you do not have access to it.", "模型不可用", "核对模型名称"),
    ]

    def provider(**kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            return "已完成的译文", {}, "fixture"
        if len(attempts) <= len(failures) + 1:
            raise WorkerStreamError(failures[len(attempts) - 2][0])
        raise WorkerStreamError("模型未返回有效译文，请重试。")

    page.route("**/*", local_only)
    page.goto(origin)
    source = page.locator("#source-input")
    source.fill("Synthetic translation to keep.")
    result, error = page.locator("#gear1-prose"), page.locator("#error-banner")
    with patch.object(TranslationEngine, "_run_turn", side_effect=provider):
        source.press("Control+Enter")
        expect(result).to_contain_text("已完成的译文")
        for count, (_, label, guidance) in enumerate(failures, start=2):
            page.locator("#regenerate-btn").click()
            expect(error).to_contain_text(label)
            expect(error).to_contain_text(guidance)
            expect(error).not_to_contain_text("/fixture/private-config")
            expect(error).not_to_contain_text("fixture-auth-marker")
            expect(source).to_have_value("Synthetic translation to keep.")
            expect(result).to_contain_text("已完成的译文")
            error.get_by_role("button", name="查看运行设置").click()
            expect(page.locator("#tab-settings")).to_be_focused()
            assert len(attempts) == count
        page.locator("#regenerate-btn").click()
        expect(error).to_contain_text("模型未返回有效译文，请重试。")
        assert len(attempts) == len(failures) + 2 and not outside
    page.close()
    print("401, 403 and two unavailable-model shapes retain the previous result and give safe guidance")


def main(executable, screenshot):
    external = []
    original_connect = socket.connect

    def local_connect(sock, address):
        if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1"):
            external.append(address)
            raise AssertionError("unexpected external network")
        return original_connect(sock, address)

    with TemporaryDirectory() as folder, sync_playwright() as pw:
        root = Path(folder)
        with (patch.object(Path, "home", return_value=root), patch.object(socket, "connect", local_connect),
              patch.object(web_server, "is_launch_at_startup_enabled", return_value=False),
              patch.object(web_server, "azure_available", return_value=False), patch.object(web_server, "warm_azure"),
              patch.object(web_server, "synthesize", side_effect=AssertionError("unexpected audio"))):
            cfg = AppConfig(config_path=root/"settings.json", glossary_path=root/"terms.json", db_path=root/"data.db",
                            codex_path=str(root/"missing-codex-fixture"), gear1_model="fixture-model")
            engine = TranslationEngine(cfg)
            server = web_server.WorkbenchServer(cfg, engine, port=0, icon_path=root/"test.ico")
            browser = pw.chromium.launch(executable_path=executable)
            try:
                origin = server.start()
                check(browser, origin, screenshot)
                check_translation_failures(browser, origin)
                assert not external, external
            finally:
                browser.close()
                server.stop()
                engine.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    parser.add_argument("--screenshot", type=Path)
    args = parser.parse_args()
    main(args.chromium, args.screenshot)
