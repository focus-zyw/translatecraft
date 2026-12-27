"""Exercise overlapping desktop study requests and the browser Learning Center."""

import argparse
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from playwright.sync_api import Error, expect

from tools.check_web_practice import run
from translatecraft import learning, speech_config, study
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


def check_stale(a, b):
    def material(**payload):
        return b.evaluate("""async data => {
            const r = await fetch("/api/materials", {method:"POST",
              headers:{"Content-Type":"application/json"}, body:JSON.stringify(data)});
            if (!r.ok) throw Error("HTTP " + r.status);
            return r.json();
        }""", {"kind": "sentence", **payload})

    def tasks(mid):
        return [t for t in post(a, "today")["tasks"] if t["id"] == mid]

    def stale_grade(data):
        return a.evaluate("""async body => (await fetch("/api/learning/attempts", {
            method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)
        })).status""", dict(data, outcome="known", lang="en-US"))

    statuses = []
    for i, change in enumerate(("save", "unenroll", "delete"), 1):
        mode = "dictation" if i == 2 else "recall"
        item = material(action="save", base=0, source_text=f"Example {i}.", content="示例")["material"]
        mid = item["id"]
        material(action="enroll", id=mid, base=1, mode=mode)

        key = tasks(mid)[0]["task"]
        data = dict(task=key, mode=mode, attempt_id=str(i+3)*32)
        post(a, "attempts", **data, outcome="started")
        material(action=change, id=mid, base=1, mode=mode, content="新版本")
        statuses.append(stale_grade(data))
        if change == "save":
            assert tasks(mid)[0]["status"] == "due" and tasks(mid)[0]["task"] != key
        else:
            assert not tasks(mid)
    a.reload()
    a.click("#tab-learning")
    expect(a.locator("#learn-stats")).to_contain_text("累计")
    print("Stale grades after revision, unenrollment, deletion:", statuses,
          a.locator("#learn-stats").inner_text())
    assert statuses == [409, 409, 409]
    expect(a.locator("#learn-stats")).to_contain_text("累计 2 项")
    expect(a.locator("#learn-detail")).to_contain_text("复述 1")
    expect(a.locator("#learn-detail")).to_contain_text("听写 0")
    results = []
    for i, mode in enumerate(("recall", "dictation")):
        item = material(action="save", base=0, source_text=f"Return {i}.", content="回来")["material"]
        mid = item["id"]
        enrollment = dict(id=mid, base=1, mode=mode)
        material(action="enroll", **enrollment)
        original = tasks(mid)[0]["task"]
        old = dict(task=original, mode=mode, attempt_id=str(i+7)*32)
        post(a, "attempts", **old, outcome="started")
        material(action="unenroll", task=original, **enrollment)
        material(action="enroll", **enrollment)
        a.reload()
        fresh = tasks(mid)[0]
        status = stale_grade(old)
        results.append((mode, fresh["status"], fresh["task"] != original, status))
        new = dict(task=fresh["task"], mode=mode, attempt_id=str(i+9).zfill(32))
        post(a, "attempts", **new, outcome="started")
        status = a.evaluate("""async body => (await fetch("/api/materials", {
            method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)
        })).status""", dict(action="unenroll", task=original, **enrollment))
        assert status == 409, (mode, status)
        assert tasks(mid)[0]["attempt_id"] == new["attempt_id"]
        assert not post(a, "attempts", **new, outcome="known")["duplicate"]
        assert tasks(mid)[0]["status"] == "done"
        material(action="unenroll", task=fresh["task"], **enrollment)
        assert not tasks(mid)
    print("Re-enrollment (mode, status, changed key, stale grade):", results)
    assert results == [(mode, "due", True, 409) for mode in ("recall", "dictation")]
    a.reload()
    a.click("#tab-learning")
    expect(a.locator("#learn-stats")).to_contain_text("累计 4 项")
    expect(a.locator("#learn-detail")).to_contain_text("复述 2")
    expect(a.locator("#learn-detail")).to_contain_text("听写 1")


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
        # Lose the acknowledgement after commit. The next client must be able to verify it.
        def drop(route):
            assert route.fetch().ok
            route.abort()
        a.route("**/api/learning/attempts", drop, times=1)
        try:
            send(a, old, "known")
        except Error as exc:
            assert "Failed to fetch" in str(exc)
        else:
            raise AssertionError("Expected lost response")
        # Fail after deleting the open marker but before committing the second grade.
        with sqlite3.connect(speech_config.RATE_FILE.with_name("practice.sqlite3")) as db:
            db.execute("""CREATE TRIGGER fail_grade BEFORE INSERT ON study_attempts
                          BEGIN SELECT RAISE(ABORT, 'fixture'); END""")
        try:
            send(b, new, "retry")
        except Error as exc:
            assert "HTTP 503" in str(exc)
        else:
            raise AssertionError("Expected failed write")
        with db:
            db.execute("DROP TRIGGER fail_grade")
        db.close()
        task = post(b, "today")["tasks"][0]
        assert (task["status"], task["attempt_id"]) == ("started", new)
        a.click("#tab-learning")
        expect(a.locator("#learn-detail")).to_contain_text("复述 1")
    b.reload()
    task = post(b, "today")["tasks"][0]
    assert (task["status"], task["attempt_id"]) == ("started", new)
    verified = send(a, old, "known")
    assert verified["duplicate"] and verified["day"] == yesterday.isoformat()
    b.click("#tab-learning")
    expect(b.locator("#learn-detail")).to_contain_text("复述 0")
    send(b, task["attempt_id"], "started")
    result = post(b, "attempts", task=key, mode="recall", attempt_id=new,
                  outcome="retry", day="1999-12-31")
    assert not result["duplicate"] and result["day"] == date.today().isoformat(), result
    assert send(a, new, "retry")["duplicate"]
    assert post(a, "today")["tasks"][0]["status"] == "done"
    a.reload()
    a.click("#tab-learning")
    expect(a.locator("#learn-detail")).to_contain_text("复述 1")
    expect(a.locator("#learn-stats")).to_contain_text("累计 2 项")
    print("Overlapping recall, next-day resume, stale submission and Learning Center totals passed")
    check_stale(a, b)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp, patch.object(TranslationEngine, "_run_turn", side_effect=AssertionError):
        run(Path(tmp), parser.parse_args().chromium, check)
