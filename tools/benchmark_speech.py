"""Opt-in Azure browser benchmark with fixed samples and isolated settings."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from translatecraft import speech, speech_config
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.web_server import WorkbenchServer


SHORT = "The editor saves your work."
LONG = (
    "The editor saves your work automatically. Changes are available when you return. "
    "A reading session can start with a simple sentence and continue into a longer passage. "
    "Listen to the rhythm of the words and notice where the speaker pauses. "
    "When you reach the end of a paragraph, try to summarize it in your own words. "
    "If a phrase is unfamiliar, slow down and listen to that part again. "
    "You can keep a list of useful expressions for your next review. "
    "Small daily habits make it easier to remember new material over time. "
    "At the end of the session, close the book and recall the main idea. "
    "The final sentence marks the end of this listening exercise."
)

PROBE = """
window.events = [];
document.addEventListener('click', e => {
  if (e.target.closest('#speak-source')) {
    window.events = [];
    window.started = performance.now();
  }
}, true);
window.Audio = class extends Audio {
  constructor(...args) {
    super(...args);
    for (const name of ['playing', 'ended'])
      this.addEventListener(name, () => events.push([name, Math.round(performance.now()-started)]));
  }
};
"""


def measure(page, text, complete=False):
    page.fill("#source-input", text)
    page.click("#speak-source")
    page.wait_for_function("""() => window.events.length || document.querySelector('#speech-info.is-error')""",
                           timeout=45000)
    if complete:
        page.wait_for_function("document.querySelector('#speech-stop').disabled", timeout=120000)
    events = page.evaluate("window.events")
    if page.input_value("#speech-provider") != "azure":
        raise RuntimeError("Local fallback was used. Not an Azure timing.")
    if not events or page.locator("#speech-info.is-error").count():
        raise RuntimeError(page.locator("#speech-info").inner_text())
    if not complete:
        page.click("#speech-stop")
    else:
        count = page.evaluate("text => speechChunks(text).length", text)
        assert [name for name, _ in events] == ["playing", "ended"] * count, events
    return events


def run(root, executable, short_only):
    from playwright.sync_api import sync_playwright

    cfg = AppConfig(config_path=root/"config.json", glossary_path=root/"terms.json", db_path=root/"data.db")
    engine = TranslationEngine(cfg)
    server = WorkbenchServer(cfg, engine, port=0, icon_path=root/"test.ico")
    timings = []
    original = speech.HTTPSConnection.connect

    def timed_connect(conn):
        start = perf_counter()
        original(conn)
        timings.append(round(1000 * (perf_counter() - start)))

    try:
        origin = server.start()
        with sync_playwright() as pw, patch.object(speech.HTTPSConnection, "connect", timed_connect):
            browser = pw.chromium.launch(executable_path=executable)
            page = browser.new_page()
            page.add_init_script(PROBE)
            page.on("dialog", lambda dialog: dialog.accept())
            page.goto(origin)
            print("mp3 streaming:", page.evaluate("MediaSource.isTypeSupported('audio/mpeg')"), flush=True)
            page.wait_for_function("!document.querySelector('#speech-provider').options[1].disabled")
            page.select_option("#speech-provider", "azure")
            # Let streaming finish. Stopping on the first frame aborts the
            # download and intentionally prevents reuse of partial audio.
            cold = measure(page, SHORT, complete=True)
            if short_only:
                print(json.dumps(dict(cold_ms=cold[0][1], tls_ms=timings)), flush=True)
                browser.close()
                return
            warm = measure(page, "编辑器会自动保存你的工作。", complete=True)
            requests = []
            page.on("request", lambda r: requests.append(r.url) if r.url.endswith("/api/speech") else None)
            replay = measure(page, SHORT)
            assert not requests, "replay missed audio cache"
            print(json.dumps(dict(cold_ms=cold[0][1], warm_zh_ms=warm[0][1],
                                  replay_ms=replay[0][1], tls_ms=timings)), flush=True)
            page.select_option("#speech-speed", "1.5")
            events = measure(page, LONG, complete=True)
            assert len(events) >= 6
            gaps = [events[i][1] - events[i-1][1] for i in range(2, len(events), 2)]
            print(json.dumps(dict(long_events_ms=events, gaps_ms=gaps, tls_ms=timings)))
            browser.close()
    finally:
        server.stop()
        engine.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--azure", action="store_true", required=True, help="Use Azure quota for fixed samples")
    parser.add_argument("--chromium", help="Optional Chromium executable")
    parser.add_argument("--short-only", action="store_true", help="Measure only a single cold English sentence")
    args = parser.parse_args()
    if not speech.azure_available():
        parser.error("Configure Azure Speech first")
    with TemporaryDirectory() as directory:
        root = Path(directory)
        with patch.object(speech_config, "RATE_FILE", root / "rate"):
            run(root, args.chromium, args.short_only)
