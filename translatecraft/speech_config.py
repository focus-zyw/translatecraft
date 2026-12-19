"""Per-user Azure speech credentials. Only the interactive setup writes secrets."""

import ctypes
from getpass import getpass
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile


SETTINGS = Path.home() / ".translatecraft" / "azure-speech.bin"
RATE_FILE = SETTINGS.with_name("speech-rate.txt")
RATES = (1, 1.25, 1.5, 0.5, 0.75, 0.9)


def load_rate():
    try:
        rate = float(RATE_FILE.read_text(encoding="ascii"))
        return rate if rate in RATES else None
    except (ValueError, OSError):
        return None


def save_rate(rate):
    if type(rate) not in (int, float) or rate not in RATES:
        raise ValueError("不支持的语速")
    RATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=RATE_FILE.parent, delete=False) as tmp:
        tmp.write(f"{rate:g}".encode("ascii"))
    path = Path(tmp.name)
    try:
        path.replace(RATE_FILE)
    finally:
        path.unlink(missing_ok=True)


class _Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def _protect(data: bytes, *, decrypt: bool = False) -> bytes:
    """Use current-user DPAPI without displaying OS prompts."""
    if os.name != "nt":
        raise OSError("仅 Windows 支持此凭据存储")
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    transform = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    transform.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p,
                          ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(_Blob)]
    free = ctypes.WinDLL("kernel32").LocalFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    buf = ctypes.create_string_buffer(data)
    src = _Blob(len(data), ctypes.addressof(buf))
    dst = _Blob()
    if not transform(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(dst.data, dst.size)
    finally:
        free(dst.data)


def _validate(key: str, region: str) -> tuple[str, str]:
    if not isinstance(key, str) or not isinstance(region, str):
        return "", ""
    key, region = key.strip(), region.strip().lower()
    if not re.fullmatch(r"[a-z][a-z0-9]{1,39}", region) or not re.fullmatch(r"[!-~]+", key):
        return "", ""
    return key, region


def credentials() -> tuple[str, str]:
    for prefix in ("AZURE_SPEECH_", "SPEECH_"):
        key, region = os.getenv(prefix + "KEY"), os.getenv(prefix + "REGION")
        if key or region:
            return _validate(key or "", region or "")
    try:
        saved = json.loads(_protect(SETTINGS.read_bytes(), decrypt=True))
        if isinstance(saved, dict):
            return _validate(saved.get("key"), saved.get("region"))
    except (OSError, ValueError):
        pass
    return "", ""


def save_credentials(key: str, region: str) -> None:
    key, region = _validate(key, region)
    if not key:
        raise ValueError("请检查密钥和区域代码。区域请填写资源所在区域，例如 eastasia。")
    encrypted = _protect(json.dumps({"key": key, "region": region}).encode())
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=SETTINGS.parent, delete=False) as tmp:
        tmp.write(encrypted)
    Path(tmp.name).replace(SETTINGS)


def main() -> int:
    if not sys.stdin.isatty():
        print("请在本机交互式终端运行。")
        return 1
    print("TranslateCraft · Azure Speech（全球版）")
    print("密钥将使用 Windows 当前账户加密。保存后刷新工作台，主动选择云端语音才会发送朗读内容。")
    if any(os.getenv(p + k) for p in ("AZURE_SPEECH_", "SPEECH_") for k in ("KEY", "REGION")):
        print("检测到语音环境变量，它们的优先级高于本地配置文件。")
    try:
        region = input("资源区域代码（例如 eastasia，留空取消）：").strip()
        if not region:
            return 0
        key = getpass("Speech 资源密钥（输入时隐藏）：")
        save_credentials(key, region)
    except ValueError as exc:
        print(exc)
        return 1
    except OSError:
        print("无法加密或写入配置，请检查 Windows 用户目录权限。")
        return 1
    except (KeyboardInterrupt, EOFError):
        return 1
    print("已加密保存。尚未向 Azure 发起请求。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
