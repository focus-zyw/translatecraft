"""Deterministic contention tests. Timeouts are deadlock guards, not speed assertions."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import socket
import tempfile
from threading import Event
import unittest
from unittest.mock import Mock, patch

from translatecraft.cache import TranslationResult
from translatecraft.codex_worker import CodexWorker, TurnCancelled, WorkerStreamError
from translatecraft.config import AppConfig, GlossaryUnavailable
from translatecraft.engine import TranslationEngine


class TranslationPerformanceTests(unittest.TestCase):
    def test_stream_detects_abort_before_idle_heartbeat(self):
        from translatecraft.web_server import _WorkbenchHandler

        server, client = socket.socketpair()
        with server, client, server.makefile("wb", buffering=0) as output:
            handler = Mock(connection=server, wfile=output)
            with patch("translatecraft.web_server.time.monotonic", return_value=1) as clock:
                _, disconnected = _WorkbenchHandler._open_ndjson_stream(handler)
                # A client can finish sending and still be reading the response.
                client.shutdown(socket.SHUT_WR)
                clock.return_value = 1.1
                self.assertFalse(disconnected())
                client.close()
                for tick in (1.2, 1.3, 1.4):
                    clock.return_value = tick
                    if disconnected():
                        break
                self.assertTrue(disconnected())

    def setUp(self):
        # These tests exercise Codex contention with single-word fixtures.
        dictionary = patch("translatecraft.ecdict.lookup", return_value="")
        dictionary.start()
        self.addCleanup(dictionary.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.config = AppConfig(glossary_path=root / "glossary.json", db_path=root / "cache.db",
                                batch_concurrency=2)
        self.workers = []

        def factory(gear, model, effort):
            worker = CodexWorker("unused", model, effort, gear, root)
            worker.warmed = True
            worker.warmup = Mock()
            worker.is_alive = lambda: not worker.closed
            worker._run_turn = Mock(side_effect=self.run_turn)
            self.workers.append(worker)
            return worker

        self.engine = TranslationEngine(self.config, worker_factory=factory)
        self.addCleanup(self.engine.close)
        self.pool = ThreadPoolExecutor(8)
        self.addCleanup(self.pool.shutdown)
        self.started, self.release = Event(), Event()
        self.addCleanup(self.release.set)

    def run_turn(self, prompt, on_delta, is_cancelled):
        if on_delta:
            on_delta("首")
        if "blocked" in prompt:
            self.started.set()
            self.assertTrue(self.release.wait(5))
        return "首字", {}

    def start_blocked(self, **kwargs):
        future = self.pool.submit(self.engine.translate, "blocked", **kwargs)
        self.assertTrue(self.started.wait(2))
        return future

    def test_interactive_uses_warm_spare_before_primary_finishes(self):
        self.engine._ensure_pool_slot(0)
        self.engine._ensure_pool_slot(1)
        first = self.start_blocked()
        partials = []
        second = self.pool.submit(self.engine.translate, "second", on_delta=partials.append)
        self.assertEqual(second.result(2).translation, "首字")
        self.assertEqual(partials, ["首"])
        self.assertFalse(first.done())
        self.release.set()
        first.result(2)
        self.assertEqual([w.user_turns for w in self.workers], [1, 1])

    def test_identical_requests_share_live_progress_and_one_turn(self):
        first = self.start_blocked(record_history=False)
        listeners = [Event() for _ in range(7)]
        followers = [
            self.pool.submit(self.engine.translate, " blocked ", on_delta=lambda text, e=e: e.set())
            for e in listeners
        ]
        self.assertTrue(all(e.wait(2) for e in listeners))
        self.release.set()
        self.assertTrue(all(f.result(2) == first.result(2) for f in followers))
        self.assertEqual([w.user_turns for w in self.workers], [1])
        self.assertEqual(len(self.engine.history()), 1)
        self.assertTrue(self.engine.translate("blocked").cached)
        self.engine.translate("blocked", bypass_cache=True)
        self.assertEqual(self.workers[0].user_turns, 2)

    def test_cancellation_during_final_delta_prevents_cache_and_history_writes(self):
        for forced in (False, True):
            text = f"Cancel during final response {forced}."
            cancelled = Event()

            def late(**kwargs):
                kwargs["on_delta"]("partial")
                return "late", {}, "fixture"

            with patch.object(self.engine, "_run_turn", side_effect=late):
                with self.assertRaises(TurnCancelled):
                    self.engine.translate(text, bypass_cache=forced, on_delta=lambda _: cancelled.set(),
                                          is_cancelled=cancelled.is_set)
            self.assertEqual(self.engine.history(query=text), [])
            with patch.object(self.engine, "_run_turn", return_value=("fresh", {}, "fixture")) as turn:
                self.assertEqual(self.engine.translate(text).translation, "fresh")
                turn.assert_called_once()

    def test_cancel_one_listener_keeps_producer_alive(self):
        first = self.start_blocked()
        cancel = Event()
        follower = self.pool.submit(self.engine.translate, "blocked", on_delta=lambda _: cancel.set(),
                                    is_cancelled=cancel.is_set)
        with self.assertRaises(TurnCancelled):
            follower.result(2)
        self.release.set()
        self.assertEqual(first.result(2).translation, "首字")
        self.assertFalse(self.workers[0].closed)

    def test_cancel_producer_allows_listener_to_take_over(self):
        cancel = Event()
        first = self.start_blocked(is_cancelled=cancel.is_set)
        follower = self.pool.submit(self.engine.translate, "blocked", on_delta=lambda _: cancel.set())
        self.assertTrue(cancel.wait(2))
        self.release.set()
        with self.assertRaises(TurnCancelled):
            first.result(2)
        self.assertEqual(follower.result(2).translation, "首字")
        self.assertEqual(len(self.workers), 2)
        self.assertFalse(self.engine._pending)

    def test_queue_cancellation_releases_ticket_without_exceeding_limit(self):
        self.config.batch_concurrency = 1
        first = self.start_blocked()
        waiting, cancel = Event(), Event()

        def cancelled():
            if self.engine._pool_queue:
                waiting.set()
            return cancel.is_set()

        queued = self.pool.submit(self.engine.translate, "other", is_cancelled=cancelled)
        self.assertTrue(waiting.wait(2))
        cancel.set()
        with self.assertRaises(TurnCancelled):
            queued.result(2)
        self.assertEqual(len(self.workers), 1)
        self.release.set()
        first.result(2)
        self.assertEqual(self.pool.submit(self.engine.translate, "next").result(2).translation, "首字")

    def test_shared_failure_retries_once_then_releases_slot_and_key(self):
        original = self.run_turn

        def fail(prompt, on_delta, is_cancelled):
            original(prompt, on_delta, is_cancelled)
            raise WorkerStreamError("offline")

        self.run_turn = fail
        first = self.start_blocked()
        joined = Event()
        second = self.pool.submit(self.engine.translate, "blocked", on_delta=lambda _: joined.set())
        self.assertTrue(joined.wait(2))
        self.release.set()
        for future in (first, second):
            with self.assertRaisesRegex(WorkerStreamError, "offline"):
                future.result(2)
        self.assertEqual(len(self.workers), 2)
        self.assertFalse(self.engine._busy_slots)
        self.assertFalse(self.engine._pending)
        self.run_turn = original
        self.assertFalse(self.engine.translate("blocked").cached)

    def test_same_text_different_directions_do_not_share_work(self):
        first = self.start_blocked(direction_override="en2zh")
        distinct = Event()
        second = self.pool.submit(self.engine.translate, "blocked", direction_override="zh2en",
                                  on_delta=lambda _: distinct.set())
        self.assertTrue(distinct.wait(2))
        self.assertEqual(len(self.workers), 2)
        self.release.set()
        self.assertNotEqual(first.result(2).direction, second.result(2).direction)

    def test_bulk_hits_deduplicate_and_promote_to_memory(self):
        store = self.engine.store
        fp = self.engine._cache_snapshot(1).fingerprint
        items = [{"id": str(i), "text": f"word {i % 40}"} for i in range(60)]
        for item in items[:40]:
            text = item["text"]
            store.put_cached(fp, TranslationResult(text, "en2zh", 1, "m", text, text))
        store._conn.execute("UPDATE translation_cache SET updated_at = 0")
        store._conn.commit()
        queries = []
        store._conn.set_trace_callback(queries.append)
        results = self.engine.translate_batch(items, "en2zh")
        self.assertEqual([r["translation"] for r in results], [i["text"] for i in items])
        clock = "SELECT tick FROM refresh_clock WHERE id=1"
        self.assertEqual(queries.count(clock), 1)
        self.assertEqual(sum(q.startswith("SELECT * FROM translation_cache") for q in queries), 1)
        self.assertEqual(queries.count("COMMIT"), 1)
        queries.clear()
        self.assertEqual(self.engine.translate_batch(items, "en2zh"), results)
        self.assertEqual(queries, [clock])
        self.assertFalse(self.workers)

    def test_each_segment_gets_first_preview_even_in_same_burst(self):
        def stream(prompt, on_delta, is_cancelled):
            on_delta("@@0@@ A")
            on_delta("@@0@@ A\n@@1@@ B")
            return "@@0@@ A\n@@1@@ B", {}

        self.run_turn = stream
        partials = []
        self.engine.translate_batch([{"text": "one"}, {"text": "two"}], "en2zh", on_partial=partials.append)
        self.assertEqual([p["text"] for p in partials], ["A", "B"])

    def test_cache_tracks_model_effort_and_backup_configuration(self):
        from translatecraft.fallback import Fallback

        text = "Cache this sentence."
        with patch.object(self.engine, "_run_turn", return_value=("译文", {}, "fixture")) as turn:
            self.engine.translate(text)
            self.assertTrue(self.engine.translate(text).cached)
            self.engine.apply_model_settings("new-model", self.config.gear2_model)
            self.assertFalse(self.engine.translate(text).cached)
            self.config.gear1_effort = "different"
            self.assertFalse(self.engine.translate_batch([{"text": text}])[0]["cached"])
            self.config.fallback = Fallback(True, "https://example.invalid/v1", "test")
            self.assertFalse(self.engine.translate(text).cached)
            self.config.fallback = Fallback(True, "https://example.invalid/v1", "next")
            self.assertFalse(self.engine.translate(text).cached)
            self.assertTrue(self.engine.translate(text).cached)
            self.assertFalse(self.engine.translate(text, bypass_cache=True).cached)
            self.assertEqual(turn.call_count, 6)

    def test_model_change_after_restart_misses_persistent_refinement_cache(self):
        text = "Polish this."
        with patch.object(self.engine, "_run_turn", return_value=("edited", {}, "first")):
            self.engine.translate(text, gear=2)
        self.config.gear2_model = "second"
        other = TranslationEngine(self.config)
        self.addCleanup(other.close)
        with patch.object(other, "_run_turn", return_value=("revised", {}, "second")):
            self.assertEqual(other.translate(text, gear=2).translation, "revised")

    def test_interrupted_batch_only_commits_successful_provider_output(self):
        from translatecraft.fallback import Fallback

        def interrupted(**kwargs):
            kwargs["on_delta"]("@@0@@ discarded\n@@1@@ unfinished")
            raise WorkerStreamError("offline")

        items = [{"id": "a", "text": "First."}, {"id": "b", "text": "Second."}]
        emitted, previews = [], []
        with patch.object(self.engine, "_run_pool_turn_with_recovery", side_effect=interrupted):
            with self.assertRaises(WorkerStreamError):
                self.engine.translate_batch(items, on_item=emitted.append, record_history=True)
            self.assertEqual(emitted, [])
            self.assertEqual(self.engine.history(), [])
            self.config.fallback = Fallback(True, "https://example.invalid/v1", "fixture")
            with patch.object(Fallback, "complete", return_value=("@@0@@ 甲\n@@1@@ 乙", {})):
                result = self.engine.translate_batch(items, on_item=emitted.append, on_partial=previews.append,
                                                     record_history=True)
        self.assertEqual([p["text"] for p in previews], ["discarded", "unfinished"])
        self.assertEqual([r["translation"] for r in result], ["甲", "乙"])
        self.assertEqual([r["model"] for r in emitted], ["API · fixture"] * 2)
        self.assertEqual(self.engine.translate("First.").translation, "甲")

    def test_empty_markdown_cannot_replace_valid_history_or_poison_cache(self):
        text = "# Test heading"
        with patch.object(self.engine, "_run_turn") as turn:
            turn.return_value = ("# 标题", {}, "fixture")
            self.engine.translate(text)
            turn.return_value = ("```markdown\n\n```", {}, "fixture")
            with self.assertRaisesRegex(WorkerStreamError, "有效译文"):
                self.engine.translate(text, bypass_cache=True)
            self.engine.cache.clear()
            self.assertEqual(self.engine.translate(text).translation, "# 标题")
            self.assertEqual(self.engine.history()[0]["translation"], "# 标题")
            self.assertEqual(turn.call_count, 2)
            with self.engine.store._conn as db:
                db.execute("UPDATE translation_cache SET translation=''")
            self.engine.cache.clear()
            turn.return_value = ("# 新标题", {}, "fixture")
            self.assertEqual(self.engine.translate(text).translation, "# 新标题")
            self.assertEqual(turn.call_count, 3)

    def test_invalid_glossary_never_seeds_or_reuses_empty_cache(self):
        path = self.config.glossary_path
        text = "Check fixture latency."
        with patch.object(self.engine, "_run_turn", return_value=("无术语", {}, "fixture")) as turn:
            self.engine.translate(text)  # Missing file is the normal empty configuration.
            turn.reset_mock()
            for broken in (b"{", b'{"terms":{"latency":null}}', b'{"do_not_translate":[42]}'):
                path.write_bytes(broken)
                with self.assertRaises(GlossaryUnavailable):
                    self.engine.translate(text)
                with self.assertRaises(GlossaryUnavailable):
                    self.engine.translate(text, gear=2)
                with self.assertRaises(GlossaryUnavailable):
                    self.engine.translate_batch([{"text": text}])
                self.assertEqual(path.read_bytes(), broken)
            with patch.object(Path, "read_text", side_effect=PermissionError):
                with self.assertRaises(GlossaryUnavailable):
                    self.engine.translate(text, bypass_cache=True)
            turn.assert_not_called()

    def test_bad_reload_keeps_valid_prompt_until_same_timestamp_repair(self):
        path = self.config.glossary_path
        text = "Check fixture latency."
        path.write_text('{"terms":{"latency":"First"}}')
        stamp = path.stat().st_mtime_ns
        with patch.object(self.engine, "_run_turn", return_value=("第一版", {}, "fixture")) as turn:
            self.engine.translate(text)
            broken = b'{"terms":{"latency":null}}'
            path.write_bytes(broken)
            self.engine.cache.clear()
            self.assertEqual(self.engine.translate(text).translation, "第一版")
            self.assertEqual(turn.call_count, 1)
            self.engine.translate(text, bypass_cache=True)
            self.assertIn("latency -> First", turn.call_args.kwargs["prompt"])
            self.assertEqual(path.read_bytes(), broken)
            repaired = path.with_suffix(".tmp")
            repaired.write_text('{"terms":{"latency":"Other"}}')
            os.utime(repaired, ns=(stamp, stamp))
            repaired.replace(path)
            turn.return_value = ("第二版", {}, "fixture")
            self.assertEqual(self.engine.translate(text).translation, "第二版")
            self.assertIn("latency -> Other", turn.call_args.kwargs["prompt"])
            self.assertEqual(turn.call_count, 3)

    def test_protected_term_wins_in_provider_prompts(self):
        terms = {"Cache": "缓存", "latency": "延迟"}
        snap = self.engine.glossary.update(terms, ["CACHE"])
        source = "Cache latency is 250 ms at 1.5 GiB/s."
        expected = "Cache 延迟为 250 ms，速率为 1.5 GiB/s。"
        self.assertEqual(self.engine.translate("Cache", direction_override="en2zh").translation, "Cache")
        with patch.object(self.engine, "_run_turn") as turn:
            for gear in (1, 2):
                raw = expected if gear == 1 else "[1|A]\n" + expected
                turn.return_value = (raw, {}, "fixture")
                result = self.engine.translate(source, gear=gear)
                prompt = turn.call_args.kwargs["prompt"]
                self.assertIn(source, prompt)
                self.assertIn("Do not translate: CACHE", prompt)
                self.assertIn("latency -> 延迟", prompt)
                self.assertNotIn("Cache -> 缓存", prompt)
                self.assertEqual(result.translation, expected)
            self.assertNotIn("Cache -> 缓存", snap.format_summary())
            self.assertNotIn("Cache -> 缓存", snap.format_hint_for_text("Other text"))
            self.assertEqual(snap.terms, terms)
            self.engine.glossary.update(terms, [])
            turn.return_value = ("缓存延迟为 250 ms，速率为 1.5 GiB/s。", {}, "fixture")
            self.engine.translate(source)
            self.assertEqual(turn.call_count, 3)
            self.assertIn("Cache -> 缓存", turn.call_args.kwargs["prompt"])

    def test_literal_block_tokens_survive_stream_and_final(self):
        source = ("Literal `<<TC_CODE_BLOCK_0>>` and <<TC_CODE_BLOCK_0_0>>\n"
                  "~~~text\n<<TC_CODE_BLOCK_1>>\n~~~\n~~~text\nsecond\n~~~")
        from translatecraft.prompts import protect_code_fences, restore_code_fences
        protected, blocks = protect_code_fences(source)
        self.assertEqual(restore_code_fences(protected, blocks), source)
        self.assertNotIn("second", protected)

        def echo(*, prompt, on_delta, **kwargs):
            self.assertIn(protected, prompt)
            on_delta(protected)
            return protected, {}, "fixture"

        stream = []
        with patch.object(self.engine, "_run_turn", side_effect=echo):
            result = self.engine.translate(source, on_delta=stream.append)
        self.assertEqual(stream[-1], source)
        self.assertEqual(result.translation, source)
        self.assertEqual(self.engine.history()[0]["translation"], source)

    def test_batch_ambiguous_indices_do_not_publish_or_retry(self):
        items = [{"text": "First."}, {"text": "Second."}]
        for raw, valid in (("@@0@@ wrong\n@@0@@ duplicate\n@@1@@ second", ["second"]),
                           ("@@0@@ first\n@@7@@ wrong", ["first"]),
                           ("@@0@@ first\n@@-1@@ wrong", ["first"]),
                           ("<<<TC_ITEM_0>>>first<<<TC_END_0>>>\n<<<TC_ITEM_0>>>other<<<TC_END_0>>>", []),
                           ("<<<TC_ITEM_0>>>first<<<TC_ITEM_1>>>wrong<<<TC_END_0>>>", []),
                           ("@@0@@ first @@1@@ second", []),
                           ("@@0@@ first\nuntagged second", [])):
            with self.subTest(raw=raw):
                def provider(**kwargs):
                    kwargs["on_delta"](raw)
                    return raw, {}, "fixture"

                emitted, previews = [], []
                with patch.object(self.engine, "_run_turn", side_effect=provider) as turn:
                    with self.assertRaises(WorkerStreamError):
                        self.engine.translate_batch(items, bypass_cache=True, record_history=True,
                                                    on_item=emitted.append, on_partial=previews.append)
                    turn.assert_called_once()
                self.assertEqual([r["translation"] for r in emitted], valid)
                self.assertTrue(all(p["text"] in valid for p in previews))
                self.assertTrue(all(r["translation"] in ("first", "second") for r in self.engine.history()))

    def test_batch_clean_missing_index_recovers_only_missing_source(self):
        items = [{"text": "First."}, {"text": "Second."}, {"text": "Third."}]
        with patch.object(self.engine, "_run_turn", side_effect=[
            ("@@2@@ third\n@@0@@ first", {}, "fixture"), ("second", {}, "fixture")
        ]) as turn:
            result = self.engine.translate_batch(items)
            self.assertEqual([r["translation"] for r in result], ["first", "second", "third"])
            self.assertEqual(turn.call_count, 2)
            self.assertIn("Second.", turn.call_args.kwargs["prompt"])

    def test_batch_fences_shared_with_manual(self):
        code = "~~~sh\necho hello\n~~~"
        source = "Run this:\n" + code
        items = [{"text": source}]
        emitted = []
        with patch.object(self.engine, "_run_turn") as turn:
            turn.return_value = ("缺少代码", {}, "fixture")
            with self.assertRaisesRegex(WorkerStreamError, "代码块"):
                self.engine.translate_batch(items, record_history=True, on_item=emitted.append)
            self.assertFalse(emitted)
            self.assertFalse(self.engine.history())
            self.assertNotIn(code, turn.call_args.kwargs["prompt"])

            def provider(*, prompt, on_delta, **kwargs):
                if "Run this:" in prompt:
                    self.assertNotIn(code, prompt)
                    raw = "执行：\n<<TC_CODE_BLOCK_0>>"
                    on_delta(raw)
                    return raw, {}, "fixture"
                return "@@0@@ 前\n@@1@@ 后", {}, "fixture"

            turn.side_effect = provider
            previews = []
            mixed = [{"text": "Before."}, *items, *items, {"text": "After."}]
            results = self.engine.translate_batch(mixed, on_partial=previews.append, record_history=True)
            good = "执行：\n" + code
            self.assertEqual([r["translation"] for r in results], ["前", good, good, "后"])
            self.assertEqual([p["text"] for p in previews], [good, good])
            self.assertEqual(turn.call_count, 3)
            turn.side_effect = None
            before = self.engine.history()
            with self.assertRaisesRegex(WorkerStreamError, "代码块"):
                self.engine.translate_batch(items, bypass_cache=True, record_history=True)
            self.assertEqual(self.engine.history(), before)
            self.engine.cache.clear()
            hit = self.engine.translate(source)
            self.assertTrue(hit.cached and hit.is_markdown)
            self.assertEqual(hit.translation, good)
            self.assertTrue(self.engine.translate_batch(items)[0]["cached"])
            self.assertEqual(turn.call_count, 4)

    def test_damaged_fence_cache_is_a_miss(self):
        source = "Run this:\n~~~sh\necho hello\n~~~"
        for mode in ("batch", "manual", "refine"):
            gear = 2 if mode == "refine" else 1
            fp = self.engine._cache_snapshot(gear).fingerprint
            old = TranslationResult(source, "en2zh", gear, "legacy", "bad", "bad")
            if gear == 2:
                old = TranslationResult(source, "en2zh", gear, "legacy", source, source,
                                        variants=({"text": source}, {"text": "missing"}))
            self.engine.store.put_cached(fp, old)
            self.engine.cache.put(fp, old)
            with patch.object(self.engine, "_run_turn", return_value=("执行：\n<<TC_CODE_BLOCK_0>>", {}, "new")) as turn:
                if mode == "batch":
                    result = self.engine.translate_batch([{"text": source}])[0]["translation"]
                else:
                    result = self.engine.translate(source, gear=gear).translation
                self.assertEqual(result, "执行：\n~~~sh\necho hello\n~~~")
                turn.assert_called_once()

    def test_code_blocks_required_in_order_in_every_translation(self):
        source = "Example:\n~~~yaml\nkey: value\n~~~\nThen:\n```sh\necho done\n```"
        first, second = ("<<TC_CODE_BLOCK_0>>", "<<TC_CODE_BLOCK_1>>")
        valid = f"示例：\n`{first}`\n然后：\n{second}"
        expected = source.replace("Example:", "示例：").replace("Then:", "然后：")
        with patch.object(self.engine, "_run_turn") as turn:
            for gear in (1, 2):
                def output(body):
                    return body if gear == 1 else f"[1|A]\n{valid}\n[2|B]\n{body}\n[3|C]\n{valid}"

                for tokens in ((first,), (first, first, second), (second, first),
                               (first, second, "<<TC_CODE_BLOCK_2>>"),
                               (first, "inline " + second), (first, second, "extra " + first)):
                    with self.subTest(gear=gear, tokens=tokens):
                        turn.return_value = (output("示例：\n" + "\n".join(tokens)), {}, "fixture")
                        before = self.engine.history()
                        with self.assertRaisesRegex(WorkerStreamError, "代码块"):
                            self.engine.translate(source, gear=gear)
                        self.assertEqual(self.engine.history(), before)
                        self.assertIsNone(self.engine.store._conn.execute(
                            "SELECT 1 FROM translation_cache WHERE gear=?", (gear,)).fetchone())
                turn.return_value = (output(valid), {}, "fixture")
                result = self.engine.translate(source, gear=gear)
                self.assertEqual(result.translation, expected)
                if gear == 2:
                    self.assertEqual([v["text"] for v in result.variants], [expected] * 3)
                turn.return_value = (output("缺失"), {}, "fixture")
                with self.assertRaises(WorkerStreamError):
                    self.engine.translate(source, gear=gear, bypass_cache=True)
                self.engine.cache.clear()
                self.assertEqual(self.engine.translate(source, gear=gear).translation, expected)

    def test_malformed_polish_cannot_replace_valid_versions(self):
        text = "Polish this."
        with patch.object(self.engine, "_run_turn") as turn:
            turn.return_value = ("[1|First]\nA\n[2|Second]\nB\n[3|Third]\nC", {}, "fixture")
            valid = self.engine.translate(text, gear=2)
            for raw in ("", "[Note|Summary]\nOnly a note", "[1|First]\n[2|Second]\nB",
                        "[1|First]\nA\n[1|Duplicate]\nB"):
                with self.subTest(raw=raw):
                    turn.return_value = (raw, {}, "fixture")
                    with self.assertRaisesRegex(WorkerStreamError, "精修"):
                        self.engine.translate(text, gear=2, bypass_cache=True)
                    self.engine.cache.clear()
                    self.assertEqual(self.engine.translate(text, gear=2).variants, valid.variants)
                    self.assertEqual(self.engine.history()[0]["translation"], "A")

    def test_newer_forced_translation_survives_late_results(self):
        for older in ("shared", "forced", "batch"):
            with self.subTest(older=older):
                text = f"Example {older}."
                started, release = Event(), Event()

                def provider(**kwargs):
                    if not started.is_set():
                        started.set()
                        self.assertTrue(release.wait(4))
                        return "old", {}, "fixture"
                    return "fresh", {}, "fixture"

                with patch.object(self.engine, "_run_turn", side_effect=provider) as turn:
                    if older == "batch":
                        first = self.pool.submit(self.engine.translate_batch, [{"text": text}], record_history=True)
                    else:
                        first = self.pool.submit(self.engine.translate, text, bypass_cache=older == "forced")
                    try:
                        self.assertTrue(started.wait(2))
                        self.assertEqual(self.engine.translate(text, bypass_cache=True).translation, "fresh")
                    finally:
                        release.set()
                    first.result(2)
                    self.assertEqual(self.engine.history(query=text)[0]["translation"], "fresh")
                    self.assertEqual(self.engine.translate(text).translation, "fresh")
                    self.engine.cache.clear()
                    self.assertEqual(self.engine.translate(text).translation, "fresh")
                    self.assertEqual(turn.call_count, 2)

    def test_failed_force_does_not_supersede_valid_pending_translation(self):
        def provider(**kwargs):
            if self.started.is_set():
                raise WorkerStreamError("fixture failure")
            self.started.set()
            self.assertTrue(self.release.wait(4))
            return "valid", {}, "fixture"

        with patch.object(self.engine, "_run_turn", side_effect=provider):
            first = self.start_blocked()
            try:
                with self.assertRaises(WorkerStreamError):
                    self.engine.translate("blocked", bypass_cache=True)
            finally:
                self.release.set()
            self.assertEqual(first.result(2).translation, "valid")
            self.assertTrue(self.engine.translate("blocked").cached)

    def test_separate_engine_sees_forced_refresh(self):
        other = TranslationEngine(self.config)
        self.addCleanup(other.close)
        with patch.object(other, "_run_turn", return_value=("fresh", {}, "fixture")):
            with patch.object(self.engine, "_run_turn", return_value=("old", {}, "fixture")):
                self.engine.translate("Warm cache.")
                other.translate("Warm cache.", bypass_cache=True)
                self.assertEqual(self.engine.translate("Warm cache.").translation, "fresh")

    def test_late_provider_cannot_replace_another_instances_forced_result(self):
        other = TranslationEngine(self.config)
        self.addCleanup(other.close)
        for forced in (False, True):
            with self.subTest(forced=forced):
                text = f"Shared file {forced}."
                started, release = Event(), Event()

                def slow(**kwargs):
                    started.set()
                    self.assertTrue(release.wait(5))
                    return "late", {}, "fixture"

                with patch.object(self.engine, "_run_turn", side_effect=slow), \
                        patch.object(other, "_run_turn", return_value=("fresh", {}, "fixture")):
                    first = self.pool.submit(self.engine.translate, text, bypass_cache=forced)
                    try:
                        self.assertTrue(started.wait(2))
                        other.translate(text, bypass_cache=True)
                    finally:
                        release.set()
                    self.assertEqual(first.result(2).translation, "late")
                    self.assertEqual(self.engine.history(query=text)[0]["translation"], "fresh")
                    self.assertEqual(self.engine.translate(text).translation, "fresh")
