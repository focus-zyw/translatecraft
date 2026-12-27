"""Exercise production translation HTTP streaming, history and caches with a scripted provider."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from playwright.sync_api import expect

from tools.check_web_practice import run
from translatecraft.engine import TranslationEngine


SOURCE = "# Release notes\n\nThe update is ready."
FRESH = "# 更新说明\n\n更新已就绪。"


def check(browser, origin, store):
    calls = []
    release = Event()

    def provider(*, prompt, on_delta, **kwargs):
        calls.append(prompt)
        if len(calls) == 1:
            on_delta("旧请求")
            assert release.wait(15)
            return "先前的结果", {}, "fixture"
        if len(calls) == 2:
            return FRESH, {}, "fixture"
        if len(calls) == 3:
            return "```markdown\n\n```", {}, "fixture"
        raise AssertionError("Unexpected provider request")

    a, b = browser.new_page(), browser.new_page()
    for page in (a, b):
        page.set_default_timeout(6000)
        page.goto(origin)
        page.fill("#source-input", SOURCE)

    def verify_saved():
        rows = store.list_records()
        assert len(rows) == 1 and rows[0]["translation"] == FRESH, rows
        assert rows[0]["source_text"] == SOURCE
        with store._lock:
            cache = store._conn.execute("SELECT translation FROM translation_cache").fetchall()
        assert [row[0] for row in cache] == [FRESH]

    with patch.object(TranslationEngine, "_run_turn", side_effect=provider):
        try:
            a.click("#submit-btn")
            expect(a.locator("#gear1-prose")).to_contain_text("旧请求")
            b.click("#regenerate-btn")
            expect(b.locator("#gear1-prose")).to_contain_text("更新已就绪")
        finally:
            release.set()
        expect(a.locator("#output-live")).to_have_attribute("aria-busy", "false")
        verify_saved()
        a.click("#submit-btn")
        expect(a.locator("#latency-badge")).to_contain_text("缓存命中")
        expect(a.locator("#gear1-prose")).to_contain_text("更新已就绪")
        assert len(calls) == 2
        a.click("#regenerate-btn")
        expect(a.locator("#output-live")).to_have_attribute("aria-busy", "false")
        verify_saved()
        expect(a.locator("#error-banner")).to_be_visible()
        b.click("#submit-btn")
        expect(b.locator("#latency-badge")).to_contain_text("缓存命中")
        expect(b.locator("#gear1-prose")).to_contain_text("更新已就绪")
        assert len(calls) == 3
    # Model finishes just after the browser cancels. Observe the real socket
    # disconnect, then return the late output from a non-cooperative provider.
    edited, finished, disconnected = Event(), Event(), Event()
    translate = TranslationEngine.translate

    def tracked(engine, *args, **kwargs):
        try:
            return translate(engine, *args, **kwargs)
        finally:
            finished.set()

    def interrupted(*, prompt, on_delta, is_cancelled, **kwargs):
        calls.append(prompt)
        on_delta("尚未完成")
        assert edited.wait(10)
        for _ in range(30):
            on_delta("迟到的片段")
            if is_cancelled():
                disconnected.set()
                break
            disconnected.wait(0.05)
        return "迟到的答案", {}, "fixture"

    with patch.object(TranslationEngine, "translate", tracked), patch.object(
            TranslationEngine, "_run_turn", side_effect=interrupted):
        try:
            a.click("#regenerate-btn")
            expect(a.locator("#gear1-prose")).to_contain_text("尚未完成")
            a.fill("#source-input", "Local unsent edit.")
        finally:
            edited.set()
        assert finished.wait(5) and disconnected.is_set()
        expect(a.locator("#gear1-view")).to_be_hidden()
        expect(a.locator("#source-input")).to_have_value("Local unsent edit.")
        verify_saved()
        assert len(calls) == 4 and all("Local unsent edit." not in prompt for prompt in calls)
    print("Concurrent retranslation, cache hit, empty Markdown and source edit cancellation passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
