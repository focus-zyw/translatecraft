"""WCAG 2.2 AA contrast, semantic DOM a11y, Web Workbench API, and upgraded HUD tests."""

from __future__ import annotations

from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
import urllib.error
import urllib.request

from translatecraft.__main__ import _translate_via_daemon
from translatecraft.engine import TranslationEngine
from translatecraft.cache import TranslationResult
from translatecraft.config import AppConfig
from translatecraft.hud_ui import GhostHudApp
from translatecraft.ui_kit import (
    BG_CODE,
    BG_ELEVATED,
    BG_HOUSING,
    BG_HOVER,
    BG_SHEET,
    BORDER_CONTROL,
    CODE_INK,
    FOCUS_RING,
    INK_PRIMARY,
    INK_SECONDARY,
    INK_SUBTLE,
    SIGNAL_EN2ZH,
    SIGNAL_G1,
    SIGNAL_G1_INK,
    SIGNAL_G2,
    SIGNAL_G2_INK,
    STATUS_ERR,
    STATUS_OK,
    STATUS_WARN,
    contrast_ratio,
    render_icon,
)
from translatecraft.web_server import STATIC_DIR, WorkbenchServer


class _A11yHtmlInspector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.html_lang: str | None = None
        self.title_text = ""
        self._in_title = False
        self.viewport = ""
        self.headings: list[int] = []
        self.label_fors: set[str] = set()
        self.inputs: list[dict[str, str]] = []
        self.buttons: list[dict[str, str]] = []
        self._btn_stack: list[dict[str, str]] = []
        self.aria_live_values: list[str] = []
        self.roles: list[str] = []
        self.tab_controls: list[str] = []
        self.panel_ids: set[str] = set()
        self.bad_div_clicks = 0
        self.has_skip_link = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        amap = {k: (v or "") for k, v in attrs}
        if tag == "html":
            self.html_lang = amap.get("lang")
        elif tag == "title":
            self._in_title = True
        elif tag == "meta" and amap.get("name") == "viewport":
            self.viewport = amap.get("content", "")
        elif tag == "a" and "skip-link" in amap.get("class", ""):
            self.has_skip_link = True
        elif re.fullmatch(r"h[1-6]", tag):
            self.headings.append(int(tag[1]))
        elif tag == "label" and amap.get("for"):
            self.label_fors.add(amap["for"])
        elif tag in ("input", "textarea"):
            self.inputs.append(amap)
        elif tag == "button":
            rec = {"aria_label": amap.get("aria-label", ""), "text": "", "role": amap.get("role", "")}
            self.buttons.append(rec)
            self._btn_stack.append(rec)
            if amap.get("role") == "tab" and amap.get("aria-controls"):
                self.tab_controls.append(amap["aria-controls"])
        elif tag in ("div", "span") and "onclick" in amap:
            self.bad_div_clicks += 1

        if amap.get("aria-live"):
            self.aria_live_values.append(amap["aria-live"])
        if amap.get("role"):
            self.roles.append(amap["role"])
            if amap["role"] == "tabpanel" and amap.get("id"):
                self.panel_ids.add(amap["id"])

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag == "button" and self._btn_stack:
            self._btn_stack.pop()

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_text += data
        if self._btn_stack:
            self._btn_stack[-1]["text"] += data


class _FakeWorker:
    def __init__(self, gear: int, model: str, effort: str) -> None:
        self.gear = gear
        self.model = model
        self.effort = effort
        self.user_turns = 0
        self.warmed = True
        self.closed = False
        import threading

        self.lock = threading.Lock()

    def is_alive(self) -> bool:
        return not self.closed

    def warmup(self, glossary_summary: str) -> None:
        self.warmed = True

    def send_turn(self, prompt: str, on_delta=None, is_cancelled=None) -> tuple[str, dict]:
        self.user_turns += 1
        if "<<TC_CODE_BLOCK_0>>" in prompt:
            reply = "## Concurrency Guide\n\nUse `sessionToken`.\n\n<<TC_CODE_BLOCK_0>>"
        elif self.gear == 1:
            reply = "Concurrent idempotent lock\nNAMING: idempotentLock | idempotent_lock | IdempotentLock"
        else:
            reply = (
                "[1|Tech / PR 技术精炼]\nStabilize the platform foundation first.\n\n"
                "[2|Polite 礼貌协作]\nLet's solidify the foundation before expanding.\n\n"
                "[3|Native 地道口语]\nLet's nail the core foundation first.\n\n"
                "[Note|措辞点拨]\n底座译为 platform foundation 更贴合技术语境。"
            )
        if on_delta is not None:
            on_delta(reply[:18])
            on_delta(reply)
        return reply, {"total_tokens": 42}

    def close(self) -> None:
        self.closed = True


