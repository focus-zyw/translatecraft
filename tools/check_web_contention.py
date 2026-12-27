"""Offline HTTP contention check. Timings are observations, not CI speed thresholds."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from unittest.mock import patch

from playwright.sync_api import expect

from tools.check_web_practice import run
from translatecraft.codex_worker import CodexWorker, WorkerStreamError, check_cancelled
from translatecraft.engine import TranslationEngine


def wait_until(predicate):
    end = monotonic() + 6
    while not predicate():
        assert monotonic() < end, "Timed out waiting for worker state"
        sleep(.005)


def check(browser, origin, store):
    calls = []
    gates = {name: Event() for name in ("Alpha", "Beta", "Hold", "Silent")}
    engines = []

    def turn(prompt, on_delta, is_cancelled):
        name = next(n for n in (*gates, "Spare", "Cancelled", "Dropped", "Manual", "Later", "Recover")
                    if f"Fixture {n}." in prompt)
        calls.append(name)
        if name == "Recover" and calls.count(name) == 1:
            raise WorkerStreamError("fixture disconnected")
        if name in gates:
            deadline = monotonic() + 12
            while not gates[name].wait(.01):
                check_cancelled(is_cancelled)
                assert monotonic() < deadline
        sleep(.04)
        if on_delta:
            on_delta("响应 " + name)
        return "响应 " + name, {}

    def factory(engine, gear, slot=0):
        engines.append(engine)
        worker = CodexWorker("unused", "fixture", "low", gear, store.db_path.parent)
        worker.warmed = True
        worker.warmup = lambda _: None
        worker.is_alive = lambda: not worker.closed
        worker._run_turn = turn
        return worker

    page = browser.new_page()
    page.set_default_timeout(6000)

    def batch(name):
        page.evaluate("""name => {
            window[name] = fetch('/api/translate/batch', {method:'POST',
              headers:{'Content-Type':'application/json'},
              body:JSON.stringify({items:[{text:'Fixture '+name+'.'}]})}).then(r=>r.text());
        }""", name)

    def submit(name):
        page.fill("#source-input", f"Fixture {name}.")
        page.evaluate("""name => {
            const out = document.querySelector('#gear1-prose');
            document.querySelector('#submit-btn').addEventListener('click', () => {
                const start = performance.now();
                window.firstDelta = null;
                const observer = new MutationObserver(() => {
                    if (out.textContent.includes('响应 ' + name)) {
                        window.firstDelta = performance.now() - start;
                        observer.disconnect();
                    }
                });
                observer.observe(out, {childList:true, subtree:true, characterData:true});
            }, {once:true});
        }""", name)
        page.click("#submit-btn")

    def finish(name):
        expect(page.locator("#gear1-prose")).to_contain_text("响应 " + name)
        expect(page.locator("#output-live")).to_have_attribute("aria-busy", "false")
        print(name, "click to first rendered text (ms)", round(page.evaluate("firstDelta")))

    with patch.object(TranslationEngine, "_create_worker", factory):
        try:
            page.goto(origin)
            batch("Alpha")
            wait_until(lambda: "Alpha" in calls)
            engine = engines[0]
            submit("Spare")
            finish("Spare")
            batch("Beta")
            wait_until(lambda: "Beta" in calls)
            submit("Cancelled")
            wait_until(lambda: len(engine._pool_queue) == 1)
            page.click("#cancel-btn")
            start = monotonic()
            wait_until(lambda: not engine._pool_queue)
            print("Queued cancellation observed (ms)", round((monotonic()-start)*1000))
            submit("Dropped")
            wait_until(lambda: len(engine._pool_queue) == 1)
            page.click("#cancel-btn")
            # Release a worker even if the server has not noticed the abort.
            sleep(.2)
            gates["Alpha"].set()
            wait_until(lambda: not engine._pool_queue)
            wait_until(lambda: len(engine._busy_slots) == 1)
            assert "Dropped" not in calls, calls
            batch("Hold")
            wait_until(lambda: "Hold" in calls)
            submit("Manual")
            wait_until(lambda: len(engine._pool_queue) == 1)
            batch("Later")
            wait_until(lambda: len(engine._pool_queue) == 2)
            sleep(.15)
            gates["Hold"].set()
            finish("Manual")
            wait_until(lambda: "Later" in calls)
            gates["Beta"].set()
            for name in ("Alpha", "Beta", "Hold", "Later"):
                assert "响应 " + name in page.evaluate("name => window[name]", name)
            assert calls == ["Alpha", "Spare", "Beta", "Hold", "Manual", "Later"], calls
            submit("Silent")
            wait_until(lambda: "Silent" in calls)
            page.click("#cancel-btn")
            start = monotonic()
            wait_until(lambda: not engine._busy_slots)
            print("Silent cancellation observed (ms)", round((monotonic()-start)*1000))
            submit("Recover")
            finish("Recover")
            assert calls[-3:] == ["Silent", "Recover", "Recover"]
            assert not engine._busy_slots and not engine._pool_queue and not engine._pending
            assert {row["source_text"] for row in store.list_records()} == {
                "Fixture Spare.", "Fixture Manual.", "Fixture Recover."}
        finally:
            for gate in gates.values():
                gate.set()
            page.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
