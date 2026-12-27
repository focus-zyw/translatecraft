"""Verify segment identity using synthetic Chromium paragraphs and the local batch API."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools.check_web_practice import run
from translatecraft.engine import TranslationEngine


def check(browser, origin, store):
    page = browser.new_page()
    page.goto(origin)

    def batch(first="First paragraph.", force=True):
        return page.evaluate("""async ([first, force]) => {
            const root = document.createElement('section');
            for (const text of [first, 'Second paragraph.']) {
                const p = document.createElement('p');
                p.textContent = text;
                root.append(p);
            }
            document.body.append(root);
            const items = Array.from(root.children, (p,i) => ({id: 'p'+i, text:p.textContent}));
            const response = await fetch('/api/translate/batch', {method:'POST',
                headers:{'Content-Type':'application/json'},
                body:JSON.stringify({items, direction:'en2zh', bypass_cache:force})});
            root.remove();
            return (await response.text()).trim().split('\\n').map(line => JSON.parse(line));
        }""", [first, force])

    def items(events):
        rows = [e["item"] for e in events if e["type"] == "item"]
        assert len({r["id"] for r in rows}) == len(rows)
        return {r["id"]: r["translation"] for r in rows}

    with patch.object(TranslationEngine, "_run_turn") as turn:
        turn.return_value = ("@@1@@ 第二段\n@@0@@ 第一段", {}, "fixture")
        assert items(batch()) == {"p0": "第一段", "p1": "第二段"}
        turn.return_value = ("@@0@@ 第一段\n@@0@@ 错位\n@@1@@ 第二段", {}, "fixture")
        events = batch()
        assert items(events) == {"p1": "第二段"} and events[-1]["type"] == "error", events
        assert items(batch(force=False)) == {"p0": "第一段", "p1": "第二段"}
        assert turn.call_count == 2

    literal = "Example:\n@@1@@ literal"

    def translate(*, prompt, **kwargs):
        assert not ("Example:" in prompt and "Second paragraph." in prompt)
        return ("示例：\n@@1@@ literal" if "Example:" in prompt else "第二段"), {}, "fixture"

    with patch.object(TranslationEngine, "_run_turn", side_effect=translate) as turn:
        assert items(batch(literal)) == {"p0": "示例：\n@@1@@ literal", "p1": "第二段"}
        assert turn.call_count == 2
    assert not store.list_records()
    print("Reordered, duplicate, cached and literal paragraph identities passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium")
    with TemporaryDirectory() as tmp:
        run(Path(tmp), parser.parse_args().chromium, check)