class UiAndAccessibilityTests(unittest.TestCase):
    def test_review_persists_restart_and_tracks_favorites(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = AppConfig(config_path=root / "config.json", glossary_path=root / "glossary.json",
                            db_path=root / "review.db", web_port=0)
            engine = TranslationEngine(cfg, worker_factory=_FakeWorker)
            server = WorkbenchServer(cfg, engine, port=0, icon_path=root / "tc.ico")
            url = server.start() + "/api/review"

            def save(cards):
                req = urllib.request.Request(url, data=json.dumps({"cards": cards}).encode(),
                                             headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=3) as response:
                    self.assertTrue(json.load(response)["ok"])

            try:
                store = engine.store
                assert store is not None
                ids = [store.record(TranslationResult(word, "en2zh", 1, "m", "", word))
                       for word in ("first", "second", "third")]
                for key in ids:
                    store.set_starred(key, True)
                cards = [{"id": key, "grade": grade}
                         for key, grade in zip(reversed(ids), ("retry", "known", "pending"))]
                save(cards)
                for bad in (None, cards * 2, cards[::-1], [{"id": True, "grade": "retry"}],
                            [{"id": ids[0], "grade": "bad"}], cards * 17):
                    with self.assertRaises(urllib.error.HTTPError) as exc:
                        save(bad)
                    self.assertEqual(exc.exception.code, 400)
                with urllib.request.urlopen(url, timeout=3) as response:
                    data = json.load(response)
                self.assertTrue(data["persistent"])
                self.assertEqual([c["grade"] for c in data["cards"]], ["retry", "known", "pending"])
                before = store.review_state()
                headers = {"Content-Type": "application/json",
                           "X-TranslateCraft-History-Generation": data["generation"]}
                for request_headers, payload, status in [
                    ({"Content-Type": "application/json"}, {}, 409),
                    (headers, {"cards": cards, "request_id": "a"*32}, 400),
                    (headers, {"cards": cards, "base": data["revision"]}, 400),
                ]:
                    request = urllib.request.Request(url + "/commit", data=json.dumps(payload).encode(),
                                                     headers=request_headers)
                    with self.assertRaises(urllib.error.HTTPError) as error:
                        urllib.request.urlopen(request, timeout=3)
                    self.assertEqual(error.exception.code, status)
                    self.assertEqual(store.review_state(), before)
            finally:
                server.stop()
                engine.close()

            engine = TranslationEngine(cfg, worker_factory=_FakeWorker)
            try:
                store = engine.store
                assert store is not None
                self.assertEqual([c["id"] for c in store.load_review()], ids[::-1])
                store.set_starred(ids[2], False)
                store.set_starred(ids[2], True)
                store.delete_record(ids[1])
                self.assertEqual([c["id"] for c in store.load_review()], [ids[0]])
                store.save_review([])
                self.assertEqual(store.load_review(), [])
                self.assertEqual(len(engine.history(starred_only=True)), 2)
            finally:
                engine.close()

    def test_history_and_review_do_not_claim_memory_storage_is_durable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for database in (None, Path(":memory:")):
                with self.subTest(database=database):
                    cfg = AppConfig(config_path=root/"config.json", glossary_path=root/"terms.json", db_path=database)
                    engine = TranslationEngine(cfg, worker_factory=_FakeWorker)
                    server = WorkbenchServer(cfg, engine, port=0, icon_path=root/"test.ico")
                    try:
                        origin = server.start()
                        for route in ("history", "review"):
                            with urllib.request.urlopen(origin + "/api/" + route, timeout=3) as response:
                                self.assertFalse(json.load(response)["persistent"])
                    finally:
                        server.stop()
                        engine.close()

    def test_history_pages_and_invalid_deletes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = AppConfig(config_path=root / "config.json", glossary_path=root / "glossary.json",
                            db_path=root / "history.db", web_port=0)
            engine = TranslationEngine(cfg, worker_factory=_FakeWorker)
            server = WorkbenchServer(cfg, engine, port=0, icon_path=root / "tc.ico")
            url = server.start() + "/api/history"
            try:
                assert engine.store is not None
                for i in range(53):
                    record_id = engine.store.record(TranslationResult(
                        f"sample_{i}", "en_to_zh", 1, "test", "", "match" if i < 52 else "other"
                    ))
                    if i != 51:
                        engine.set_history_starred(record_id, True)

                def read_page(query):
                    with urllib.request.urlopen(url + query, timeout=3) as response:
                        return json.load(response)

                for query in ("?id=", "?id=bad", "?id=1&id=2", "?page=1", "?id=9223372036854775808"):
                    with self.subTest(query=query), self.assertRaises(urllib.error.HTTPError) as error:
                        urllib.request.urlopen(urllib.request.Request(url + query, method="DELETE"), timeout=3)
                    self.assertEqual(error.exception.code, 400)
                self.assertEqual(len(engine.history(limit=100)), 53)
                for query in ("?page=0", "?page=-1", "?page=abc"):
                    with self.assertRaises(urllib.error.HTTPError) as error:
                        read_page(query)
                    self.assertEqual(error.exception.code, 400)
                first = read_page("?q=match&starred=1")
                second = read_page("?q=match&starred=1&page=2")
                self.assertTrue(first["persistent"])
                self.assertTrue(first["generation"])
                self.assertEqual(first["generation"], second["generation"])
                for generation, payload, status in [
                    (None, {"action": "clear_unstarred"}, 409),
                    ("old-generation", {"action": "delete", "id": 1}, 409),
                    (first["generation"], {"action": "clear_unstarred", "id": 1}, 400),
                    (first["generation"], {"action": "star", "id": 1, "starred": 0}, 400),
                    (first["generation"], {"action": "delete", "id": True}, 400),
                ]:
                    headers = {"Content-Type": "application/json"}
                    if generation is not None:
                        headers["X-TranslateCraft-History-Generation"] = generation
                    request = urllib.request.Request(url + "/commit", data=json.dumps(payload).encode(),
                                                     headers=headers)
                    with self.assertRaises(urllib.error.HTTPError) as error:
                        urllib.request.urlopen(request, timeout=3)
                    self.assertEqual(error.exception.code, status)
                self.assertEqual(len(engine.history(limit=100)), 53)
                self.assertTrue(first["has_more"])
                self.assertEqual(len(first["items"]), 50)
                self.assertFalse(second["has_more"])
                self.assertEqual([x["source_text"] for x in first["items"] + second["items"]],
                                 [f"sample_{i}" for i in reversed(range(51))])
                record_id = second["items"][0]["id"]
                for generation in ("", "older-generation"):
                    for target in (url, f"{url}?id={record_id}"):
                        request = urllib.request.Request(target, method="DELETE", headers={
                            "X-TranslateCraft-History-Generation": generation,
                        })
                        with self.assertRaises(urllib.error.HTTPError) as error:
                            urllib.request.urlopen(request, timeout=3)
                        self.assertEqual(error.exception.code, 409)
                self.assertEqual(len(engine.history(limit=100)), 53)
                request = urllib.request.Request(f"{url}?id={record_id}", method="DELETE", headers={
                    "X-TranslateCraft-History-Generation": first["generation"],
                })
                with urllib.request.urlopen(request, timeout=3) as response:
                    self.assertTrue(json.load(response)["deleted"])
                self.assertFalse(read_page("?q=match&starred=1")["has_more"])
            finally:
                server.stop()
                engine.close()

    def test_wcag_aa_contrast_ratios(self) -> None:
        text_pairs = [
            (INK_PRIMARY, BG_HOUSING),
            (INK_PRIMARY, BG_SHEET),
            (INK_PRIMARY, BG_ELEVATED),
            (INK_SECONDARY, BG_HOUSING),
            (INK_SECONDARY, BG_SHEET),
            (INK_SECONDARY, BG_ELEVATED),
            (INK_SUBTLE, BG_HOUSING),
            (INK_SUBTLE, BG_SHEET),
            (INK_SUBTLE, BG_ELEVATED),
            (SIGNAL_G1, BG_SHEET),
            (SIGNAL_G1_INK, SIGNAL_G1),
            (SIGNAL_G2, BG_SHEET),
            (SIGNAL_G2_INK, SIGNAL_G2),
            (SIGNAL_EN2ZH, BG_SHEET),
            (CODE_INK, BG_CODE),
            (STATUS_OK, BG_HOUSING),
            (STATUS_WARN, BG_HOUSING),
            (STATUS_ERR, BG_HOUSING),
            (FOCUS_RING, BG_HOUSING),
        ]
        for fg, bg in text_pairs:
            ratio = contrast_ratio(fg, bg)
            self.assertGreaterEqual(ratio, 4.5, f"Contrast {fg} on {bg} is {ratio:.2f}:1 (< 4.5:1)")

        # WCAG 2.2 SC 1.4.11 non-text UI component contrast >= 3.0:1
        self.assertGreaterEqual(contrast_ratio(BORDER_CONTROL, BG_SHEET), 3.0)
        self.assertGreaterEqual(contrast_ratio(BORDER_CONTROL, BG_HOUSING), 3.0)

    def test_static_html_and_css_accessibility_rules(self) -> None:
        html_text = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        css_text = (STATIC_DIR / "styles.css").read_text(encoding="utf-8")

        inspector = _A11yHtmlInspector()
        inspector.feed(html_text)

        self.assertEqual(inspector.html_lang, "zh-CN")
        self.assertTrue(inspector.title_text.strip())
        self.assertNotIn("user-scalable=no", inspector.viewport.lower())
        self.assertNotIn("maximum-scale=1", inspector.viewport.lower())
        self.assertTrue(inspector.has_skip_link)
        self.assertEqual(inspector.headings.count(1), 1)
        # Ensure heading levels never skip (e.g., h1 -> h3)
        for prev, curr in zip(inspector.headings, inspector.headings[1:]):
            self.assertLessEqual(curr - prev, 1, f"Skipped heading level: h{prev} -> h{curr}")

        for inp in inspector.inputs:
            inp_id = inp.get("id", "")
            self.assertTrue(
                inp_id in inspector.label_fors or bool(inp.get("aria-label")),
                f"Input/textarea missing associated label: {inp}",
            )

        for btn in inspector.buttons:
            self.assertTrue(
                bool(btn["text"].strip()) or bool(btn["aria_label"].strip()),
                f"Button missing accessible name: {btn}",
            )

        self.assertEqual(inspector.bad_div_clicks, 0)
        self.assertIn("polite", inspector.aria_live_values)
        self.assertIn("alert", inspector.roles)
        self.assertIn("tablist", inspector.roles)
        for ctrl in inspector.tab_controls:
            self.assertIn(ctrl, inspector.panel_ids)

        self.assertIn("[hidden]", css_text)
        self.assertIn("display: none !important;", css_text)
        self.assertIn('id="cancel-btn"', html_text)
        self.assertIn('id="swap-io-btn"', html_text)
        self.assertIn('id="toggle-shelf-btn"', html_text)
        self.assertIn(":focus-visible", css_text)
        self.assertIn("prefers-reduced-motion: reduce", css_text)
        self.assertIn("forced-colors: active", css_text)
        self.assertIn("@media (max-width: 860px)", css_text)

    def test_workbench_server_apis_and_security(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc_web_") as tmp:
            gls_path = Path(tmp) / "glossary.json"
            gls_path.write_text(json.dumps({"terms": {"底座": "base"}, "do_not_translate": ["PUCT"]}), encoding="utf-8")
            cfg = AppConfig(glossary_path=gls_path, web_port=0)
            engine = TranslationEngine(cfg, worker_factory=lambda g, m, e: _FakeWorker(g, m, e))
            server = WorkbenchServer(cfg, engine, port=0, icon_path=Path(tmp) / "tc.ico")
            url = server.start()
            try:
                with urllib.request.urlopen(f"{url}/", timeout=2.0) as resp:
                    self.assertEqual(resp.status, 200)
                    html_body = resp.read().decode("utf-8")
                    self.assertIn("TranslateCraft", html_body)
                    self.assertIn("/static/markdown.js", html_body)

                with urllib.request.urlopen(f"{url}/static/markdown.js", timeout=2.0) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn("TranslateCraftMarkdown", resp.read().decode("utf-8"))

                # Streaming Markdown translation with protected code fence
                md_doc = "## 并发指南\n\n使用 `sessionToken`。\n\n```python\nx = 1\n```"
                md_req = urllib.request.Request(
                    f"{url}/api/translate/stream",
                    data=json.dumps({"text": md_doc, "gear": 1, "direction": "auto"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(md_req, timeout=2.0) as resp:
                    md_events = [json.loads(line) for line in resp.read().decode("utf-8").splitlines() if line.strip()]
                md_res = [ev for ev in md_events if ev["type"] == "result"][0]["result"]
                self.assertTrue(md_res["is_markdown"])
                self.assertIn("```python\nx = 1\n```", md_res["translation"])

                with urllib.request.urlopen(f"{url}/api/status", timeout=2.0) as resp:
                    status = json.loads(resp.read().decode("utf-8"))
                    self.assertIn("gear1_model", status)

                # Update glossary via API
                req = urllib.request.Request(
                    f"{url}/api/glossary",
                    data=json.dumps({"terms": {"底座": "platform foundation"}, "do_not_translate": ["PUCT", "AGY"]}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=2.0) as resp:
                    updated = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(updated["terms"]["底座"], "platform foundation")

                # Streaming NDJSON translation
                sreq = urllib.request.Request(
                    f"{url}/api/translate/stream",
                    data=json.dumps({"text": "并发幂等锁", "gear": 1, "direction": "auto"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(sreq, timeout=2.0) as resp:
                    events = [json.loads(line) for line in resp.read().decode("utf-8").splitlines() if line.strip()]
                self.assertTrue(any(ev["type"] == "delta" for ev in events))
                res_ev = [ev for ev in events if ev["type"] == "result"][0]["result"]
                self.assertEqual(res_ev["translation"], "Concurrent idempotent lock")
                self.assertIn("idempotentLock", res_ev["naming_suggestions"])

                # History recorded & clearable (1 markdown + 1 short concept = 2)
                with urllib.request.urlopen(f"{url}/api/history", timeout=2.0) as resp:
                    hist = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(len(hist["items"]), 2)

                dreq = urllib.request.Request(f"{url}/api/history", method="DELETE")
                with urllib.request.urlopen(dreq, timeout=2.0) as resp:
                    self.assertTrue(json.loads(resp.read().decode("utf-8"))["cleared"])

                # Cross-origin POST must be rejected with 403
                evil_req = urllib.request.Request(
                    f"{url}/api/warmup",
                    data=b"{}",
                    headers={"Origin": "https://evil.example", "Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(evil_req, timeout=2.0)
                self.assertEqual(ctx.exception.code, 403)
            finally:
                server.stop()
                engine.close()

    def test_v020_history_settings_bypass_and_daemon_cli(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc_v020_") as tmp:
            cfg_path = Path(tmp) / "config.json"
            gls_path = Path(tmp) / "glossary.json"
            db_path = Path(tmp) / "tc.db"
            gls_path.write_text(json.dumps({"terms": {}, "do_not_translate": []}), encoding="utf-8")
            workers: list[_FakeWorker] = []

            def _factory(g: int, m: str, e: str) -> _FakeWorker:
                w = _FakeWorker(g, m, e)
                workers.append(w)
                return w

            cfg = AppConfig(config_path=cfg_path, glossary_path=gls_path, db_path=db_path, web_port=0)
            engine = TranslationEngine(cfg, worker_factory=_factory)
            server = WorkbenchServer(cfg, engine, port=0, icon_path=Path(tmp) / "tc.ico")
            url = server.start()
            try:
                # 1. Daemon-first CLI RPC reuses running server
                d_res = _translate_via_daemon(server.port, "并发幂等锁", gear=1, direction="auto")
                self.assertIsNotNone(d_res)
                assert d_res is not None
                self.assertEqual(d_res["translation"], "Concurrent idempotent lock")
                self.assertFalse(d_res["cached"])
                self.assertEqual(workers[0].user_turns, 1)

                # 2. Second call hits cache (0 new worker turns), while bypass_cache=True forces worker turn
                d_cached = _translate_via_daemon(server.port, "并发幂等锁", gear=1, direction="auto")
                assert d_cached is not None
                self.assertTrue(d_cached["cached"])
                self.assertEqual(workers[0].user_turns, 1)

                d_forced = _translate_via_daemon(
                    server.port, "并发幂等锁", gear=1, direction="auto", bypass_cache=True
                )
                assert d_forced is not None
                self.assertFalse(d_forced["cached"])
                self.assertEqual(workers[0].user_turns, 2)

                # Add a second distinct record for search/star/delete verification
                _translate_via_daemon(server.port, "## 并发指南\n\n```python\nx = 1\n```", gear=1, direction="auto")

                with urllib.request.urlopen(f"{url}/api/history?q=idempotent", timeout=2.0) as resp:
                    q_items = json.loads(resp.read().decode("utf-8"))["items"]
                self.assertEqual(len(q_items), 1)
                star_id = q_items[0]["id"]

                star_req = urllib.request.Request(
                    f"{url}/api/history/star",
                    data=json.dumps({"id": star_id, "starred": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(star_req, timeout=2.0) as resp:
                    self.assertTrue(json.loads(resp.read().decode("utf-8"))["starred"])

                with urllib.request.urlopen(f"{url}/api/history?starred=1", timeout=2.0) as resp:
                    s_items = json.loads(resp.read().decode("utf-8"))["items"]
                self.assertEqual(len(s_items), 1)

                # DELETE /api/history preserves starred record
                with urllib.request.urlopen(urllib.request.Request(f"{url}/api/history", method="DELETE"), timeout=2.0):
                    pass
                with urllib.request.urlopen(f"{url}/api/history", timeout=2.0) as resp:
                    rem = json.loads(resp.read().decode("utf-8"))["items"]
                self.assertEqual(len(rem), 1)
                self.assertEqual(rem[0]["id"], star_id)

                # DELETE /api/history?id=<id> deletes single record
                del_one = urllib.request.Request(f"{url}/api/history?id={star_id}", method="DELETE")
                with urllib.request.urlopen(del_one, timeout=2.0) as resp:
                    self.assertTrue(json.loads(resp.read().decode("utf-8"))["deleted"])

                # 3. GET/POST /api/settings validation & persistence
                with urllib.request.urlopen(f"{url}/api/settings", timeout=2.0) as resp:
                    cur_settings = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(cur_settings["hotkey_selection"], "Alt+Q")
                self.assertIsInstance(cur_settings["launch_at_startup"], bool)

                bad_set = urllib.request.Request(
                    f"{url}/api/settings",
                    data=json.dumps({"hotkey_selection": "BadKey+?"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(bad_set, timeout=2.0)
                self.assertEqual(ctx.exception.code, 400)

                good_set = urllib.request.Request(
                    f"{url}/api/settings",
                    data=json.dumps(
                        {
                            "hotkey_selection": "Ctrl+Alt+Q",
                            "hotkey_input": "Alt+Shift+Q",
                            "gear1_model": "gemini-4-hydrogen-low",
                            "gear2_model": "gemini-4-carbon-high",
                            "auto_copy_gear1": True,
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(good_set, timeout=2.0) as resp:
                    saved = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(saved["ok"])
                self.assertTrue(cfg.auto_copy_gear1)
                persisted = json.loads(cfg_path.read_text(encoding="utf-8"))
                self.assertEqual(persisted["hotkey_selection"], "Ctrl+Alt+Q")
            finally:
                server.stop()
                engine.close()

    def test_markdown_js_renderer_and_xss_defense(self) -> None:
        md_js_path = (STATIC_DIR / "markdown.js").as_posix()
        script = f"""
const assert = require('assert');
const md = require({json.dumps(md_js_path)});

function makeDoc() {{
  function createEl(tag) {{
    return {{
      tag: tag.toLowerCase(),
      className: '',
      attrs: {{}},
      style: {{}},
      children: [],
      _text: '',
      set textContent(v) {{ this._text = String(v); this.children = []; }},
      get textContent() {{
        return this.children.length ? this.children.map(c => c.textContent).join('') : this._text;
      }},
      setAttribute(k, v) {{ this.attrs[k] = String(v); }},
      appendChild(c) {{ this.children.push(c); return c; }},
      append(...cs) {{ for (const c of cs) this.children.push(c); }},
      addEventListener() {{}},
    }};
  }}
  return {{
    createElement: createEl,
    createTextNode(t) {{ return {{ tag: '#text', textContent: String(t), children: [] }}; }},
  }};
}}

function walk(node, acc = []) {{
  acc.push(node);
  for (const ch of (node.children || [])) walk(ch, acc);
  return acc;
}}

assert.strictEqual(md.isSafeUrl('https://example.com/a'), true);
assert.strictEqual(md.isSafeUrl('#section-1'), true);
assert.strictEqual(md.isSafeUrl('javascript:alert(1)'), false);
assert.strictEqual(md.isSafeUrl('data:text/html,<script>alert(1)</script>'), false);

const sample = [
  '## 标题 **加粗** `code`',
  '',
  '> [!NOTE]',
  '> 含 <script>alert(1)</script> 与 [危险链接](javascript:alert(1)) 及 [安全链接](https://example.com)',
  '',
  '- [x] 已完成任务',
  '- [ ] 未完成 ~~旧方案~~ *斜体*',
  '  - 嵌套子项',
  '',
  '| 列A | 列B |',
  '| :--- | ---: |',
  '| `a` | 值B |',
  '',
  '```python',
  'print("hi")',
].join('\\n');

const doc = makeDoc();
const root = doc.createElement('div');
md.renderMarkdown(root, sample, {{ doc, streaming: true, onCopyCode: () => {{}} }});
const nodes = walk(root);

assert(nodes.some(n => n.tag === 'p' && n.className.includes('md-h2')), 'Heading rendered as md-h2');
assert(!nodes.some(n => n.tag === 'script'), 'Zero <script> elements created');
const links = nodes.filter(n => n.tag === 'a');
assert.strictEqual(links.length, 1, 'Only safe link rendered as <a>');
assert.strictEqual(links[0].attrs.href, 'https://example.com');
assert(nodes.some(n => n.tag === 'th' && n.attrs.scope === 'col'), 'Table has <th scope=col>');
assert(nodes.some(n => n.tag === 'code' && n.textContent.includes('print("hi")')), 'Unclosed streaming fence rendered');
assert(nodes.some(n => n.className && n.className.includes('md-alert-note')), 'GitHub alert rendered');
assert(nodes.some(n => n.className && n.className.includes('md-task-box is-checked')), 'Checked task box rendered');
assert(nodes.some(n => n.className === 'streaming-cursor'), 'Streaming cursor rendered');
console.log('MARKDOWN_JS_OK');
"""
        proc = subprocess.run(
            ["node", "-e", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"node test failed: {proc.stderr}\n{proc.stdout}")
        self.assertIn("MARKDOWN_JS_OK", proc.stdout)

    def test_upgraded_ghost_hud_renders_gears_cleanly(self) -> None:
        import gc
        self.addCleanup(gc.collect)
        cfg = AppConfig()
        engine = TranslationEngine(cfg, worker_factory=lambda g, m, e: _FakeWorker(g, m, e))
        hud = GhostHudApp(config=cfg, engine=engine)
        try:
            md_result = (
                "## Concurrency Guide\n\n"
                "> [!NOTE]\n"
                "> Protect `sessionToken` with **idempotency** and see [Docs](https://example.com).\n\n"
                "- [x] Done item\n"
                "- [ ] Pending ~~old~~ *italic* item\n\n"
                "| Step | Cost |\n"
                "| --- | --- |\n"
                "| Warm | 1.7s |\n\n"
                "---\n\n"
                "```python\n"
                "x = 1\n"
                "```"
            )
            g1 = TranslationResult(
                source_text="## 并发指南",
                direction="zh2en",
                gear=1,
                model="gemini-4-hydrogen-low",
                raw_output=md_result,
                translation=md_result,
                naming_suggestions=(),
                duration_ms=1200,
                is_markdown=True,
            )
            g2 = TranslationResult(
                source_text="先把底座跑稳",
                direction="zh2en",
                gear=2,
                model="gemini-4-carbon-high",
                raw_output="",
                translation="Stabilize the **platform foundation** first.",
                variants=(
                    {"index": "1", "label": "Tech / PR 技术精炼", "text": "Stabilize the **platform foundation** first."},
                    {"index": "2", "label": "Polite 礼貌协作", "text": "Let's solidify `foundation` before expanding."},
                    {"index": "3", "label": "Native 地道口语", "text": "- Nail the core first\n- Then scale"},
                ),
                note="底座结合技术上下文译为 platform foundation。",
                duration_ms=2800,
                is_markdown=True,
            )

            def _exercise() -> None:
                engine.translate("并发幂等锁")
                self.assertIsNotNone(render_icon(hud.root, "refresh"))
                hud._render_result(g1)
                hud._toggle_pin()
                self.assertIn("取消固定", str(hud.footer_lbl.cget("text")))
                hud._toggle_pin()
                hud._toggle_markdown_view()  # rendered -> raw
                hud._toggle_markdown_view()  # raw -> rendered
                hud._render_result(g2)
                hud._step_history(0)
                hud._force_retranslate()
                hud.root.after(140, hud.post_quit)

            hud.root.after(120, _exercise)
            hud.run(auto_exit_ms=900)
        finally:
            engine.close()


if __name__ == "__main__":
    unittest.main()
