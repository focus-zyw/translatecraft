"""Private stdio bridge for native desktop events. No HTTP clipboard endpoint."""
import json
import sqlite3
from pathlib import Path
import sys
import threading

from .config import AppConfig
from . import practice
from .desktop_speech import DesktopSpeech
from .engine import TranslationEngine
from .speech_config import load_rate
from .web_server import WorkbenchServer
from .win32_integration import (
    GlobalHotkeyListener, SingleInstanceGuard, SystemTrayIcon,
    capture_selected_text_detailed, enable_dpi_awareness, get_cursor_pos,
    get_foreground_window_hwnd, parse_hotkey,
)


def start_practice(speech, command, emit):
    source, target, lang = command["source"], command["target"], command["lang"]
    key = practice.material_id(lang, source, target)
    options = command["options"]
    if not source or not target and options["order"] != "source":
        raise ValueError("请先输入原文并翻译，或选择只听原文")
    previous = practice.exchange({"key": key, "prefs": options})["progress"]
    order, rounds = options["order"], options["rounds"]
    offset = 0
    if command["resume"]:
        if (not previous or previous["order"] != order or previous["rounds"] != rounds
                or not 0 < previous["done"] < practice.total(order, rounds)):
            raise ValueError("本篇没有相同设置下的未完成训练")
        offset = previous["done"]

    def checkpoint(done):
        try:
            practice.exchange({"key": key, "progress": dict(order=order, rounds=rounds, done=done)})
        except (sqlite3.Error, OSError, ValueError):
            emit("status", text="训练进度未能保存")

    speech.stop()
    checkpoint(offset)
    speech.practice(source, target, lang, command["provider"], load_rate() or 1,
                    offset=offset, checkpoint=checkpoint, **options)


def main():
    pipe = sys.stdout
    sys.stdout = sys.stderr
    lock = threading.Lock()

    def emit(event, **data):
        with lock:
            print(json.dumps(dict(event=event, **data)), file=pipe, flush=True)

    guard = SingleInstanceGuard()
    if not guard.acquire():
        emit("error", text="TranslateCraft 已在运行，请先从系统托盘退出旧实例。")
        return
    enable_dpi_awareness()
    live = sys.argv[1:] == ["--live-test"]
    cfg = AppConfig.load(db_path=False if live else True)
    if live:
        cfg.web_port = 0
        cfg.auto_copy_gear1 = False
    icon = Path.home() / ".translatecraft" / "translatecraft.ico"
    engine = TranslationEngine(cfg)
    server = WorkbenchServer(cfg, engine, icon_path=icon,
                             on_selection=lambda text: emit("handoff", text=text))
    capture_lock = threading.Lock()

    def selection():
        hwnd, cursor = get_foreground_window_hwnd(), get_cursor_pos()

        def capture():
            if not capture_lock.acquire(blocking=False):
                return
            try:
                result = capture_selected_text_detailed(
                    trigger_vk=parse_hotkey(cfg.hotkey_selection)[1],
                    target_hwnd=hwnd, cursor_pos=cursor, restore_clipboard=True)
                # Never auto-submit residual clipboard data.
                emit("selection", text=result.text if result.source != "clipboard" else "", source=result.source)
            except Exception as exc:
                emit("status", text=str(exc))
            finally:
                capture_lock.release()

        threading.Thread(target=capture, daemon=True).start()

    class Events:
        def put(self, item):
            token, message = item[1][:2]
            if token == speech.generation:
                emit("status", text=message)

    speech = DesktopSpeech(Events())

    def listener():
        return GlobalHotkeyListener({
            cfg.hotkey_selection: selection, cfg.hotkey_input: lambda: emit("input"),
        })

    hotkeys = listener()
    tray = SystemTrayIcon(
        tooltip="TranslateCraft · 山岚", icon_path=icon,
        menu_items=[("打开工作台", lambda: emit("show")),
                    ("输入互译", lambda: emit("input")), None, ("退出", lambda: emit("exit"))],
        on_double_click=lambda: emit("show"))
    try:
        url = server.start()
        tray.start()
        warnings = hotkeys.start()
        emit("ready", url=url, text=" / ".join(warnings) or
             f"已连接  ·  {cfg.hotkey_selection} 划词  ·  {cfg.hotkey_input} 输入",
             auto_copy=cfg.auto_copy_gear1)
        engine.start_background_warmup()
        for line in sys.stdin:
            command = json.loads(line)
            if command["action"] == "speak":
                speech.start(command["text"], command["lang"], command.get("provider", "local"), load_rate() or 1)
            elif command["action"] == "practice":
                try:
                    start_practice(speech, command, emit)
                except (ValueError, OSError, sqlite3.Error) as exc:
                    emit("status", text=str(exc))
            elif command["action"] == "skip":
                speech.skip_gap()
            elif command["action"] == "pause":
                speech.pause_gap()
            elif command["action"] == "stop":
                speech.stop()
            elif command["action"] == "reload":
                hotkeys.stop()
                hotkeys = listener()
                warnings = hotkeys.start()
                emit("settings", auto_copy=cfg.auto_copy_gear1,
                     text=" / ".join(warnings) or "设置已保存，快捷键已更新")
    finally:
        speech.stop()
        hotkeys.stop()
        tray.stop()
        server.stop()
        engine.close()
        guard.release()


if __name__ == "__main__":
    main()
