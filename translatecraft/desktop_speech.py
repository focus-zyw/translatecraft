"""Cancelable, in-memory Windows playback for the floating window."""

from collections import OrderedDict
from concurrent.futures import Future, TimeoutError as FutureTimeout
from hashlib import sha256
from io import BytesIO
from math import ceil
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
from time import monotonic
import wave

from .speech import SpeechError, synthesize


def _find_decoder():
    # Avoid launching an executable supplied by the current document directory.
    for folder in os.get_exec_path():
        directory = Path(folder.strip('"'))
        if directory.is_absolute() and directory.resolve() != Path.cwd().resolve():
            exe = directory / "ffmpeg.exe"
            if exe.is_file():
                return str(exe)
    return None


def _decode_mp3(exe, data):
    try:
        pcm = subprocess.run(
            [exe, "-nostdin", "-v", "error", "-protocol_whitelist", "pipe",
             "-f", "mp3", "-i", "pipe:0", "-ac", "1", "-ar", "24000", "-f", "s16le", "pipe:1"],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=5, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise SpeechError("云端音频解码失败") from None
    if not pcm:
        raise SpeechError("云端音频为空")
    output = BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setparams((1, 2, 24000, 0, "NONE", ""))
        audio.writeframes(pcm)
    return output.getvalue()


def chunks(text: str):
    text = re.sub(r"(```|~~~)[\s\S]*?(?:\1|$)", " ", text)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"[`*|]", " ", text).strip()
    limit = 48 if re.search(r"[\u4e00-\u9fff]", text[:80]) else 105
    while text:
        end = min(limit, len(text))
        if end < len(text):
            end = max((text.rfind(c, 0, end) + 1 for c in "。！？.!?\n ")) or end
        yield text[:end].strip()
        limit = 450
        text = text[end:].strip()


# Synchronous SND_MEMORY requires a live buffer. Isolate playback so Stop can
# interrupt it immediately without touching other applications or writing files.
_PLAY = ("import sys,winsound; winsound.PlaySound(sys.stdin.buffer.read(),"
         "winsound.SND_MEMORY | winsound.SND_NODEFAULT)")


