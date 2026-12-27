"""Exercise offline component failures and explicit AI selection without external services."""

import argparse
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from playwright.sync_api import expect

from tools.check_web_practice import run, web_server
from translatecraft import grammar, speech
from translatecraft.engine import TranslationEngine


def check(browser, origin, store):
    blocked = []
    connect = socket.socket.connect

    def local_only(sock, address):
        if address[0] not in ("127.0.0.1", "::1"):
            blocked.append("server")
            raise OSError("external connection blocked")
        return connect(sock, address)

    def intercept(route):
        if route.request.url.startswith(origin + "/"):
            route.continue_()
        else:
            blocked.append("browser")
            route.abort()

    source = "The sample runs locally."
    result = SimpleNamespace(source_text=source, translation="Fixture explanation",
                             model="fixture", duration_ms=1, cached=False)
    spacy = Mock()
    page = browser.new_page(service_workers="block")
    page.route("**/*", intercept)
    page.set_default_timeout(5000)
    with (patch.object(socket.socket, "connect", local_only),
          patch.object(TranslationEngine, "analyze", return_value=result) as ai,
          patch.dict(sys.modules, {"spacy": spacy}),
          patch.object(grammar, "_pipeline", None)):
        page.goto(origin)
        page.fill("#source-input", source)
        for failure in (OSError("missing"), RuntimeError("private loader detail"),
                        Mock(side_effect=ValueError("private pipeline detail"))):
            spacy.load.side_effect = [failure]
            with page.expect_response(origin + "/api/grammar") as response:
                page.click("#grammar-btn")
            assert response.value.status == 503
            expect(page.locator("#grammar-status")).to_contain_text("en_core_web_sm")
            expect(page.locator("#grammar-status")).not_to_contain_text("private")
            expect(page.locator("#source-input")).to_have_value(source)
            ai.assert_not_called()
            assert not blocked
        # Exercise the real provider dispatcher while keeping both voices synthetic.
        misaki = Mock()
        spacy.util.is_package.return_value = False
        with (patch.dict(sys.modules, {"misaki": misaki}),
              patch.object(web_server, "synthesize", speech.synthesize),
              patch.object(speech, "_windows", side_effect=speech.SpeechError("Missing voice")) as local,
              patch.object(speech, "_azure") as cloud):
            for path, diagnostic in (("phonetics", "Misaki"), ("speech", "Missing voice")):
                status, message = page.evaluate("""async ([path, text]) => {
                    const r = await fetch('/api/' + path, {method:'POST',
                        headers:{'Content-Type':'application/json'},
                        body:JSON.stringify({text, lang:'en-US', provider:'local'})});
                    return [r.status, (await r.json()).error];
                }""", [path, source])
                assert status == 503 and diagnostic in message
            misaki.en.G2P.assert_not_called()
            local.assert_called_once()
            cloud.assert_not_called()
            ai.assert_not_called()
            assert not blocked
        page.click("#tutor-analyze-btn")
        expect(page.locator("#tutor-analysis")).to_contain_text(result.translation)
        ai.assert_called_once()
        assert not blocked
        page.close()
    print("Grammar, phonetics and voice failures stayed local. Manual AI ran once.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
