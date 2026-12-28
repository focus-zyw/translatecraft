"""CLI, Desktop Ghost HUD, and Web Workbench entrypoint for TranslateCraft."""

from __future__ import annotations

import argparse
import ctypes
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import tempfile
import time
import urllib.request

from .engine import TranslationEngine
from .config import AppConfig, ConfigError, GlossaryUnavailable, check_config
from .web_server import WORKBENCH_PROTOCOL, WorkbenchServer, open_workbench_window, workbench_ports

if os.name == "nt":
    from .hud_ui import GhostHudApp
    from .ui_kit import (
        BG_ELEVATED,
        BG_HOUSING,
        BG_SHEET,
        BORDER_CONTROL,
        INK_PRIMARY,
        INK_SECONDARY,
        INK_SUBTLE,
        SIGNAL_G1,
        SIGNAL_G1_INK,
        SIGNAL_G2,
        SIGNAL_G2_INK,
        contrast_ratio,
    )
    from .win32_integration import (
        GlobalHotkeyListener,
        SingleInstanceGuard,
        SystemTrayIcon,
        enable_dpi_awareness,
        generate_tray_icon_file,
        is_launch_at_startup_enabled,
        set_launch_at_startup,
        verify_win32_structs,
    )


def _open_file_in_shell(path: Path) -> None:
    if path.exists():
        os.startfile(str(path))  # type: ignore[attr-defined]


def _probe_running_workbench(port: int) -> int | None:
    for candidate in workbench_ports(port):
        connection = HTTPConnection("127.0.0.1", candidate, timeout=0.4)
        try:
            connection.request("GET", "/api/status")
            response = connection.getresponse()
            if response.status != 200:
                continue
            status = json.loads(response.read(65537))
            if (isinstance(status, dict) and status.get("protocol") == WORKBENCH_PROTOCOL
                    and status.get("port") == candidate
                    and (candidate == port or status.get("requested_port") == port)):
                return candidate
        except (OSError, HTTPException, ValueError, RecursionError):
            pass
        finally:
            connection.close()
    return None


