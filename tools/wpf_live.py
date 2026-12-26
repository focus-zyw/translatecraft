"""Interactive, opt-in live Codex and Win32 hotkey test with a separate Tk editor."""
import ctypes
from pathlib import Path
import subprocess
import tempfile
import time
import tkinter as tk

from translatecraft.config import AppConfig
from translatecraft.win32_integration import (
    _key_event, _send_key_sequence, get_clipboard_text_win32, parse_hotkey,
)


def main():
    cfg = AppConfig.load(db_path=False)
    exe = Path("desktop/bin/Debug/net10.0-windows/TranslateCraft.exe").resolve()
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder)
        root = tk.Tk()
        root.title("TranslateCraft · 划词联调")
        editor = tk.Text(root, width=64, height=5)
        editor.pack()
        editor.insert("1.0", "The river flows quietly through the valley.")
        editor.tag_add("sel", "1.0", "end-1c")
        root.update()
        process = subprocess.Popen([exe, "--live"], cwd=path)

        def wait_for(name, timeout):
            end = time.monotonic() + timeout
            while not (path / name).exists():
                root.update()
                if process.poll() is not None or time.monotonic() >= end:
                    failure = path / "failure.txt"
                    raise RuntimeError(failure.read_text(encoding="utf8") if failure.exists() else name)
                time.sleep(.02)
            return (path / name).read_text(encoding="utf8")

        def trigger(spec):
            root.lift()
            editor.focus_force()
            root.update()
            mods, key = parse_hotkey(spec)
            keys = [vk for flag, vk in [(1, 18), (2, 17), (4, 16), (8, 91)] if mods & flag] + [key]
            if ctypes.windll.user32.GetForegroundWindow() != root.winfo_id() and not root.focus_displayof():
                raise RuntimeError("Test editor lost focus")
            _send_key_sequence([_key_event(v) for v in keys] +
                               [_key_event(v, key_up=True) for v in reversed(keys)])

        try:
            status = wait_for("ready.txt", 15)
            if "已连接" not in status:
                raise RuntimeError(status)
            before = get_clipboard_text_win32()
            trigger(cfg.hotkey_selection)
            print(wait_for("result.txt", 75))
            if before != get_clipboard_text_win32():
                raise RuntimeError("Clipboard text changed")
            trigger(cfg.hotkey_input)
            print("Input HUD", wait_for("input.txt", 8))
            assert process.wait(timeout=12) == 0
        finally:
            root.destroy()
            if process.poll() is None:
                process.terminate()


if __name__ == "__main__":
    main()
