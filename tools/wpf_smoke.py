"""Offline WPF integration test. Run python -m tools.wpf_smoke from the repo."""
from pathlib import Path
import subprocess
import os
import tempfile

from translatecraft.config import AppConfig
from translatecraft import speech_config
from translatecraft.engine import TranslationEngine
from translatecraft.web_server import WorkbenchServer


class Offline(TranslationEngine):
    def _run_turn(self, *, gear, prompt, on_delta, **kwargs):
        if gear == 2:
            text = "[1|自然表达]\nWe'll deal with this later.\n[2|正式表达]\nWe will address this issue later.\n[3|地道口语]\nLet's circle back to this later."
        elif "Good design" in prompt:
            text = "好的设计，让复杂的事物变得简单。"
        else:
            text = "晨光越过山脊，山谷渐渐苏醒。河面上飘着一层薄雾，远山的轮廓也随之柔和起来。"
        on_delta(text[:5])
        return text, None, "Offline"


def main():
    subprocess.run(["dotnet", "build", "desktop", "--nologo"], check=True)
    out = Path("build/wpf-smoke").resolve()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        speech_config.RATE_FILE = root / "speech-rate.txt"
        config = AppConfig.load(root / "config.json", db_path=root / "temp.db")
        engine = Offline(config)
        server = WorkbenchServer(config, engine, port=0, icon_path=root / "icon.ico")
        try:
            exe = Path("desktop/bin/Debug/net10.0-windows/TranslateCraft.exe").resolve()
            result = subprocess.run([exe, "--smoke", server.start()], cwd=out,
                                    timeout=360 if "1" in (os.getenv("TC_TEST_HUMAN"),
                                                           os.getenv("TC_TEST_SHADOW_HUMAN")) else 120)
            if result.returncode:
                log = out / "smoke-error.log"
                if log.exists():
                    print(log.read_text(encoding="utf-8"))
                result.check_returncode()
        finally:
            server.stop()
            engine.close()


if __name__ == "__main__":
    main()
