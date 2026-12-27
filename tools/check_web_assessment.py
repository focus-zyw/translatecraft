"""Synthetic HTTP client for the desktop lab endpoint. No native UI or microphone."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from translatecraft import assessment
from tools.check_web_practice import run


def check(browser, origin, store):
    page = browser.new_page(service_workers="block")
    blocked = []

    def intercept(route):
        if route.request.url.startswith(origin + "/"):
            route.continue_()
        else:
            blocked.append(route.request.method)
            route.abort()

    page.route("**/*", intercept)
    with (patch.object(assessment, "credentials", return_value=("test", "fixture")) as auth,
          patch("translatecraft.assessment.http.client.HTTPSConnection") as connect):
        page.goto(origin)
        page.evaluate("""() => {
            window.clip = btoa(String.fromCharCode(255, 1).repeat(3200));
            window.submitClip = async consent => {
                const response = await fetch('/api/speech/assess', {method:'POST',
                    headers:{'Content-Type':'application/json'},
                    body:JSON.stringify({text:'Ship', lang:'en-US', pcm:clip, consent})});
                return [response.status, await response.json()];
            };
        }""")
        original = page.evaluate("clip")
        assert page.evaluate("submitClip(false)")[0] == 400
        auth.assert_not_called()
        connect.assert_not_called()
        conn = connect.return_value
        response = conn.getresponse.return_value
        response.status = 200
        best = dict(AccuracyScore=None, Words=[dict(Word="ship")])

        def submit():
            response.read.return_value = json.dumps(dict(RecognitionStatus="Success", NBest=[best])).encode()
            return page.evaluate("submitClip(true)")

        status, body = submit()
        assert status == 400 and "error" in body, (status, body)
        assert page.evaluate("clip") == original
        conn.request.assert_called_once()
        best["AccuracyScore"] = 85
        assert submit() == [200, best]
        assert conn.request.call_count == 2
        assert conn.request.call_args_list[0].kwargs["body"] == conn.request.call_args.kwargs["body"]
        page.evaluate("window.clip = btoa(String.fromCharCode(254, 2).repeat(3200))")
        best["AccuracyScore"] = 72
        assert submit() == [200, best]
        assert conn.request.call_count == 3
        assert conn.request.call_args_list[0].kwargs["body"] != conn.request.call_args.kwargs["body"]
        assert not blocked and not store.list_records()
        page.close()
    print("No submission without consent. Invalid score rejected, explicit retry and new clip isolated.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