def _translate_via_daemon(
    port: int,
    text: str,
    gear: int,
    direction: str,
    bypass_cache: bool = False,
) -> dict | None:
    """Delegate a CLI translation to the running local daemon to reuse its Warm Worker pool."""
    port = _probe_running_workbench(port)
    if not port:
        return None
    origin = f"http://127.0.0.1:{port}"
    payload = json.dumps(
        {
            "text": text,
            "gear": gear,
            "direction": direction,
            "bypass_cache": bypass_cache,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    connection = HTTPConnection("127.0.0.1", port, timeout=180)
    try:
        connection.request("POST", "/api/translate/stream", payload,
                           {"Content-Type": "application/json", "Origin": origin})
        with connection.getresponse() as resp:
            if resp.status != 200:
                raise RuntimeError(f"本机翻译请求失败 (HTTP {resp.status})")
            for raw_line in resp:
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                ev = json.loads(line)
                if ev.get("type") == "result":
                    return ev.get("result")
                if ev.get("type") == "error":
                    raise RuntimeError(str(ev.get("error") or "Daemon translation error"))
    finally:
        connection.close()
    raise RuntimeError("本机翻译响应中断，请确认结果后手动重试")


def _format_cli_output(gear: int, translation: str, naming: list[str], variants: list[dict], note: str) -> str:
    if gear == 1:
        rendered = translation
        if naming:
            rendered += "\nNAMING: " + " | ".join(naming)
        return rendered
    parts = [f"[{v['index']}|{v['label']}]\n{v['text']}" for v in variants]
    if note:
        parts.append(f"[Note]\n{note}")
    return "\n\n".join(parts)


def _run_cli_once(
    text: str,
    gear: int,
    direction: str,
    output_path: Path | None = None,
    bypass_cache: bool = False,
) -> int:
    config = AppConfig.load()
    daemon_res = _translate_via_daemon(
        config.web_port,
        text,
        gear=gear,
        direction=direction,
        bypass_cache=bypass_cache,
    )
    if daemon_res is not None:
        rendered = _format_cli_output(
            gear=gear,
            translation=str(daemon_res.get("translation", "")),
            naming=list(daemon_res.get("naming_suggestions") or []),
            variants=list(daemon_res.get("variants") or []),
            note=str(daemon_res.get("note", "")),
        )
    else:
        engine = TranslationEngine(config)
        try:
            res = engine.translate(
                text,
                gear=gear,
                direction_override=direction,
                bypass_cache=bypass_cache,
            )
            rendered = _format_cli_output(
                gear=gear,
                translation=res.translation,
                naming=list(res.naming_suggestions),
                variants=list(res.variants),
                note=res.note,
            )
        finally:
            engine.close()

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(rendered + "\n", encoding="utf-8")
        print(f"Saved translated Markdown to {output_path}")
    else:
        print(rendered)
    return 0


def _run_web_workbench() -> int:
    config = AppConfig.load()
    if port := _probe_running_workbench(config.web_port):
        url = f"http://127.0.0.1:{port}"
        print(f"TranslateCraft daemon already active — opening {url}")
        open_workbench_window(url)
        return 0

    engine = TranslationEngine(config)
    server = WorkbenchServer(config, engine)
    try:
        url = server.start()
        engine.start_background_warmup()
        print(f"TranslateCraft Web Workbench running at {url} (Press Ctrl+C to stop)")
        open_workbench_window(url)
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        return 0
    finally:
        server.stop()
        engine.close()


def _run_self_test() -> int:
    print("1/4 Checking 64-bit Win32 structs & WCAG 2.2 AA contrast...")
    sizes = verify_win32_structs()
    print("   Win32 sizes:", sizes)
    assert contrast_ratio(INK_PRIMARY, BG_SHEET) >= 4.5
    assert contrast_ratio(INK_SECONDARY, BG_SHEET) >= 4.5
    assert contrast_ratio(INK_SUBTLE, BG_ELEVATED) >= 4.5
    assert contrast_ratio(SIGNAL_G1_INK, SIGNAL_G1) >= 4.5
    assert contrast_ratio(SIGNAL_G2_INK, SIGNAL_G2) >= 4.5
    assert contrast_ratio(BORDER_CONTROL, BG_SHEET) >= 3.0
    print(f"   Contrast OK (subtle/elevated={contrast_ratio(INK_SUBTLE, BG_ELEVATED):.2f}:1, border={contrast_ratio(BORDER_CONTROL, BG_SHEET):.2f}:1)")

    print("2/4 Generating tray icon...")
    with tempfile.TemporaryDirectory(prefix="tc_selftest_") as tmpdir:
        icon_path = Path(tmpdir) / "tc.ico"
        generate_tray_icon_file(icon_path)
        assert icon_path.exists() and icon_path.stat().st_size > 0
        print(f"   Icon OK ({icon_path.stat().st_size} bytes)")

        print("3/4 Smoke-testing upgraded Ghost HUD + Tray + Hotkeys + Web Workbench (800ms)...")
        selftest_db = Path(tmpdir) / "selftest.db"
        config = AppConfig.load(db_path=selftest_db)
        enable_dpi_awareness()
        engine = TranslationEngine(config)
        web = WorkbenchServer(config, engine, port=0, icon_path=icon_path)
        hud = GhostHudApp(
            config=config,
            engine=engine,
            icon_path=icon_path,
            on_open_workbench=lambda: None,
        )
        tray = SystemTrayIcon(
            tooltip="TranslateCraft SelfTest",
            icon_path=icon_path,
            menu_items=[("Exit", hud.post_quit)],
        )
        hotkeys = GlobalHotkeyListener(
            {
                config.hotkey_selection: hud.post_selection_hotkey,
                config.hotkey_input: hud.post_input_hotkey,
            }
        )
        try:
            url = web.start()
            with urllib.request.urlopen(f"{url}/api/status", timeout=2.0) as resp:
                status_payload = json.loads(resp.read().decode("utf-8"))
                assert "gear1_model" in status_payload
            with urllib.request.urlopen(f"{url}/", timeout=2.0) as resp:
                html_doc = resp.read().decode("utf-8")
                assert "TranslateCraft" in html_doc
                assert "/static/markdown.js" in html_doc
            with urllib.request.urlopen(f"{url}/static/markdown.js", timeout=2.0) as resp:
                assert "TranslateCraftMarkdown" in resp.read().decode("utf-8")
            print(f"   Web Workbench HTTP OK ({url})")

            tray.start()
            reg_warnings = hotkeys.start()
            print("   Hotkey warnings:", reg_warnings or "None")
            hud.run(auto_exit_ms=800)
        finally:
            hotkeys.stop()
            tray.stop()
            web.stop()
            engine.close()
        print("   GUI + Tray + Hotkey + Web smoke test OK")

        print("4/4 Running real Codex CLI Gear 1, Gear 2 & SQLite persistence verification...")
        config2 = AppConfig.load(db_path=selftest_db)
        engine2 = TranslationEngine(config2)
        try:
            g1 = engine2.translate("这个接口存在并发竞态条件，建议对 `sessionToken` 加幂等锁。", gear=1)
            print(f"   Gear 1 ({g1.duration_ms}ms): {g1.translation}")
            assert "`sessionToken`" in g1.translation

            g1_short = engine2.translate("并发幂等锁", gear=1)
            print(f"   Gear 1 short ({g1_short.duration_ms}ms): {g1_short.translation} | naming={g1_short.naming_suggestions}")
            assert len(g1_short.naming_suggestions) >= 1

            g2 = engine2.translate("先把底座跑稳，再考虑扩展功能。", gear=2)
            print(f"   Gear 2 ({g2.duration_ms}ms): {len(g2.variants)} variants")
            assert len(g2.variants) >= 3
            assert len(engine2.history()) >= 3
        finally:
            engine2.close()

        # Verify persistent cross-restart SQLite cache hit (0ms)
        engine3 = TranslationEngine(AppConfig.load(db_path=selftest_db))
        try:
            persisted = engine3.translate("并发幂等锁", gear=1)
            assert persisted.cached and persisted.duration_ms == 0
            print("   SQLite cross-restart cache & history OK")
        finally:
            engine3.close()

    print("ALL SELF-TESTS PASSED")
    return 0


def _run_desktop_hud() -> int:
    config = AppConfig.load()
    guard = SingleInstanceGuard()
    if not guard.acquire():
        if port := _probe_running_workbench(config.web_port):
            open_workbench_window(f"http://127.0.0.1:{port}")
            return 0
        ctypes.windll.user32.MessageBoxW(
            None,
            f"TranslateCraft 已在系统托盘运行中。\n按 {config.hotkey_selection} 选中翻译，按 {config.hotkey_input} 打开输入框。",
            "TranslateCraft",
            0x40,
        )
        return 0

    enable_dpi_awareness()
    icon_path = Path.home() / ".translatecraft" / "translatecraft.ico"
    generate_tray_icon_file(icon_path)

    tray_ref: list[SystemTrayIcon] = []

    def _on_status(state: str, detail: str) -> None:
        hud.post_status(state, detail)
        if tray_ref:
            tray_ref[0].update_tooltip(f"TranslateCraft — {detail}")

    engine = TranslationEngine(config, on_status=_on_status)
    web_server = WorkbenchServer(config, engine, icon_path=icon_path)
    web_url = web_server.start()

    hud = GhostHudApp(
        config=config,
        engine=engine,
        icon_path=icon_path,
        on_open_workbench=lambda: open_workbench_window(web_url),
        on_open_materials=lambda: open_workbench_window(web_url + "/#materials"),
    )

    def _toggle_launch_at_startup() -> None:
        try:
            target = not is_launch_at_startup_enabled()
            set_launch_at_startup(target)
        except OSError as exc:
            hud.post_warning(f"开机自启设置失败：{exc}")

    menu_items = [
        (f"选中翻译 ({config.hotkey_selection})", hud.post_selection_hotkey),
        (f"输入互译 ({config.hotkey_input})", hud.post_input_hotkey),
        ("打开 Web 翻译工作台", lambda: open_workbench_window(web_url)),
        None,
        ("后台换血重预热", engine.rotate_gear1_now),
        ("编辑术语表 (glossary.json)", lambda: _open_file_in_shell(config.glossary_path)),
        ("编辑配置 (config.json)", lambda: _open_file_in_shell(config.config_path)),
        ("开机自启", _toggle_launch_at_startup, is_launch_at_startup_enabled),
        None,
        ("退出 TranslateCraft", hud.post_quit),
    ]
    tray = SystemTrayIcon(
        tooltip="TranslateCraft — 1档预热中...",
        icon_path=icon_path,
        menu_items=menu_items,
        on_double_click=hud.post_input_hotkey,
    )
    tray_ref.append(tray)

    hotkeys = GlobalHotkeyListener(
        {
            config.hotkey_selection: hud.post_selection_hotkey,
            config.hotkey_input: hud.post_input_hotkey,
        }
    )

    try:
        tray.start()
        warnings = hotkeys.start()
        engine.start_background_warmup()
        if warnings:
            hud.post_warning(" / ".join(warnings))
        hud.run()
    finally:
        hotkeys.stop()
        tray.stop()
        web_server.stop()
        engine.close()
        guard.release()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="translatecraft",
        description="TranslateCraft: 极速中英互译桌面悬浮小窗与 Web 工作台 (Powered by Codex CLI)",
    )
    parser.add_argument("text", nargs="*", help="直接传入要翻译的文本（优先复用本机运行中的常驻守护进程）")
    parser.add_argument("--once", metavar="TEXT", help="使用 1 档极速翻译单段文本或 Markdown 并退出")
    parser.add_argument("--polish", metavar="TEXT", help="使用 2 档高阶模型生成三版语气润色并退出")
    parser.add_argument("--file", metavar="PATH", help="读取本地 .md / .txt 文件并保留 Markdown 结构翻译")
    parser.add_argument("-o", "--output", metavar="PATH", help="配合命令行模式将译文保存至指定文件")
    parser.add_argument("--no-cache", action="store_true", help="跳过本地内存与 SQLite 缓存强制重新翻译")
    parser.add_argument(
        "--direction",
        choices=("auto", "zh2en", "en2zh"),
        default="auto",
        help="指定翻译方向（默认自动识别）",
    )
    parser.add_argument("--web", action="store_true", help="打开独立窗口模式的本地 Web 翻译工作台")
    parser.add_argument("--check-config", action="store_true", help="只检查配置文件格式，不启动服务")
    parser.add_argument("--self-test", action="store_true", help="运行完整自检（Win32/WCAG/GUI/Web/SQLite/真实 Codex CLI 联调）")

    args = parser.parse_args(argv)
    try:
        if args.check_config:
            print(check_config())
            return 0
        return _dispatch(args, parser)
    except (ConfigError, GlossaryUnavailable) as exc:
        parser.exit(2, f"配置错误：{exc}\n")


def _dispatch(args, parser) -> int:
    out_path = Path(args.output) if args.output else None
    if args.self_test and os.name != "nt":
        parser.error("--self-test 需要 Windows 桌面环境")
    if args.self_test:
        return _run_self_test()
    if args.web:
        return _run_web_workbench()
    if args.file:
        src_path = Path(args.file)
        if not src_path.is_file():
            parser.error(f"未找到文件：{src_path}")
        content = src_path.read_text(encoding="utf-8")
        return _run_cli_once(
            content,
            gear=1,
            direction=args.direction,
            output_path=out_path,
            bypass_cache=args.no_cache,
        )
    if args.once:
        return _run_cli_once(
            args.once,
            gear=1,
            direction=args.direction,
            output_path=out_path,
            bypass_cache=args.no_cache,
        )
    if args.polish:
        return _run_cli_once(
            args.polish,
            gear=2,
            direction=args.direction,
            output_path=out_path,
            bypass_cache=args.no_cache,
        )
    if args.text:
        joined = " ".join(args.text).strip()
        if joined:
            return _run_cli_once(
                joined,
                gear=1,
                direction=args.direction,
                output_path=out_path,
                bypass_cache=args.no_cache,
            )
    if os.name != "nt":
        parser.error("桌面悬浮窗需要 Windows，请使用 --web 打开本地工作台")
    return _run_desktop_hud()


if __name__ == "__main__":
    raise SystemExit(main())
