"""Run one translation task in the official Antigravity CLI."""

import json
from pathlib import Path
import shutil
import subprocess
import time

from .codex_worker import WorkerStreamError, check_cancelled


def executable() -> str:
    found = shutil.which("agy")
    if found:
        return found
    for name in ("agy.exe", "agy"):
        path = Path.home() / ".gemini" / "bin" / name
        if path.is_file():
            return str(path)
    raise WorkerStreamError("未找到 Antigravity CLI，请安装并登录 agy")


def translate(instructions, prompt, is_cancelled=None):
    check_cancelled(is_cancelled)
    deny = [f"{action}(*)" for action in (
        "command", "read_file", "write_file", "mcp", "read_url", "execute_url", "download_url")]
    command = [executable(), "--input-format", "stream-json", "--output-format", "stream-json",
               "--disable-slash-commands", "--settings", json.dumps({"permissions": {"deny": deny}})]
    message = {"event": "user", "message": {"content": instructions + "\n\n" + prompt}}
    data = (json.dumps(message, ensure_ascii=False) + "\n").encode()
    cwd = Path.home() / ".translatecraft" / "agy-sandbox"
    cwd.mkdir(parents=True, exist_ok=True)
    with subprocess.Popen(command, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        deadline = time.monotonic() + 90
        try:
            while True:
                check_cancelled(is_cancelled)
                if time.monotonic() >= deadline:
                    raise WorkerStreamError("Antigravity CLI 响应超时")
                try:
                    stdout, _ = proc.communicate(data, timeout=0.25)
                    break
                except subprocess.TimeoutExpired:
                    data = None
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        check_cancelled(is_cancelled)
    if proc.returncode == 0:
        for line in reversed(stdout.splitlines()):
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict) or event.get("event") != "result":
                continue
            result = event.get("result")
            if not isinstance(result, dict) or result.get("status") != "SUCCESS":
                break
            text = result.get("response")
            usage = result.get("usage")
            if isinstance(text, str) and text.strip():
                return text.strip(), usage if isinstance(usage, dict) else {}
            break
    raise WorkerStreamError("Antigravity CLI 未返回译文，请检查 agy 登录、版本及额度")
