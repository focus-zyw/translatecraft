"""Exercise production translation HTTP streaming, history and caches with a scripted provider."""

import argparse
import json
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

    # Corrupt only the client-facing transport. No model call or mutation is expected.
    wrong = dict(source_text="Other request", gear=1, direction="en2zh", translation="Wrong answer")
    bodies = [
        json.dumps({"type": "result", "result": wrong}),
        "private-fixture-fragment {",
        json.dumps({"type": "delta", "gear": 1, "text": "partial"}) + "\n",
    ]
    requests = []

    def corrupt(route):
        requests.append(route.request.post_data_json)
        route.fulfill(content_type="application/x-ndjson", body=bodies[len(requests)-1])

    a.fill("#source-input", SOURCE)
    a.route("**/api/translate/stream", corrupt)
    for i in range(len(bodies)):
        a.click("#submit-btn")
        expect(a.locator("#output-live")).to_have_attribute("aria-busy", "false")
        expect(a.locator("#error-banner")).to_be_visible()
        expect(a.locator("#error-banner")).not_to_contain_text("private-fixture")
        expect(a.locator("#copy-primary-btn")).to_be_disabled()
        expect(a.locator("#export-md-btn")).to_be_disabled()
        assert len(requests) == i + 1
    a.unroute("**/api/translate/stream", corrupt)
    with patch.object(TranslationEngine, "_run_turn", side_effect=AssertionError("Expected cache hit")):
        a.click("#submit-btn")
        expect(a.locator("#latency-badge")).to_contain_text("缓存命中")
        expect(a.locator("#gear1-prose")).to_contain_text("更新已就绪")
        verify_saved()
    print("Forced translation, cache, interrupted streams and explicit recovery passed")
    check_refinement(a)
    check_technical(browser.new_page(), origin, store)


def check_technical(page, origin, store):
    page.set_default_timeout(6000)
    page.goto(origin)
    code = r"""~~~yaml
NAMING: retry_policy
path: C:\build\new\test.yaml
timeout: 250 ms
~~~"""
    source = "Keep `request_id` in `/var/tmp/result.json`.\n\n" + code
    translated = "在 `/var/tmp/result.json` 中保留 `request_id`。\n\n"
    expected = translated + code

    def provider(*, prompt, **kwargs):
        assert "request_id" in prompt and "/var/tmp/result.json" in prompt
        assert "<<TC_CODE_BLOCK_0>>" in prompt and "retry_policy" not in prompt
        return translated + "<<TC_CODE_BLOCK_0>>", {}, "fixture"

    with patch.object(TranslationEngine, "_run_turn", side_effect=provider) as turns:
        page.fill("#source-input", source)
        for cached in (False, True):
            page.click("#submit-btn")
            expect(page.locator("#output-live")).to_have_attribute("aria-busy", "false")
            if cached:
                expect(page.locator("#latency-badge")).to_contain_text("缓存命中")
            with page.expect_download() as download:
                page.click("#export-md-btn")
            actual = download.value.path().read_text(encoding="utf-8")
            assert actual == expected, repr(actual)
            assert turns.call_count == 1
        rows = [r for r in store.list_records() if r["source_text"] == source]
        assert rows and all(r["translation"] == expected for r in rows)
    # A failed forced batch must leave the manual result intact.
    def batch():
        return page.evaluate("""async source => {
            const r = await fetch('/api/translate/batch', {method:'POST',
                headers:{'Content-Type':'application/json'},
                body:JSON.stringify({items:[{text:source}], bypass_cache:true})});
            return (await r.text()).trim().split('\\n').map(line => JSON.parse(line));
        }""", source)

    with patch.object(TranslationEngine, "_run_turn", return_value=("代码丢失", {}, "fixture")):
        events = batch()
        assert [event["type"] for event in events] == ["error"], events
        assert "代码块" in events[0]["error"]
    with patch.object(TranslationEngine, "_run_turn", side_effect=AssertionError("Expected manual cache hit")):
        page.click("#submit-btn")
        expect(page.locator("#output-live")).to_have_attribute("aria-busy", "false")
        expect(page.locator("#latency-badge")).to_contain_text("缓存命中")
        with page.expect_download() as download:
            page.click("#export-md-btn")
        assert download.value.path().read_text(encoding="utf-8") == expected
    print("Technical Markdown fence, identifiers, paths, units, history and cached export passed")

    glossary = {"terms": {"Cache": "缓存", "latency": "延迟"}, "do_not_translate": ["Cache"]}
    saved = page.request.post(origin + "/api/glossary", headers={"Origin": origin}, data=glossary)
    assert saved.ok
    source = "Cache latency is 250 ms at 1.5 GiB/s."
    expected = "Cache 延迟为 250 ms，速率为 1.5 GiB/s。"
    with patch.object(TranslationEngine, "_run_turn", return_value=(expected, {}, "fixture")) as turn:
        page.fill("#source-input", source)
        page.click("#submit-btn")
        expect(page.locator("#gear1-prose")).to_contain_text("1.5 GiB/s")
        prompt = turn.call_args.kwargs["prompt"]
        assert source in prompt and "Do not translate: Cache" in prompt
        assert "Cache -> 缓存" not in prompt and "latency -> 延迟" in prompt
        with page.expect_download() as download:
            page.click("#export-md-btn")
        assert download.value.path().read_text(encoding="utf-8") == expected
        assert store.list_records()[0]["translation"] == expected
    print("Protected glossary term and numeric units in prompt, export and history passed")