class DesktopSpeech:
    def __init__(self, events):
        self.events = events
        self.generation = 0
        self._lock = threading.Lock()
        self._condition = threading.Condition(self._lock)
        self._resting = self._paused = False
        self._process = None
        self._cache = OrderedDict()
        self._bytes = 0
        self._pending = {}

    def stop(self):
        with self._condition:
            self.generation += 1
            self._resting = self._paused = False
            self._condition.notify_all()
            if self._process and self._process.poll() is None:
                self._process.terminate()
            self._process = None

    def start(self, text, lang, provider, rate):
        self.stop()
        threading.Thread(target=self._read, daemon=True,
                         args=(self.generation, text, lang, provider, rate)).start()

    def practice(self, source, target, source_lang, provider, rate, order, rounds, gap,
                 offset=0, checkpoint=None):
        target_lang = "en-US" if source_lang == "zh-CN" else "zh-CN"
        sides = ((source, source_lang, "原文"), (target, target_lang, "译文"))
        sequence = {"both": (0, 1), "reverse": (1, 0), "source": (0,), "target": (1,)}[order]
        plan = [(tuple(chunks(sides[i][0])), *sides[i][1:]) for i in sequence]
        self.stop()
        if any(not parts for parts, _, _ in plan):
            self.events.put(("speech_end", (self.generation, "请先准备要练习的正文和译文")))
            return
        threading.Thread(target=self._run, daemon=True,
                         args=(self.generation, plan, provider, rate, rounds, gap, offset, checkpoint)).start()

    def pause_gap(self):
        with self._condition:
            if self._resting:
                self._paused = not self._paused
                self._condition.notify_all()

    def skip_gap(self):
        with self._condition:
            self._resting = self._paused = False
            self._condition.notify_all()

    def _gap(self, token, seconds, prefix):
        with self._condition:
            if token != self.generation:
                return
            self._resting = True
            while token == self.generation and self._resting and seconds > 0:
                paused = self._paused
                detail = "已暂停" if paused else f"请跟读 {ceil(seconds)} 秒"
                self.events.put(("speech_gap", (token, prefix + detail, paused)))
                start = monotonic()
                self._condition.wait(None if paused else min(1, seconds))
                if not paused:
                    seconds -= monotonic() - start
            if token == self.generation:
                self._resting = self._paused = False

    def _prepare(self, token, part, lang, provider, rate):
        key = (provider, lang, rate, sha256(part.encode()).digest())
        with self._lock:
            if token != self.generation:
                return None
            if key in self._pending:
                return self._pending[key]
            future = Future()
            if key in self._cache:
                self._cache.move_to_end(key)
                future.set_result(self._cache[key])
                return future
            self._pending[key] = future

        def work():
            try:
                decoder = _find_decoder() if provider == "azure" else None
                mime, data = synthesize(part, lang, provider, wav=not decoder, rate=rate)
                if mime == "audio/mpeg" and decoder:
                    data = _decode_mp3(decoder, data)
                with self._lock:
                    self._cache[key] = data
                    self._bytes += len(data)
                    while len(self._cache) > 24 or self._bytes > 16 * 1024 * 1024:
                        self._bytes -= len(self._cache.popitem(last=False)[1])
                future.set_result(data)
            except Exception as exc:
                future.set_exception(exc)
            finally:
                with self._lock:
                    del self._pending[key]

        threading.Thread(target=work, daemon=True).start()
        return future

    def _read(self, token, text, lang, provider, rate):
        self._run(token, [(tuple(chunks(text)), lang, "")], provider, rate, 1, 0)

    def _run(self, token, plan, provider, rate, rounds, gap, offset=0, checkpoint=None):
        def status(message, finished=False):
            kind = "speech_end" if finished and checkpoint else "speech"
            self.events.put((kind, (token, message)))

        try:
            if not plan[0][0]:
                status("没有可朗读的正文")
                return
            pending = None
            def steps():
                for index in range(offset, rounds * len(plan)):
                    parts, lang, name = plan[index % len(plan)]
                    for part in parts:
                        yield index, lang, name, part

            saved = True
            sequence = steps()
            step = next(sequence, None)
            while step:
                index, lang, name, part = step
                turn = index // len(plan) + 1
                if token != self.generation:
                    return
                prefix = f"{turn}/{rounds} 轮 · {name} · " if name else ""
                status(prefix + "合成中…")
                if pending is None:
                    pending = self._prepare(token, part, lang, provider, rate)
                    if pending is None:
                        return
                try:
                    data = pending.result(timeout=6 if provider == "azure" else None)
                except (FutureTimeout, SpeechError) as exc:
                    if provider != "azure":
                        raise
                    provider = "local"
                    reason = "云端超时" if isinstance(exc, FutureTimeout) else str(exc)
                    status(f"{reason}，本次改用本机")
                    pending = self._prepare(token, part, lang, provider, rate)
                    if pending is None:
                        return
                    data = pending.result()
                with self._lock:
                    if token != self.generation:
                        return
                    self._process = player = subprocess.Popen(
                        [sys.executable, "-I", "-c", _PLAY], stdin=subprocess.PIPE,
                        stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                status(prefix + "朗读中")
                start = monotonic()
                # One step ahead in the selected training order, including
                # language boundaries. Repeat rounds normally hit the cache.
                step = next(sequence, None)
                pending = self._prepare(token, step[3], step[1], provider, rate) if step else None
                player.communicate(data)
                if player.returncode:
                    raise SpeechError("播放失败，请检查音频设备")
                if gap:
                    seconds = min(20, max(2, ceil(monotonic() - start))) if gap == "auto" else gap
                    self._gap(token, seconds, prefix)
                if checkpoint and token == self.generation and (not step or step[0] != index):
                    # Legacy callbacks return None. Only an explicit False
                    # indicates the final message must retain the save warning.
                    if checkpoint(index + 1) is False:
                        saved = False
            if token == self.generation:
                message = f"训练完成 · 共 {rounds} 轮" if plan[0][2] else "朗读完成"
                if not saved:
                    message = "播放结束 · 部分训练进度未保存，请核对续练位置"
                status(message, finished=True)
        except (SpeechError, ValueError) as exc:
            status(str(exc), finished=True)
        except OSError:
            status("无法启动本机播放器", finished=True)
