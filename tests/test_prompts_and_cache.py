"""Unit tests for direction detection, prompt parsers, hot glossary, LRU cache, and Win32 structs."""

from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
try:
    import winreg
except ImportError:
    winreg = None  # type: ignore[assignment]

from translatecraft.cache import TranslationCache, TranslationResult
from translatecraft.config import HotReloadGlossary
from translatecraft.storage import TranslationStore
from translatecraft.prompts import (
    detect_direction,
    is_markdown_text,
    is_short_concept,
    parse_gear1_output,
    parse_gear2_output,
    protect_code_fences,
    restore_code_fences,
    strip_spurious_markdown_fence,
)
from translatecraft.win32_integration import (
    MF_CHECKED,
    MF_STRING,
    MOD_ALT,
    MOD_NOREPEAT,
    MOD_SHIFT,
    STARTUP_APPROVED_SUBKEY,
    SystemTrayIcon,
    build_startup_command,
    create_project_shortcut,
    is_launch_at_startup_enabled,
    parse_hotkey,
    set_launch_at_startup,
    verify_win32_structs,
)


class PromptsAndCacheTests(unittest.TestCase):
    def test_detect_direction(self) -> None:
        self.assertEqual(detect_direction("Zero-copy deserialization reduces GC pressure."), "en2zh")
        self.assertEqual(detect_direction("这个接口存在并发竞态条件"), "zh2en")
        self.assertEqual(
            detect_direction("建议对 `sessionToken` 和 `maxRetries` 加幂等锁"),
            "zh2en",
        )
        # Mixed Chinese with tech acronyms, CLI flags, camelCase/snake_case -> zh2en
        self.assertEqual(detect_direction("修复 HTTP API 的 sessionToken 竞态 bug"), "zh2en")
        self.assertEqual(detect_direction("API 超时"), "zh2en")
        self.assertEqual(detect_direction("通过 --output-format 控制 JSON 输出"), "zh2en")
        self.assertEqual(detect_direction("这个 PR 修复了 memory leak，顺便把 latency 降到了 50ms"), "zh2en")

        # Predominantly English with incidental Chinese notes/terms -> en2zh (previously misclassified!)
        self.assertEqual(
            detect_direction("Zero-copy deserialization reduces GC pressure on the hot path (参考文档)."),
            "en2zh",
        )
        self.assertEqual(detect_direction("What does 幂等 mean in distributed systems?"), "en2zh")
        self.assertEqual(detect_direction("Click 确认 to continue deploying the service."), "en2zh")

        fenced = "请解释下面代码:\n```python\ndef handle_request_timeout(ctx, timeout_ms):\n    return ctx.cancel()\n```"
        self.assertEqual(detect_direction(fenced), "zh2en")
        self.assertEqual(detect_direction("hello world", override="zh2en"), "zh2en")

    def test_is_short_concept(self) -> None:
        self.assertTrue(is_short_concept("并发幂等锁", "zh2en"))
        self.assertFalse(is_short_concept("并发幂等锁", "en2zh"))
        self.assertFalse(is_short_concept("这个接口存在并发竞态条件，请加锁。", "zh2en"))
        self.assertFalse(is_short_concept("这是一个超过十五个字符的比较长的中文技术短语描述", "zh2en"))

    def test_parse_gear1_output(self) -> None:
        text, naming = parse_gear1_output(
            "Concurrent idempotent lock\nNAMING: concurrentIdempotentLock | concurrent_idempotent_lock | ConcurrentIdempotentLock"
        )
        self.assertEqual(text, "Concurrent idempotent lock")
        self.assertEqual(
            naming,
            ["concurrentIdempotentLock", "concurrent_idempotent_lock", "ConcurrentIdempotentLock"],
        )

    def test_naming_inside_code_is_not_a_suggestion(self):
        for marker in ("````", "~~~~"):
            code = f"{marker}yaml\n{marker[:3]}\n  NAMING: retry_policy | fallback\n{marker}"
            self.assertEqual(parse_gear1_output(code + "\nNAMING: realName"), (code, ["realName"]))

    def test_parse_gear2_streaming_and_final(self) -> None:
        partial = "[1|Tech / PR 技术精炼]\nStabilize the foundation first"
        parsed_partial = parse_gear2_output(partial)
        self.assertEqual(len(parsed_partial["variants"]), 1)
        self.assertEqual(parsed_partial["variants"][0]["label"], "Tech / PR 技术精炼")

        full = (
            "[1|Tech / PR 技术精炼]\nSolidify the platform foundation before expanding scope.\n\n"
            "[2|Polite 礼貌协作]\nLet's stabilize the foundation first before adding new features.\n\n"
            "[3|Native 地道口语]\nLet's nail the core foundation first, then scale up.\n\n"
            "[Note|措辞点拨]\n“底座”结合上下文译为 platform foundation，比单纯的 base 更贴合架构语境。"
        )
        parsed = parse_gear2_output(full)
        self.assertEqual(len(parsed["variants"]), 3)
        self.assertIn("platform foundation", parsed["note"])

    def test_cache_and_glossary_invalidation(self) -> None:
        cache = TranslationCache(max_size=2)
        r1 = TranslationResult(
            source_text="底座",
            direction="zh2en",
            gear=1,
            model="m1",
            raw_output="platform foundation",
            translation="platform foundation",
            duration_ms=1500,
        )
        cache.put("fp1", r1)
        hit = cache.get("底座", 1, "zh2en", "fp1")
        self.assertIsNotNone(hit)
        assert hit is not None
        self.assertTrue(hit.cached)
        self.assertEqual(hit.duration_ms, 0)
        self.assertIsNone(cache.get("底座", 1, "zh2en", "fp2"))

    def test_hot_reload_glossary(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc_gls_") as tmp:
            path = Path(tmp) / "glossary.json"
            path.write_text(json.dumps({"terms": {"底座": "base"}}, ensure_ascii=False), encoding="utf-8")
            loader = HotReloadGlossary(path)
            s1 = loader.snapshot()
            self.assertEqual(s1.terms["底座"], "base")

            time.sleep(0.02)
            path.write_text(
                json.dumps({"terms": {"底座": "platform foundation"}}, ensure_ascii=False),
                encoding="utf-8",
            )
            s2 = loader.snapshot()
            self.assertEqual(s2.terms["底座"], "platform foundation")
            self.assertNotEqual(s1.fingerprint, s2.fingerprint)

    def test_win32_structs_and_hotkeys(self) -> None:
        sizes = verify_win32_structs()
        if ctypes.sizeof(ctypes.c_void_p) == 8:
            self.assertEqual(sizes["INPUT"], 40)

        self.assertEqual(parse_hotkey("Alt+Q"), (MOD_ALT | MOD_NOREPEAT, ord("Q")))
        self.assertEqual(parse_hotkey("Alt+Shift+Q"), (MOD_ALT | MOD_SHIFT | MOD_NOREPEAT, ord("Q")))

    def test_markdown_detection_and_short_concept_exclusion(self) -> None:
        self.assertFalse(is_markdown_text("这是一个普通的中文句子。"))
        self.assertTrue(is_markdown_text("## 架构概览"))
        self.assertTrue(is_markdown_text("- [x] 完成接口设计"))
        self.assertTrue(is_markdown_text("| 字段 | 说明 |\n| --- | --- |\n| id | 主键 |"))
        self.assertTrue(is_markdown_text("请查阅 [文档](https://example.com/docs)"))
        self.assertTrue(is_markdown_text("使用 **幂等锁** 保护"))

        # Short Markdown headings/lists must not be misclassified as variable naming concepts
        self.assertFalse(is_short_concept("# 并发锁", "zh2en"))
        self.assertFalse(is_short_concept("- 幂等重试", "zh2en"))
        self.assertFalse(is_short_concept("**竞态条件**", "zh2en"))

    def test_detect_direction_ignores_frontmatter_and_md_urls(self) -> None:
        md = (
            "---\n"
            "title: architecture-guide\n"
            "slug: distributed-locking-patterns\n"
            "---\n\n"
            "请参考 [设计文档](https://example.com/very/long/english/documentation/path/for/testing)"
        )
        self.assertEqual(detect_direction(md), "zh2en")

    def test_protect_and_restore_code_fences(self) -> None:
        doc = (
            "## 示例\n\n"
            "下面的正则包含反斜杠：\n\n"
            "```python\n"
            "pattern = r'\\1\\n'\n"
            "print(pattern)\n"
            "```\n\n"
            "请保留上述代码。"
        )
        protected, blocks = protect_code_fences(doc)
        self.assertEqual(len(blocks), 1)
        self.assertIn("<<TC_CODE_BLOCK_0>>", protected)
        self.assertNotIn("pattern = r", protected)

        # Even if model wraps sentinel in backticks, restore must recover verbatim backslashes
        fake_llm = "## Example\n\nThe regex contains backslashes:\n\n`<<TC_CODE_BLOCK_0>>`\n\nKeep the code."
        restored = restore_code_fences(fake_llm, blocks)
        self.assertIn("pattern = r'\\1\\n'", restored)
        self.assertNotIn("<<TC_CODE_BLOCK_0>>", restored)

        # Standalone code-only snippet should NOT be shielded so comments can be translated
        code_only = "```python\n# 初始化锁\nx = 1\n```"
        p_only, b_only = protect_code_fences(code_only)
        self.assertEqual(b_only, [])
        self.assertEqual(p_only, code_only)

    def test_strip_spurious_markdown_fence(self) -> None:
        src = "## 标题\n\n- 列表项"
        wrapped = "```markdown\n## Title\n\n- List item\n```"
        self.assertEqual(strip_spurious_markdown_fence(src, wrapped), "## Title\n\n- List item")
        # Must NOT strip if source itself started with a fence
        self.assertEqual(strip_spurious_markdown_fence("```python\nx=1\n```", "```python\nx=1\n```"), "```python\nx=1\n```")

    def test_parse_gear2_ignores_headers_inside_code_fences(self) -> None:
        raw = (
            "[1|Tech / PR 技术精炼]\n"
            "Keep sample:\n"
            "```txt\n"
            "[2|Fake Header Inside Code]\n"
            "```\n\n"
            "[2|Polite 礼貌协作]\n"
            "Second variant.\n\n"
            "[3|Native 地道口语]\n"
            "Third variant.\n\n"
            "[Note|措辞点拨]\n"
            "保留代码块。"
        )
        parsed = parse_gear2_output(raw)
        self.assertEqual(len(parsed["variants"]), 3)
        self.assertIn("[2|Fake Header Inside Code]", parsed["variants"][0]["text"])
        self.assertEqual(parsed["variants"][1]["text"], "Second variant.")

    def test_sqlite_translation_store_persistence_search_and_stars(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc_db_") as tmp:
            db_file = Path(tmp) / "translatecraft.db"
            store = TranslationStore(db_file)
            r1 = TranslationResult(
                source_text="先把底座跑稳",
                direction="zh2en",
                gear=1,
                model="gemini-4-hydrogen-low",
                raw_output="Stabilize the platform foundation first.",
                translation="Stabilize the platform foundation first.",
                duration_ms=920,
            )
            r2 = TranslationResult(
                source_text="并发幂等锁",
                direction="zh2en",
                gear=1,
                model="gemini-4-hydrogen-low",
                raw_output="Concurrent idempotent lock",
                translation="Concurrent idempotent lock",
                naming_suggestions=("idempotentLock", "idempotent_lock"),
                duration_ms=640,
            )
            store.put_cached("fp_a", r1)
            rec1_id = store.record(r1)
            rec2_id = store.record(r2)
            self.assertTrue(store.set_starred(rec1_id, True))
            store.close()

            # Reopen SQLite store to verify cross-restart cache hit and starred preservation
            reopened = TranslationStore(db_file)
            try:
                hit = reopened.get_cached("先把底座跑稳", 1, "zh2en", "fp_a")
                self.assertIsNotNone(hit)
                assert hit is not None
                self.assertTrue(hit.cached)
                self.assertEqual(hit.duration_ms, 0)
                self.assertIsNone(reopened.get_cached("先把底座跑稳", 1, "zh2en", "fp_b"))

                # Re-recording an already starred item must preserve starred=True
                updated_r1 = TranslationResult(
                    source_text="先把底座跑稳",
                    direction="zh2en",
                    gear=1,
                    model="gemini-4-hydrogen-low",
                    raw_output="Solidify the platform foundation first.",
                    translation="Solidify the platform foundation first.",
                    duration_ms=810,
                )
                reopened.record(updated_r1)
                starred_items = reopened.list_records(starred_only=True)
                self.assertEqual(len(starred_items), 1)
                self.assertEqual(starred_items[0]["translation"], "Solidify the platform foundation first.")

                # Substring search across source_text and translation
                found = reopened.list_records(query="idempotent")
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0]["id"], rec2_id)

                # Clearing unstarred records must keep starred favorites intact
                removed = reopened.clear_records(keep_starred=True)
                self.assertEqual(removed, 1)
                remaining = reopened.list_records()
                self.assertEqual(len(remaining), 1)
                self.assertEqual(remaining[0]["id"], rec1_id)

                # Single record deletion works even on starred records
                self.assertTrue(reopened.delete_record(rec1_id))
                self.assertEqual(reopened.list_records(), [])
            finally:
                reopened.close()

    def test_launch_at_startup_registry_and_checkable_tray_entries(self) -> None:
        with tempfile.TemporaryDirectory(prefix="tc_startup_") as tmp:
            root = Path(tmp)
            # Without .venv\Scripts\translatecraft-gui.exe -> falls back to pythonw/python -m translatecraft
            cmd_py = build_startup_command(root)
            self.assertIn("-m translatecraft", cmd_py)

            # With .venv\Scripts\translatecraft-gui.exe -> uses native GUI-subsystem exe directly
            gui_exe = root / ".venv" / "Scripts" / "translatecraft-gui.exe"
            gui_exe.parent.mkdir(parents=True, exist_ok=True)
            gui_exe.write_bytes(b"MZ")
            cmd_gui = build_startup_command(root)
            self.assertEqual(cmd_gui, f'"{gui_exe.resolve()}"')

            # create_project_shortcut generates a valid TranslateCraft.lnk pointing to translatecraft-gui.exe
            if os.name == "nt":
                lnk_path = create_project_shortcut(root, icon_path=root / "tc_test.ico")
                self.assertEqual(lnk_path.name, "TranslateCraft.lnk")
                self.assertTrue(lnk_path.is_file())
                self.assertGreater(lnk_path.stat().st_size, 0)

            if winreg is not None:
                test_val = f"TranslateCraft_UnitTest_{os.getpid()}"
                try:
                    set_launch_at_startup(False, value_name=test_val)
                    self.assertFalse(is_launch_at_startup_enabled(value_name=test_val))

                    self.assertTrue(set_launch_at_startup(True, app_root=root, value_name=test_val))
                    self.assertTrue(is_launch_at_startup_enabled(value_name=test_val))

                    # Simulate Task Manager disabling startup via StartupApproved\Run (leading byte 0x03)
                    with winreg.CreateKeyEx(
                        winreg.HKEY_CURRENT_USER, STARTUP_APPROVED_SUBKEY, 0, winreg.KEY_SET_VALUE
                    ) as key:
                        winreg.SetValueEx(key, test_val, 0, winreg.REG_BINARY, bytes([0x03]) + bytes(11))
                    self.assertFalse(is_launch_at_startup_enabled(value_name=test_val))

                    # Re-enabling clears stale Task Manager override
                    self.assertTrue(set_launch_at_startup(True, app_root=root, value_name=test_val))
                    self.assertTrue(is_launch_at_startup_enabled(value_name=test_val))

                    self.assertFalse(set_launch_at_startup(False, value_name=test_val))
                    self.assertFalse(is_launch_at_startup_enabled(value_name=test_val))
                finally:
                    set_launch_at_startup(False, value_name=test_val)

        # Verify SystemTrayIcon resolves plain, checkable, dynamic, and error-safe entries
        noop = lambda: None
        self.assertIsNone(SystemTrayIcon._resolve_menu_entry(None))
        label_plain, _, flags_plain = SystemTrayIcon._resolve_menu_entry(("普通项", noop))  # type: ignore[misc]
        self.assertEqual(label_plain, "普通项")
        self.assertEqual(flags_plain, MF_STRING)

        state = {"checked": True}
        _, _, flags_on = SystemTrayIcon._resolve_menu_entry(("开机自启", noop, lambda: state["checked"]))  # type: ignore[misc]
        self.assertTrue(bool(flags_on & MF_CHECKED))
        state["checked"] = False
        _, _, flags_off = SystemTrayIcon._resolve_menu_entry(("开机自启", noop, lambda: state["checked"]))  # type: ignore[misc]
        self.assertFalse(bool(flags_off & MF_CHECKED))

        def _boom() -> bool:
            raise RuntimeError("boom")

        _, _, flags_err = SystemTrayIcon._resolve_menu_entry(("容错项", noop, _boom))  # type: ignore[misc]
        self.assertFalse(bool(flags_err & MF_CHECKED))


if __name__ == "__main__":
    unittest.main()
