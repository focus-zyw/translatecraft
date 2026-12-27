"""Exercise overlapping desktop study requests and the browser Learning Center."""

import argparse
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import expect

from tools.check_web_practice import run
from translatecraft import learning, study
from translatecraft.engine import TranslationEngine


def post(page, action, **fields):
    return page.evaluate("""async ([action, fields]) => {
        const r = await fetch("/api/learning/" + action, {
          method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({lang: "en-US", ...fields})
        });
        if (!r.ok) throw Error("HTTP " + r.status);
        return r.json();
    }""", [action, fields])


def check(browser, origin, store):
    item = store.material_request(dict(action="save", kind="sentence", source_text="A new day.",
                                       direction="en2zh", content="新的一天。", base=0))["material"]
    store.material_request(dict(action="enroll", id=item["id"], base=1, mode="recall"))
    a, b = browser.new_page(), browser.new_page()
    for page in (a, b):
        page.goto(origin)
    key = post(a, "today")["tasks"][0]["task"]

    def send(page, uid, outcome):
        return post(page, "attempts", task=key, mode="recall", attempt_id=uid, outcome=outcome)

    old, new = "1" * 32, "2" * 32
    yesterday = date.today() - timedelta(days=1)
    with patch.object(study, "date", wraps=date) as clock, patch.object(learning, "date", clock):
        clock.today.return_value = yesterday
        send(a, old, "started")
        send(b, new, "started")
        assert not send(a, old, "known")["duplicate"]
        task = post(b, "today")["tasks"][0]
        assert (task["status"], task["attempt_id"]) == ("started", new)
        a.click("#tab-learning")
        expect(a.locator("#learn-detail")).to_contain_text("复述 1")
    b.reload()
    task = post(b, "today")["tasks"][0]
    assert (task["status"], task["attempt_id"]) == ("started", new)
    assert send(a, old, "known")["day"] == yesterday.isoformat()
    b.click("#tab-learning")
    expect(b.locator("#learn-detail")).to_contain_text("复述 0")
    send(b, task["attempt_id"], "started")
    assert not send(b, new, "retry")["duplicate"]
    assert send(a, new, "retry")["duplicate"]
    assert post(a, "today")["tasks"][0]["status"] == "done"
    a.reload()
    a.click("#tab-learning")
    expect(a.locator("#learn-detail")).to_contain_text("复述 1")
    expect(a.locator("#learn-stats")).to_contain_text("累计 2 项")
    print("Overlapping recall, next-day resume, stale submission and Learning Center totals passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp, patch.object(TranslationEngine, "_run_turn", side_effect=AssertionError):
        run(Path(tmp), parser.parse_args().chromium, check)