def check_refinement(page):
    page.evaluate("navigator.clipboard.writeText = async text => { window.copied = text; }")
    second = page.locator('.variant-card[data-index="2"]')
    copy = second.get_by_text("复制此版")
    partial = "[1|First]\n第一稿\n[2|Second]\n未完成"

    def interrupt(route):
        route.fulfill(content_type="application/x-ndjson",
                      body=json.dumps({"type": "delta", "gear": 2, "text": partial}) + "\n")

    url = "**/api/translate/stream"
    page.route(url, interrupt)
    page.click("#gear2-btn")
    expect(page.locator("#error-banner")).to_be_visible()
    expect(second).to_contain_text("未完成")
    expect(copy).to_be_disabled(timeout=1000)
    page.click("#view-raw-btn")
    expect(copy).to_be_disabled()
    page.unroute(url, interrupt)

    complete = "[1|First]\n第一稿\n[2|Second]\n第二稿\n[3|Third]\n第三稿"
    with patch.object(TranslationEngine, "_run_turn", return_value=(complete, {}, "fixture")):
        page.click("#submit-btn")
        expect(second).to_contain_text("第二稿")
        copy.click()
        assert page.evaluate("window.copied") == "第二稿"
        page.click("#copy-primary-btn")
        assert page.evaluate("window.copied") == "第一稿"
        with page.expect_download() as download:
            page.click("#export-md-btn")
        assert download.value.path().read_text(encoding="utf-8") == "第一稿"

    # A failed replacement must preserve the previous complete alternatives.
    page.route(url, interrupt)
    page.click("#regenerate-btn")
    expect(page.locator("#error-banner")).to_be_visible()
    expect(second).to_contain_text("第二稿", timeout=1000)
    copy.click()
    assert page.evaluate("window.copied") == "第二稿"
    page.unroute(url, interrupt)

    for edit in (False, True):
        release, finished = Event(), Event()

        def delayed(*, on_delta, **kwargs):
            try:
                on_delta(partial)
                assert release.wait(10)
                return complete, {}, "fixture"
            finally:
                finished.set()

        with patch.object(TranslationEngine, "_run_turn", side_effect=delayed):
            try:
                page.click("#regenerate-btn")
                expect(second).to_contain_text("未完成")
                if edit:
                    page.fill("#source-input", "Independent draft.")
                else:
                    page.click("#cancel-btn")
                expect(page.locator("#output-live")).to_have_attribute("aria-busy", "false")
            finally:
                release.set()
            assert finished.wait(5)
            if edit:
                expect(page.locator("#source-input")).to_have_value("Independent draft.")
                expect(second).to_be_hidden()
                expect(page.locator("#export-md-btn")).to_be_disabled()
            else:
                expect(second).to_contain_text("第二稿")
                expect(page.locator("#export-md-btn")).to_be_enabled()
    print("Refinement copy, primary export, interrupted replacement and source edit passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp, patch.object(
        TranslationEngine, "_run_turn", side_effect=AssertionError("Unexpected provider request")
    ):
        run(Path(tmp), parser.parse_args().chromium, check)
