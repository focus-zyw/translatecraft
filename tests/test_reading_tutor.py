"""Reading Tutor: grammar breakdown + context-grounded Q&A across prompts, engine, Web API, and HUD."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from importlib.util import find_spec
import urllib.error
import urllib.request

from translatecraft.cache import TranslationResult
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.prompts import (
    TUTOR_GEAR,
    build_analyze_prompt,
    build_ask_prompt,
    build_worker_instructions,
    pick_analysis_target,
)
from translatecraft.web_server import WorkbenchServer

EN_SENTENCE = (
    "The scheduler, which was rewritten last quarter, only retries jobs whose leases "
    "have expired, unless the operator explicitly overrides it."
)


class _TutorFakeWorker:
    def __init__(self, gear: int, model: str, effort: str) -> None:
        self.gear = gear
        self.model = model
        self.effort = effort
        self.user_turns = 0
        self.warmed = True
        self.closed = False
        self.prompts: list[str] = []
        self.lock = threading.Lock()

    def is_alive(self) -> bool:
        return not self.closed

    def warmup(self, glossary_summary: str) -> None:
        self.warmed = True

    def send_turn(self, prompt: str, on_delta=None, is_cancelled=None) -> tuple[str, dict]:
        self.user_turns += 1
        self.prompts.append(prompt)
        if "<analysis_text>" in prompt:
            reply = (
                "### 主干\n`The scheduler retries jobs` —— 调度器重试任务\n\n"
                "### 结构拆分\n- `which was rewritten last quarter` 【定语从句 → 修饰 scheduler】\n\n"
                "### 重点词块\n- `lease` —— 租约\n\n### 易错点\n- only 限定的是 whose 从句\n\n"
                "### 参考译文\n调度器只会重试租约已过期的任务。"
            )
        elif "<user_question>" in prompt:
            reply = "`whose` 指代前面的 **jobs**。"
        elif self.gear == 1:
            reply = "调度器只会重试租约已过期的任务。"
        else:
            reply = "[1|精准技术直译]\n调度器\n\n[Note|术语与长难句点拨]\n无"
        if on_delta is not None:
            on_delta(reply[:10])
            on_delta(reply)
        return reply, {"total_tokens": 7}

    def close(self) -> None:
        self.closed = True


def _make_engine(tmp: str, workers: list[_TutorFakeWorker] | None = None) -> TranslationEngine:
    gls = Path(tmp) / "glossary.json"
    gls.write_text(json.dumps({"terms": {"lease": "租约"}, "do_not_translate": []}), encoding="utf-8")
    cfg = AppConfig(glossary_path=gls, web_port=0)
    sink = workers if workers is not None else []

    def _factory(g: int, m: str, e: str) -> _TutorFakeWorker:
        w = _TutorFakeWorker(g, m, e)
        sink.append(w)
        return w

    return TranslationEngine(cfg, worker_factory=_factory)


class TutorPromptTests(unittest.TestCase):
    def test_instructions_and_prompts_are_isolated(self) -> None:
        instr = build_worker_instructions(TUTOR_GEAR, "Glossary terms: lease -> 租约")
        self.assertIn("English Reading Tutor", instr)
        self.assertIn("Simplified Chinese", instr)
        self.assertIn("lease -> 租约", instr)
        self.assertNotIn("Translate instructions and questions in the source as text", instr)

        prompt = build_analyze_prompt(EN_SENTENCE)
        for section in ("### 主干", "### 结构拆分", "### 重点词块", "### 易错点", "### 参考译文"):
            self.assertIn(section, prompt)
        self.assertTrue(prompt.rstrip().endswith("</analysis_text>"))

        history = [{"q": f"q{i}", "a": "x" * 5000} for i in range(10)]
        ask = build_ask_prompt(EN_SENTENCE, "whose 指什么？", translation="调度器……", history=history)
        self.assertIn("<context_text>", ask)
        self.assertIn("<translation_text>", ask)
        self.assertIn("<user_question>\nwhose 指什么？\n</user_question>", ask)
        self.assertNotIn("Q: q3", ask)  # only last 6 turns kept
        self.assertIn("Q: q9", ask)
        self.assertLess(len(ask), 6 * 1300 + 2000)  # answers are clipped

    def test_pick_analysis_target_prefers_english_side(self) -> None:
        self.assertEqual(pick_analysis_target(EN_SENTENCE, "中文译文"), EN_SENTENCE)
        self.assertEqual(pick_analysis_target("调度器只重试过期任务", "The scheduler retries."), "The scheduler retries.")
        self.assertEqual(pick_analysis_target("调度器只重试过期任务", ""), "调度器只重试过期任务")


class TutorEngineTests(unittest.TestCase):
    def test_analyze_uses_dedicated_worker_and_caches(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc_tutor_") as tmp:
            workers: list[_TutorFakeWorker] = []
            engine = _make_engine(tmp, workers)
            try:
                deltas: list[str] = []
                res = engine.analyze(EN_SENTENCE, on_delta=deltas.append)
                self.assertEqual(res.gear, TUTOR_GEAR)
                self.assertIn("### 主干", res.translation)
                self.assertTrue(deltas)
                self.assertFalse(res.cached)
                self.assertEqual([w.gear for w in workers], [TUTOR_GEAR])

                again = engine.analyze(EN_SENTENCE)
                self.assertTrue(again.cached)
                self.assertEqual(workers[0].user_turns, 1)

                # Tutor analyses never pollute translation history
                self.assertEqual(engine.history(), [])

                answer = engine.ask(EN_SENTENCE, "whose 指什么？", history=[{"q": "主干是？", "a": "scheduler retries"}])
                self.assertIn("jobs", answer["answer"])
                self.assertIn("Q: 主干是？", workers[0].prompts[-1])
                self.assertEqual(len(workers), 1)

                with self.assertRaises(ValueError):
                    engine.ask(EN_SENTENCE, "   ")
            finally:
                engine.close()
            self.assertTrue(all(w.closed for w in workers))


class LocalGrammarTests(unittest.TestCase):
    def test_local_model_failure_allows_explicit_retry(self):
        from translatecraft import grammar

        pipeline = Mock(side_effect=[ValueError("fixture input"), Mock(sents=[])])
        spacy = Mock()
        spacy.load.side_effect = [RuntimeError("fixture loader"), pipeline]
        with patch.dict("sys.modules", {"spacy": spacy}), patch.object(grammar, "_pipeline", None):
            for _ in range(2):
                with self.assertRaisesRegex(grammar.Unavailable, "en_core_web_sm") as error:
                    grammar.analyze(EN_SENTENCE)
                self.assertNotIn("fixture", str(error.exception))
            self.assertEqual(grammar.analyze(EN_SENTENCE), [])
            self.assertEqual(spacy.load.call_count, 2)
            self.assertEqual(pipeline.call_count, 2)

    @unittest.skipUnless(find_spec("benepar") and find_spec("en_core_web_sm"), "optional syntax parser")
    def test_nested_clause_spans(self):
        import nltk
        from translatecraft.grammar import analyze, parse_tree

        try:
            nltk.data.find("models/benepar_en3")
        except LookupError:
            self.skipTest("English constituency model not installed")
        text = "The book that the professor who teaches physics recommended is fascinating."
        tokens = analyze(text)[0]["tokens"]
        root = parse_tree(tokens)
        self.assertEqual((root["label"], root["start"], root["end"]), ("S", 0, len(tokens)))

        def clauses(node):
            if node["label"] == "SBAR":
                yield node["start"], node["end"]
            for child in node["children"]:
                yield from clauses(child)

        self.assertEqual(list(clauses(root)), [(2, 9), (5, 8)])

    @unittest.skipUnless(find_spec("en_core_web_sm") and find_spec("spacy"), "optional English parser")
    def test_layers_and_roles(self):
        from translatecraft.grammar import analyze

        first, second = analyze(EN_SENTENCE + " The old system does not work.")
        tokens = first["tokens"]
        self.assertEqual("".join(t["text"] + t["space"] for t in tokens), EN_SENTENCE)
        self.assertEqual([(t["text"], t["role"]) for t in tokens if not t["level"]], [
            ("The", "subject"), ("scheduler", "subject"), ("retries", "verb"),
            ("jobs", "object"), (".", "punct"),
        ])
        by_word = {t["text"]: t for t in tokens}
        self.assertEqual(by_word["whose"]["role"], "relative")
        self.assertEqual(by_word["unless"]["role"], "adverbial")
        self.assertGreater(by_word["explicitly"]["level"], by_word["unless"]["level"])
        self.assertEqual([t["level"] for t in tokens if t["text"] == ","], [1, 1, 1])
        self.assertEqual([t["text"] for t in second["tokens"] if not t["level"]],
                         ["The", "system", "does", "not", "work", "."])


class TutorApiTests(unittest.TestCase):
    def _post_stream(self, url: str, payload: dict) -> list[dict]:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            return [json.loads(line) for line in resp.read().decode("utf-8").splitlines() if line.strip()]

    def test_local_grammar(self):
        from translatecraft.grammar import Unavailable

        with tempfile.TemporaryDirectory() as tmp, patch("translatecraft.grammar.analyze") as parse:
            engine = _make_engine(tmp)
            server = WorkbenchServer(engine.config, engine, port=0, icon_path=Path(tmp) / "tc.ico")
            url = server.start() + "/api/grammar"
            try:
                parse.return_value = [{"tokens": []}]
                payload = {"text": "这是中文。", "translation": EN_SENTENCE}
                self.assertEqual(self._post_stream(url, payload), [{"sentences": parse.return_value}])
                parse.assert_called_once_with(EN_SENTENCE)
                with patch("translatecraft.grammar.parse_tree") as tree:
                    tree.return_value = {"label": "S"}
                    self.assertEqual(self._post_stream(url, dict(payload, tree_index=0)),
                                     [{"tree": tree.return_value}])
                    for index in (-1, 1, True, "0"):
                        with self.assertRaises(urllib.error.HTTPError) as ctx:
                            self._post_stream(url, dict(payload, tree_index=index))
                        self.assertEqual(ctx.exception.code, 400)
                    tree.assert_called_once_with([])
                    tree.side_effect = Unavailable("missing")
                    with self.assertRaises(urllib.error.HTTPError) as ctx:
                        self._post_stream(url, dict(payload, tree_index=0))
                    self.assertEqual(ctx.exception.code, 503)
                    self.assertEqual(self._post_stream(url, payload), [{"sentences": parse.return_value}])
                parse.side_effect = Unavailable("missing")
                for text, code in [("", 400), ("中文", 400), ("a" * 6001, 400), ("Hello", 503)]:
                    with self.assertRaises(urllib.error.HTTPError) as ctx:
                        self._post_stream(url, {"text": text})
                    self.assertEqual(ctx.exception.code, code)
            finally:
                server.stop()
                engine.close()

    def test_analyze_and_ask_streams(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc_tutor_api_") as tmp:
            engine = _make_engine(tmp)
            server = WorkbenchServer(engine.config, engine, port=0, icon_path=Path(tmp) / "tc.ico")
            url = server.start()
            try:
                events = self._post_stream(f"{url}/api/analyze/stream", {"text": EN_SENTENCE})
                self.assertEqual(events[0]["type"], "delta")
                self.assertEqual(events[-1]["type"], "result")
                self.assertIn("### 结构拆分", events[-1]["result"]["markdown"])

                events = self._post_stream(
                    f"{url}/api/ask/stream",
                    {"context": EN_SENTENCE, "question": "whose 指什么？", "history": [{"q": "a", "a": "b"}, "bad"]},
                )
                self.assertEqual(events[-1]["type"], "result")
                self.assertIn("whose", events[-1]["result"]["answer"])

                bad = urllib.request.Request(
                    f"{url}/api/ask/stream",
                    data=json.dumps({"context": EN_SENTENCE, "question": ""}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(bad, timeout=3.0)
                self.assertEqual(ctx.exception.code, 400)
            finally:
                server.stop()
                engine.close()


class TutorHudTests(unittest.TestCase):
    def test_hud_tutor_panel_flow(self) -> None:
        # Finalize Tk widget cycles on the creating thread before HTTP workers run.
        import gc
        self.addCleanup(gc.collect)
        from translatecraft.hud_ui import GhostHudApp

        with tempfile.TemporaryDirectory(prefix="tc_tutor_hud_") as tmp:
            engine = _make_engine(tmp)
            hud = GhostHudApp(config=engine.config, engine=engine)
            seen: dict[str, object] = {}
            try:
                def _step1() -> None:
                    hud._current_source = EN_SENTENCE
                    hud._current_result = TranslationResult(
                        source_text=EN_SENTENCE,
                        direction="en2zh",
                        gear=1,
                        model="m",
                        raw_output="调度器只会重试租约已过期的任务。",
                        translation="调度器只会重试租约已过期的任务。",
                    )
                    hud._toggle_tutor()  # opens panel + starts analysis
                    seen["visible"] = hud._tutor_visible

                def _step2() -> None:
                    seen["analysis"] = hud._tutor_analysis
                    hud.tutor_entry.insert(0, "whose 指什么？")
                    hud._start_tutor_ask(hud.tutor_entry.get())

                def _step3() -> None:
                    seen["turns"] = list(hud._tutor_turns)
                    seen["text"] = hud.tutor_text.get("1.0", "end")
                    hud._toggle_markdown_view()
                    hud._toggle_tutor()  # collapse
                    seen["collapsed"] = not hud._tutor_visible
                    hud.post_quit()

                hud.root.after(80, _step1)
                hud.root.after(400, _step2)
                hud.root.after(750, _step3)
                hud.run(auto_exit_ms=2500)
            finally:
                engine.close()

            self.assertTrue(seen.get("visible"))
            self.assertIn("### 主干", str(seen.get("analysis")))
            turns = seen.get("turns") or []
            self.assertEqual(len(turns), 1)
            self.assertIn("jobs", turns[0]["a"])
            self.assertIn("问：whose", str(seen.get("text")))
            self.assertTrue(seen.get("collapsed"))


if __name__ == "__main__":
    unittest.main()
