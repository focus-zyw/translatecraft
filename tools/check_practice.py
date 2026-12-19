"""Run real Chromium + Windows speech with simulated Azure outages and temporary favorites."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from unittest.mock import patch

from translatecraft import speech, speech_config
from translatecraft.cache import TranslationResult
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.web_server import WorkbenchServer


def check(page, origin, calls):
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("dialog", lambda dialog: dialog.accept())
    page.set_default_timeout(20000)
    page.add_init_script("""window.plays = [];
      window.Audio = class extends Audio {
        constructor(...args) {
          super(...args);
          this.addEventListener('playing', () => plays.push(
            document.querySelector('#speak-target.is-playing') ? 'target' : 'source'));
        }
      }""")
    page.goto(origin)
    page.select_option("#speech-speed", "1.5")
    page.click("#tab-history")
    page.click("#review-start")
    page.click("#practice summary")
    assert page.input_value("#practice-order") == "source"
    assert page.locator("#practice-order").is_disabled()
    page.select_option("#practice-gap", "0")
    page.click("#practice-start")
    page.wait_for_function("plays.length === 2 && document.querySelector('#speech-stop').disabled")
    assert page.evaluate("plays") == ["source", "source"]
    assert page.locator("#speak-target").is_disabled()
    assert len(calls) == 1
    page.click("#review-action")
    assert page.input_value("#practice-order") == "both"
    page.select_option("#practice-order", "reverse")
    page.click("#practice-start")
    page.wait_for_function("plays.length === 6 && document.querySelector('#speech-stop').disabled")
    assert page.evaluate("plays.slice(2)") == ["target", "source"] * 2
    assert len(calls) == 2, calls
    print("Two bilingual rounds, two local syntheses, masked answers OK", flush=True)
    page.set_viewport_size({"width": 375, "height": 740})
    assert page.locator("#review").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    page.select_option("#practice-gap", "2")
    page.click("#practice-start")
    page.wait_for_selector("#practice-skip")
    page.click("#speech-pause")
    page.wait_for_timeout(2300)
    assert page.evaluate("plays.length") == 7
    page.click("#speech-pause")
    page.click("#practice-skip")
    page.wait_for_function("plays.length === 8")
    page.wait_for_selector("#practice-skip")
    page.click("#review-close")
    page.wait_for_timeout(2300)
    assert page.evaluate("plays.length") == 8
    print("Mobile layout, gap pause/resume, skip and close OK", flush=True)
    page.set_viewport_size({"width": 1280, "height": 800})
    page.fill("#source-input", "The network is slow.")
    page.select_option("#speech-provider", "azure")
    page.click("#speak-source")
    page.wait_for_selector("#speech-offline")
    page.wait_for_function("plays.length === 9")
    assert page.input_value("#speech-provider") == "local"
    page.wait_for_timeout(2500)
    assert page.evaluate("plays.length") == 9
    assert calls[-2:] == ["azure", "local"], calls
    page.fill("#source-input", "Choose local playback.")
    page.select_option("#speech-provider", "azure")
    page.click("#speak-source")
    page.click("#speech-offline")
    page.wait_for_function("plays.length === 10")
    assert calls[-2:] == ["azure", "local"], calls
    page.fill("#source-input", "Now stop playback.")
    page.select_option("#speech-provider", "azure")
    page.click("#speak-source")
    page.wait_for_selector("#speech-offline")
    page.click("#speech-stop")
    page.wait_for_timeout(6500)
    assert page.evaluate("plays.length") == 10
    assert calls[-1] == "azure"
    assert not errors, errors
    print("Slow Azure fallback, late response suppression and stop OK")


def run(root, executable):
    from playwright.sync_api import sync_playwright

    cfg = AppConfig(config_path=root/"config.json", glossary_path=root/"terms.json", db_path=root/"data.db")
    engine = TranslationEngine(cfg)
    server = WorkbenchServer(cfg, engine, port=0, icon_path=root/"test.ico")
    calls = []

    def simulate(text, lang, provider, **kwargs):
        calls.append(provider)
        if provider == "azure":
            sleep(8)
            return "audio/mpeg", b"late response"
        return speech.synthesize(text, lang, provider, **kwargs)

    try:
        sample = TranslationResult("Open the book.", "en2zh", 1, "demo", "打开书。", "打开书。")
        engine.store.set_starred(engine.store.record(sample), True)
        with (patch.object(speech_config, "RATE_FILE", root/"rate"),
              patch("translatecraft.web_server.azure_available", return_value=True),
              patch("translatecraft.web_server.warm_azure"),
              patch("translatecraft.web_server.synthesize", side_effect=simulate),
              sync_playwright() as pw):
            browser = pw.chromium.launch(executable_path=executable, headless=False,
                                         ignore_default_args=["--mute-audio"])
            check(browser.new_page(), server.start(), calls)
            browser.close()
    finally:
        server.stop()
        engine.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        run(Path(tmp), args.chromium)
