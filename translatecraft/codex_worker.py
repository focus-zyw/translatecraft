"""Run a Codex App Server translation session over its stdio JSON-RPC transport."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterator
import json
from pathlib import Path
from queue import Empty, Queue
import subprocess
import threading
import time
from typing import TextIO

from .prompts import build_worker_instructions

DeltaCallback = Callable[[str], None]
CancelCheck = Callable[[], bool]


class WorkerStreamError(RuntimeError):
    """The local Codex process or translation turn failed."""


class TurnCancelled(RuntimeError):
    """Cancellation is intentional and must bypass stream recovery."""


def check_cancelled(is_cancelled: CancelCheck | None) -> None:
    if is_cancelled is not None and is_cancelled():
        raise TurnCancelled("请求已取消")


class CodexWorker:
    """A persistent, ephemeral Codex session that runs one translation at a time."""

    def __init__(
        self,
        codex_path: str,
        model: str,
        effort: str,
        gear: int,
        sandbox_dir: Path,
    ) -> None:
        self.codex_path = codex_path
        self.model = model
        self.effort = effort
        self.gear = gear
        self.sandbox_dir = sandbox_dir
        self.lock = threading.Lock()
        self.user_turns = 0
        self.warmed = False
        self.closed = False
        self._process_lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._stdout: Queue[str | None] = Queue()
        self._stderr: deque[str] = deque(maxlen=5)
        self._next_id = 0
        self._thread_id = ""

    def _start(self) -> None:
        command = [self.codex_path, "app-server", "--listen", "stdio://"]
        for feature in (
            "shell_tool", "hooks", "apps", "plugins", "multi_agent", "multi_agent_v2",
            "image_generation", "view_image", "computer_use", "browser_use", "browser_use_external",
        ):
            command.extend(("-c", f"features.{feature}=false"))
        command.extend(("-c", "web_search='disabled'", "-c", "project_doc_max_bytes=0"))
        with self._process_lock:
            if self.closed:
                raise WorkerStreamError("Codex 翻译会话已关闭")
            try:
                self.sandbox_dir.mkdir(parents=True, exist_ok=True)
                proc = subprocess.Popen(
                    command,
                    cwd=self.sandbox_dir,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except OSError as exc:
                raise WorkerStreamError(f"无法启动 Codex CLI：{exc}") from exc
            self._proc = proc
            threading.Thread(
                target=self._read_stdout, args=(proc.stdout,), daemon=True, name="tc-codex-stdout"
            ).start()
            threading.Thread(
                target=self._read_stderr, args=(proc.stderr,), daemon=True, name="tc-codex-stderr"
            ).start()

    def _read_stdout(self, pipe: TextIO) -> None:
        try:
            with pipe:
                for line in pipe:
                    self._stdout.put(line)
        finally:
            self._stdout.put(None)

    def _read_stderr(self, pipe: TextIO) -> None:
        with pipe:
            for line in pipe:
                if line.strip():
                    self._stderr.append(line.strip())

    def is_alive(self) -> bool:
        proc = self._proc
        return not self.closed and proc is not None and proc.poll() is None

    def _send(self, message: dict) -> None:
        proc = self._proc
        if self.closed or proc is None or proc.stdin is None:
            raise WorkerStreamError("Codex 翻译会话已关闭")
        try:
            proc.stdin.write(json.dumps(message) + "\n")
            proc.stdin.flush()
        except (OSError, ValueError) as exc:
            raise WorkerStreamError(f"无法向 Codex CLI 发送请求：{exc}") from exc

    def _messages(self, timeout: float, is_cancelled: CancelCheck | None = None) -> Iterator[dict]:
        deadline = time.monotonic() + timeout
        while not self.closed:
            check_cancelled(is_cancelled)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise WorkerStreamError("等待 Codex CLI 响应超时")
            try:
                line = self._stdout.get(timeout=min(remaining, 0.1) if is_cancelled else remaining)
            except Empty:
                continue
            if line is None:
                detail = " | ".join(self._stderr.copy())
                raise WorkerStreamError(f"Codex CLI 已退出。{detail}")
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(message, dict):
                continue
            if "method" in message and "id" in message:
                self._send({
                    "id": message["id"],
                    "error": {"code": -32601, "message": "TranslateCraft does not grant tool requests"},
                })
            else:
                yield message
        raise WorkerStreamError("Codex 翻译会话已关闭")

    def _request(
        self, method: str, params: dict, notifications: list[dict] | None = None,
        is_cancelled: CancelCheck | None = None,
    ) -> dict:
        request_id = self._next_id
        self._next_id += 1
        self._send({"id": request_id, "method": method, "params": params})
        for message in self._messages(timeout=30, is_cancelled=is_cancelled):
            if message.get("id") != request_id:
                if notifications is not None:
                    notifications.append(message)
                continue
            if "error" in message:
                raise WorkerStreamError(message["error"].get("message", "Codex CLI 请求失败"))
            return message["result"]

    def warmup(self, glossary_summary: str) -> None:
        with self.lock:
            self._start()
            self._request("initialize", {
                "clientInfo": {"name": "translatecraft", "title": "TranslateCraft", "version": "1"},
            })
            self._send({"method": "initialized", "params": {}})
            cwd = str(self.sandbox_dir)
            config = self._request("config/read", {"cwd": cwd})["config"]
            # Config tables are merged, so explicitly disable each inherited MCP server.
            mcp_servers = {
                name: {"enabled": False, "required": False}
                for name in (config.get("mcp_servers") or {})
            }
            result = self._request("thread/start", {
                "cwd": cwd,
                "ephemeral": True,
                "model": self.model,
                "modelProvider": "openai",
                "approvalPolicy": "never",
                "sandbox": "read-only",
                "baseInstructions": build_worker_instructions(self.gear, glossary_summary),
                "config": {"mcp_servers": mcp_servers},
            })
            self._thread_id = result["thread"]["id"]
            # Only the background Gear 1 pool needs a model preflight. On-demand
            # polish and tutor sessions can use their first real request directly.
            # In particular, the tutor must answer in Chinese, not a READY sentinel.
            if self.gear == 1:
                self._run_turn("Reply with the single word READY and nothing else.")
            self.warmed = True

    def send_turn(
        self,
        prompt: str,
        on_delta: DeltaCallback | None = None,
        is_cancelled: CancelCheck | None = None,
    ) -> tuple[str, dict]:
        while not self.lock.acquire(timeout=0.1 if is_cancelled else -1):
            check_cancelled(is_cancelled)
        try:
            return self._translate(prompt, on_delta, is_cancelled)
        finally:
            self.lock.release()

    def try_send_turn(
        self,
        prompt: str,
        on_delta: DeltaCallback | None = None,
        is_cancelled: CancelCheck | None = None,
    ) -> tuple[str, dict] | None:
        if not self.lock.acquire(blocking=False):
            return None
        try:
            return self._translate(prompt, on_delta, is_cancelled)
        finally:
            self.lock.release()

    def _translate(
        self, prompt: str, on_delta: DeltaCallback | None, is_cancelled: CancelCheck | None,
    ) -> tuple[str, dict]:
        # A queued cancellation must not tear down a healthy shared session.
        check_cancelled(is_cancelled)
        try:
            result = self._run_turn(prompt, on_delta, is_cancelled)
            check_cancelled(is_cancelled)
        except Exception:
            self.close()
            raise
        self.user_turns += 1
        return result

    def _run_turn(
        self,
        prompt: str,
        on_delta: DeltaCallback | None = None,
        is_cancelled: CancelCheck | None = None,
    ) -> tuple[str, dict]:
        # A notification can arrive before the response acknowledging turn/start.
        pending: list[dict] = []
        params = {"threadId": self._thread_id, "input": [{"type": "text", "text": prompt}]}
        if self.effort:
            params["effort"] = self.effort
        started = self._request("turn/start", params, notifications=pending, is_cancelled=is_cancelled)
        turn_id = started["turn"]["id"]
        partials: dict[str, str] = {}
        commentary: set[str] = set()
        final_text = ""
        usage: dict = {}

        def notify(text: str) -> None:
            if on_delta is not None and not (is_cancelled and is_cancelled()):
                on_delta(text)

        def events() -> Iterator[dict]:
            yield from pending
            yield from self._messages(timeout=150, is_cancelled=is_cancelled)

        for event in events():
            check_cancelled(is_cancelled)
            method = event.get("method")
            params = event.get("params", {})
            if params.get("threadId") != self._thread_id:
                continue
            if method == "turn/completed":
                turn = params["turn"]
                if turn["id"] != turn_id:
                    continue
                if turn["status"] != "completed":
                    error = turn.get("error") or {}
                    raise WorkerStreamError(error.get("message") or f"Codex 翻译失败：{turn['status']}")
                if not final_text.strip():
                    raise WorkerStreamError("Codex 未返回译文")
                return final_text.strip(), usage

            if params.get("turnId") != turn_id:
                continue
            if method in ("item/started", "item/completed"):
                item = params["item"]
                if item["type"] != "agentMessage":
                    continue
                item_id = item["id"]
                if item.get("phase") == "commentary":
                    commentary.add(item_id)
                elif method == "item/completed":
                    final_text = item["text"]
                    if final_text != partials.get(item_id):
                        notify(final_text)
            elif method == "item/agentMessage/delta":
                item_id = params["itemId"]
                if item_id not in commentary:
                    partials[item_id] = partials.get(item_id, "") + params["delta"]
                    notify(partials[item_id])
            elif method == "thread/tokenUsage/updated":
                usage = params["tokenUsage"]["last"]

    def close(self) -> None:
        with self._process_lock:
            self.closed = True
            proc = self._proc
            self._proc = None
        self._stdout.put(None)
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

