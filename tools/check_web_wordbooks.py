"""Check vocabulary navigation and shared mastery in two isolated browser contexts."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect

from tools.check_web_practice import run


def check(browser, origin, store):
    def open_books(page):
        page.goto(origin)
        page.click("#tab-history")
        page.click("#material-open")
        page.click("#material-books")
        expect(page.locator("#books-next")).to_be_enabled()

    def mark(page, word):
        page.fill("#books-query", word)
        row = page.locator("#books-list article").filter(has=page.get_by_text(word, exact=True))
        row.get_by_role("button", name="标为掌握").click()
        return row.get_by_role("button", name="✓ 已掌握")

    a, b = browser.new_page(), browser.new_page()
    for page in (a, b):
        open_books(page)
    a.select_option("#books-order", "az")
    expect(a.locator("#books-list strong").first).to_have_text("abandon")
    with a.expect_response(lambda r: r.url.endswith("/api/materials") and
                           r.request.post_data_json.get("query") == "de") as response:
        a.evaluate("""() => {
            const input = document.querySelector('#books-query');
            for (const query of ['d', 'de']) {
                input.value = query;
                input.dispatchEvent(new Event('input', {bubbles:true}));
            }
            document.querySelector('#books-next').click();
        }""")
    data = response.value.json()
    assert data["pages"] > 1 and data["page"] == 1, (data["page"], data["pages"])
    words = a.locator("#books-list strong")
    expect(words).to_have_text([item["word"] for item in data["items"]])
    a.click("#books-next")
    expect(a.locator("#books-number")).to_have_value("2")
    assert not set(words.all_text_contents()).intersection(item["word"] for item in data["items"])
    # Both clients have the same initial mastery snapshot.
    b.fill("#books-query", "focus")
    expect(b.locator("#books-list strong").first).to_have_text("focus")
    pending = []

    def hold_grade(route):
        if route.request.post_data_json["action"] == "mastery":
            pending.append(route)
        else:
            route.continue_()

    a.route("**/api/materials", hold_grade)
    with a.expect_request(lambda r: r.url.endswith("/api/materials") and
                          r.post_data_json["action"] == "mastery"):
        significant = mark(a, "significant")
    expect(mark(b, "focus")).to_be_visible()
    assert len(pending) == 1
    pending.pop().continue_()
    expect(significant).to_be_visible()
    a.unroute("**/api/materials", hold_grade)
    a.reload()
    open_books(a)
    a.select_option("#books-state", "known")
    expect(words).to_have_count(2)
    assert sorted(words.all_text_contents()) == ["focus", "significant"]
    a.click('#books-stats [data-exam="cet4"]')
    expect(a.locator('#books-stats [data-exam="cet4"]')).to_have_attribute("aria-pressed", "true")
    expect(words).to_contain_text(["significant"])
    assert store.material_request(dict(action="wordbooks"))["stats"]["all"]["known"] == 2
    print("Rapid search, distinct pages and shared mastery after reload passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
