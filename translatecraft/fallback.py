"""Per-user fallback settings and OpenAI-compatible Chat Completions."""

from dataclasses import asdict, dataclass, field
import hashlib
import http.client
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from .speech_config import _protect


@dataclass(frozen=True)
class Fallback:
    enabled: bool = False
    url: str = ""
    model: str = ""
    key: str = field(default="", repr=False)

    def public(self):
        return {"fallback_enabled": self.enabled, "fallback_url": self.url,
                "fallback_model": self.model, "fallback_has_key": bool(self.key)}

    def updated(self, body):
        url = str(body.get("fallback_url", self.url)).strip().rstrip("/")
        model = str(body.get("fallback_model", self.model)).strip()
        enabled = body.get("fallback_enabled", self.enabled)
        key = str(body.get("fallback_key", "")).strip()
        if not isinstance(enabled, bool):
            raise ValueError("备用模型开关无效")
        if not key and url == self.url and not body.get("fallback_clear_key"):
            key = self.key
        if key and not re.fullmatch(r"[!-~]+", key):
            raise ValueError("API Key 含有无效字符")
        if enabled and not (url and model):
            raise ValueError("启用备用模型需要填写 API 地址和模型名称")
        if url:
            try:
                parts = urlsplit(url)
                local = parts.hostname in ("localhost", "127.0.0.1", "::1")
                valid = (parts.hostname and parts.port != 0 and parts.username is None
                         and not parts.query and not parts.fragment and url.isascii()
                         and not re.search(r"[\x00-\x20\\]", url)
                         and (parts.scheme == "https" or (local and parts.scheme == "http")))
            except ValueError:
                valid = False
            if not valid:
                raise ValueError("请填写 HTTPS 接口地址，不含凭据、查询参数或片段。本机可使用 HTTP")
        return Fallback(enabled, url, model, key)

    @staticmethod
    def path(config_path: Path):
        scope = hashlib.sha256(str(config_path.resolve()).lower().encode()).hexdigest()[:16]
        return Path.home() / ".translatecraft" / f"fallback-{scope}.bin"

    @classmethod
    def load(cls, config_path):
        try:
            data = json.loads(_protect(cls.path(config_path).read_bytes(), decrypt=True))
            saved = cls(**data)
            return saved.updated({})
        except (OSError, ValueError, TypeError):
            return cls()

    def save(self, config_path):
        path = self.path(config_path)
        encrypted = _protect(json.dumps(asdict(self)).encode())
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            tmp.write(encrypted)
        try:
            Path(tmp.name).replace(path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)

    def complete(self, instructions, prompt):
        parts = urlsplit(self.url)
        path = parts.path or "/v1"
        if not path.endswith("/chat/completions"):
            path += "/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        payload = json.dumps({"model": self.model, "stream": False, "messages": [
            {"role": "system", "content": instructions},
            {"role": "user", "content": prompt},
        ]}, ensure_ascii=False).encode()
        transport = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        conn = transport(parts.hostname, parts.port, timeout=45)
        try:
            conn.request("POST", path, payload, headers)
            response = conn.getresponse()
            if response.status != 200:
                hint = {
                    400: "请检查模型名称与接口格式",
                    401: "请检查 API Key",
                    403: "请检查 API Key 和模型访问权限",
                    404: "请检查 API 地址和模型名称",
                    429: "请检查额度或稍后重试",
                }.get(response.status, "请检查服务状态")
                raise RuntimeError(f"备用模型请求失败（HTTP {response.status}），{hint}")
            data = json.loads(response.read(8 * 1024 * 1024))
            choice = data["choices"][0]
            text = choice["message"]["content"]
            if choice.get("finish_reason") in ("length", "content_filter", "tool_calls", "function_call"):
                raise RuntimeError("备用模型未完成翻译，请缩短输入或检查模型设置")
            if not isinstance(text, str) or not text.strip():
                raise ValueError()
            usage = data.get("usage")
            return text.strip(), usage if isinstance(usage, dict) else {}
        except (OSError, http.client.HTTPException):
            raise RuntimeError("备用模型连接失败或超时，请检查 API 地址和网络") from None
        except (ValueError, KeyError, IndexError, TypeError):
            raise RuntimeError("备用模型未返回有效的 Chat Completions 文本") from None
        finally:
            conn.close()
