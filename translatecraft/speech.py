"""Local Windows speech and opt-in Azure Speech for the loopback workbench."""

from base64 import b64encode
from html import escape
from http.client import HTTPSConnection, HTTPException
import os
from queue import Empty, Queue
from pathlib import Path
import re
import ssl
import subprocess
import threading
from time import monotonic

from .speech_config import RATES, credentials


class SpeechError(RuntimeError):
    """Safe message for the workbench. Never include provider responses or keys."""


AZURE_VOICES = {"en-US": "en-US-JennyNeural", "en-GB": "en-GB-SoniaNeural", "zh-CN": "zh-CN-XiaoxiaoNeural"}
_slots = {provider: threading.BoundedSemaphore(2) for provider in ("azure", "local")}


def azure_available() -> bool:
    return bool(credentials()[0])


# The script is constant. Speech text travels on stdin, never in a command or file.
_WINDOWS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$stream = New-Object System.IO.MemoryStream
try {
    $lang = [Console]::ReadLine()
    $s.Rate = [int][Console]::ReadLine()
    $text = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::ReadLine()))
    $voice = $s.GetInstalledVoices() | Where-Object {
        $_.Enabled -and $_.VoiceInfo.Culture.Name -eq $lang
    } | Select-Object -First 1
    if (-not $voice) { exit 3 }
    $s.SelectVoice($voice.VoiceInfo.Name)
    $s.SetOutputToWaveStream($stream)
    $timed = [Console]::ReadLine() -eq "timed"
    if ($timed) {
        Register-ObjectEvent -InputObject $s -EventName SpeakProgress -SourceIdentifier WordTimes | Out-Null
    }
    $s.Speak($text)
    if ($timed) {
        foreach ($tick in (Get-Event -SourceIdentifier WordTimes -ErrorAction SilentlyContinue)) {
            $a = $tick.SourceEventArgs
            [Console]::Error.WriteLine(("{0}:{1}" -f $a.CharacterPosition, [int]$a.AudioPosition.TotalMilliseconds))
        }
        Unregister-Event -SourceIdentifier WordTimes
    }
    $s.SetOutputToNull()
    $audio = $stream.ToArray()
    [Console]::OpenStandardOutput().Write($audio, 0, $audio.Length)
} finally {
    $s.Dispose()
    $stream.Dispose()
}
exit 0
"""


def _windows(text: str, lang: str, rate: float, marks=None) -> bytes:
    exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        result = subprocess.run(
            [str(exe), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _WINDOWS_SCRIPT],
            input=f"{lang}\n{round((rate - 1) * 8)}\n".encode() + b64encode(text.encode())
                  + (b"\ntimed\n" if marks is not None else b"\n\n"),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        raise SpeechError("Windows 语音服务不可用，请检查本地语音组件") from None
    if result.returncode == 3:
        raise SpeechError(f"未找到 {lang} 系统语音，请在 Windows 语言设置中安装对应语音包")
    if result.returncode or not result.stdout.startswith(b"RIFF") or len(result.stdout) <= 44:
        raise SpeechError("本机语音合成失败，请检查 Windows 语音包")
    if marks is not None:
        for line in result.stderr.splitlines():
            if re.fullmatch(rb"[0-9]{1,4}:[0-9]{1,7}", line):
                marks.append(tuple(map(int, line.split(b":"))))
        marks.sort()
    return result.stdout


_idle = []
_pool_lock = threading.Lock()
_warming = threading.Lock()


def _live(conn):
    if not conn.sock:
        return False
    # A readable TLS socket can contain a session ticket, not just a FIN.
    sock = conn.sock
    timeout = sock.gettimeout()
    try:
        sock.setblocking(False)
        sock.recv(1)
        return False
    except ssl.SSLWantReadError:
        return True
    finally:
        sock.settimeout(timeout)


def _take_connection(region):
    with _pool_lock:
        while _idle:
            saved_region, expiry, conn = _idle.pop()
            try:
                if region == saved_region and expiry > monotonic() and _live(conn):
                    return conn
            except (OSError, ValueError):
                pass
            conn.close()
    return HTTPSConnection(f"{region}.tts.speech.microsoft.com", timeout=20)


def _keep_connection(region, conn):
    with _pool_lock:
        if conn.sock and len(_idle) < 2:
            _idle.append((region, monotonic() + 25, conn))
        else:
            conn.close()


def _prime_connection(region):
    first = _take_connection(region)
    if first.sock:
        _keep_connection(region, first)
        return
    # Only race the TLS handshake. Neither worker sends keys, SSML or HTTP.
    finished = threading.Event()
    results = Queue()

    def attempt(conn=None):
        if conn is None:
            if finished.wait(0.8):
                return
            conn = HTTPSConnection(f"{region}.tts.speech.microsoft.com", timeout=20)
        try:
            conn.timeout = 4
            conn.connect()
            conn.timeout = 20
            conn.sock.settimeout(20)
        except (HTTPException, OSError):
            conn.close()
            results.put(False)
            return
        _keep_connection(region, conn)
        results.put(True)

    threading.Thread(target=attempt, args=(first,), daemon=True).start()
    threading.Thread(target=attempt, daemon=True).start()
    try:
        deadline = monotonic() + 5
        if not results.get(timeout=5):
            results.get(timeout=max(0, deadline - monotonic()))
    except Empty:
        pass
    finally:
        finished.set()


def warm_azure():
    """Prepare DNS/TCP/TLS only. Never send an HTTP request or speech text."""
    if not _warming.acquire(blocking=False):
        return

    def connect():
        try:
            key, region = credentials()
            if key:
                _prime_connection(region)
        finally:
            _warming.release()

    threading.Thread(target=connect, daemon=True).start()


def _azure(text: str, lang: str, wav: bool, rate: float, on_audio=None) -> bytes:
    key, region = credentials()
    if not key:
        raise SpeechError("尚未配置 Azure Speech 密钥和区域")
    body = escape(text)
    if rate != 1:
        body = f'<prosody rate="{(rate - 1):+.0%}">{body}</prosody>'
    ssml = (f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="{lang}">'
            f'<voice name="{AZURE_VOICES[lang]}">{body}</voice></speak>')
    # A cold TLS handshake often exceeds a second. Let the pending handshake
    # finish instead of racing it with a second connection on the first click.
    if _warming.acquire(timeout=5):
        _warming.release()
    conn = _take_connection(region)
    reusable = False
    try:
        conn.request("POST", "/cognitiveservices/v1", body=ssml.encode(), headers={
            "Ocp-Apim-Subscription-Key": key,
            "Content-Type": "application/ssml+xml",
            "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm" if wav else "audio-24khz-48kbitrate-mono-mp3",
            "User-Agent": "TranslateCraft",
        })
        response = conn.getresponse()
        if response.status in (401, 403):
            raise SpeechError("Azure 认证失败，请检查密钥和资源区域")
        if response.status == 429:
            raise SpeechError("Azure 语音已限流，请稍后重试或使用本机语音")
        if response.status != 200:
            raise SpeechError(f"Azure 语音请求失败（HTTP {response.status}）")
        if on_audio:
            chunk = response.read1(8192)
            if not chunk:
                raise SpeechError("Azure 未返回音频")
            while chunk:
                on_audio(chunk)
                chunk = response.read1(8192)
            if response.length:
                raise SpeechError("Azure 音频传输中断")
            audio = b""
        else:
            audio = response.read()
            if not audio:
                raise SpeechError("Azure 未返回音频")
        reusable = not response.will_close
        return audio
    except (HTTPException, OSError):
        raise SpeechError("无法连接 Azure 语音服务，请检查网络和区域") from None
    finally:
        if reusable:
            _keep_connection(region, conn)
        else:
            conn.close()


def synthesize(text: str, lang: str, provider: str, *, wav=False, rate=1, on_audio=None, marks=None) -> tuple[str, bytes]:
    if (not isinstance(text, str) or not text.strip() or len(text) > 600
            or rate not in RATES or not isinstance(lang, str) or lang not in AZURE_VOICES
            or provider not in ("local", "azure")
            or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]", text)):
        raise ValueError("无效的朗读文本、语言或语音服务")
    if not _slots[provider].acquire(timeout=3):
        raise SpeechError("语音服务忙，请稍后重试")
    try:
        if provider == "azure":
            return ("audio/wav" if wav else "audio/mpeg"), _azure(text, lang, wav, rate, on_audio)
        return "audio/wav", _windows(text, lang, rate, marks)
    finally:
        _slots[provider].release()
