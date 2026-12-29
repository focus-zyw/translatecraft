"""Localhost-only HTTP + NDJSON streaming server for TranslateCraft Web Workbench."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import select
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlparse
from uuid import uuid4
import webbrowser

from . import __version__, ecdict, flow, grammar, learning, materials, phonetics, practice, pronunciation
from .prompts import pick_analysis_target
from .engine import TranslationEngine
from .speech import SpeechError, azure_available, synthesize, warm_azure
from .speech_config import load_rate, save_rate
from .config import AppConfig, GlossaryBusy, GlossaryConflict, GlossaryUnavailable
from .workbench_utils import generate_tray_icon_file, parse_hotkey

if sys.platform == "win32":
    from .win32_integration import is_launch_at_startup_enabled, set_launch_at_startup
else:
    def is_launch_at_startup_enabled():
        return False

    def set_launch_at_startup(enabled):
        if enabled:
            raise OSError("开机自启仅支持 Windows")
        return False

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_JSON_BYTES = 512_000
# Three 100k-character fields at up to six bytes each in browser JSON, plus metadata.
MAX_MATERIAL_SAVE_BYTES = 2_000_000
MAX_TUTOR_CHARS = 6000
_EXT_ORIGIN_RE = re.compile(r"^(?:chrome-extension|moz-extension|extension)://[a-zA-Z0-9._-]+$")


WORKBENCH_PROTOCOL = "translatecraft-workbench/1"


def workbench_ports(port: int) -> tuple[int, ...]:
    """Keep in sync with extension/background.js. Zero requests an isolated port."""
    return (port, port + 1 if port < 65535 else port - 1) if port else (0,)


def _find_msedge() -> str | None:
    found = shutil.which("msedge") or shutil.which("msedge.exe")
    if found:
        return found
    for candidate in (
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def open_workbench_window(url: str) -> None:
    """Open the Web Workbench in standalone Edge app mode (falling back to default browser)."""
    edge = _find_msedge()
    if edge:
        try:
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(
                [edge, f"--app={url}", "--window-size=1120,760"],
                creationflags=creationflags,
            )
            return
        except OSError:
            pass
    webbrowser.open(url)


class _WorkbenchHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = sys.platform != "win32"

    def __init__(
        self,
        server_address: tuple[str, int],
        config: AppConfig,
        engine: TranslationEngine,
        icon_path: Path,
    ) -> None:
        self.settings_lock = threading.Lock()
        self.config = config
        self.engine = engine
        # History and daily card IDs are local to this engine's store and can repeat after restart.
        self.history_generation = uuid4().hex
        self.icon_path = icon_path
        super().__init__(server_address, _WorkbenchHandler)


class _WorkbenchHandler(BaseHTTPRequestHandler):
    server: _WorkbenchHTTPServer

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        # Suppress noisy per-request console stderr logs in desktop daemon mode
        return

    def _allowed_origins(self) -> set[str]:
        port = self.server.server_port
        return {
            f"http://127.0.0.1:{port}",
            f"http://localhost:{port}",
        }

    def _is_workbench_json(self) -> bool:
        origin = self.headers.get("Origin")
        return (origin in self._allowed_origins() and origin == f"http://{self.headers.get('Host')}"
                and self.headers.get_content_type() == "application/json")

    def _is_allowed_origin(self, origin: str | None) -> bool:
        if not origin:
            return True
        if origin in self._allowed_origins():
            return True
        return bool(_EXT_ORIGIN_RE.match(origin))

    def _send_cors_headers(self) -> None:
        origin = self.headers.get("Origin")
        if origin and self._is_allowed_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _verify_same_origin(self) -> bool:
        origin = self.headers.get("Origin")
        if origin and not self._is_allowed_origin(origin):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if 0 < length <= 65536:
                    self.rfile.read(length)
            except (ValueError, OSError):
                pass
            self._send_json({"error": "Forbidden cross-origin request"}, status=HTTPStatus.FORBIDDEN)
            return False
        return True

    def do_OPTIONS(self) -> None:  # noqa: N802
        if not self._verify_same_origin():
            return
        self.send_response(int(HTTPStatus.NO_CONTENT))
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _history_is_current(self, *, required: bool = False) -> bool:
        generations = self.headers.get_all("X-TranslateCraft-History-Generation")
        # Older local API clients send only an ID.
        if (generations is None and not required) or generations == [self.server.history_generation]:
            return True
        self._send_json({"code": "history_restarted", "error": "工作台服务已重启，请刷新历史记录后重试。"},
                        status=HTTPStatus.CONFLICT)
        return False

    def _send_json(self, payload: object, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(int(status))
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._send_cors_headers()
        try:
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            self.close_connection = True  # Tab closed while a refresh was in flight.

    def _send_file(self, path: Path, content_type: str | None = None) -> None:
        if not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        data = path.read_bytes()
        # Windows registry associations can map .js to text/plain, breaking module workers.
        modules = {".js": "text/javascript", ".wasm": "application/wasm"}
        ctype = content_type or modules.get(path.suffix) or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        if ctype.startswith(("text/", "application/javascript")):
            ctype = f"{ctype}; charset=utf-8"
        self.send_response(int(HTTPStatus.OK))
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _content_length(self) -> int:
        try:
            return int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return 0

    def _read_json_body(self, limit=MAX_JSON_BYTES) -> dict:
        length = self._content_length()
        if length <= 0 or length > limit:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}

    def do_GET(self) -> None:  # noqa: N802
        parsed_url = urlparse(self.path)
        path = parsed_url.path
        qs = parse_qs(parsed_url.query)
        if path == "/api/learning":
            self._learning()
            return
        if path in ("/", "/index.html"):
            self._send_file(STATIC_DIR / "index.html", "text/html")
            return
        if path == "/favicon.ico":
            self._send_file(self.server.icon_path, "image/x-icon")
            return
        if path.startswith("/static/"):
            rel = path[len("/static/") :]
            if "/" in rel or "\\" in rel or ".." in rel:
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            self._send_file(STATIC_DIR / rel)
            return
        if path == "/api/flow/catalog":
            self._send_json(flow.catalog())
            return
        if path == "/api/speech/rate":
            self._send_json({"rate": load_rate()})
            return
        if path == "/api/speech":
            self._send_json({"azure": azure_available()})
            return
        if path == "/api/review":
            store = self.server.engine.store
            revision, cards, receipt = store.review_state() if store else (0, [], None)
            self._send_json({"persistent": store is not None and store.db_path is not None,
                             "generation": self.server.history_generation,
                             "cards": cards, "revision": revision, "receipt": receipt})
            return
        if path == "/api/status":
            state, detail = self.server.engine.status_snapshot()
            self._send_json(
                {
                    "state": state,
                    "speech_rate": load_rate(),
                    "detail": detail,
                    "version": __version__,
                    "gear1_model": self.server.config.gear1_model,
                    "gear2_model": self.server.config.gear2_model,
                    "hotkey_selection": self.server.config.hotkey_selection,
                    "hotkey_input": self.server.config.hotkey_input,
                    "auto_copy_gear1": self.server.config.auto_copy_gear1,
                    "port": self.server.server_port,
                    "protocol": WORKBENCH_PROTOCOL,
                    "requested_port": self.server.requested_port,
                }
            )
            return
        if path == "/api/settings":
            cfg = self.server.config
            self._send_json(
                {
                    "hotkey_selection": cfg.hotkey_selection,
                    **cfg.fallback.public(),
                    "antigravity_enabled": cfg.antigravity_enabled,
                    "hotkey_input": cfg.hotkey_input,
                    "gear1_model": cfg.gear1_model,
                    "gear2_model": cfg.gear2_model,
                    "auto_copy_gear1": cfg.auto_copy_gear1,
                    "launch_at_startup": is_launch_at_startup_enabled(),
                    "web_port": cfg.web_port,
                }
            )
            return
        if path == "/api/glossary":
            try:
                snap = self.server.engine.glossary.snapshot()
            except GlossaryUnavailable as exc:
                self._send_json({"error": str(exc)}, status=503)
                return
            self._send_json(
                {
                    "terms": snap.terms,
                    "do_not_translate": list(snap.do_not_translate),
                    "fingerprint": snap.fingerprint,
                    **({"warning": snap.warning} if snap.warning else {}),
                }
            )
            return
        if path == "/api/history":
            query = (qs.get("q") or [""])[0]
            starred_only = (qs.get("starred") or ["0"])[0] in ("1", "true", "yes")
            pages = qs.get("page", ["1"])
            raw_page = pages[0]
            if (len(pages) != 1 or len(raw_page) > 9 or not raw_page.isascii()
                    or not raw_page.isdecimal() or int(raw_page) < 1):
                self._send_json({"error": "Invalid page"}, status=HTTPStatus.BAD_REQUEST)
                return
            page = int(raw_page)
            size = 50
            items = self.server.engine.history(
                query=query, starred_only=starred_only, limit=size + 1, offset=(page - 1) * size,
            )
            store = self.server.engine.store
            self._send_json({
                "persistent": store is not None and store.db_path is not None,
                "generation": self.server.history_generation,
                "items": items[:size], "page": page, "page_size": size, "has_more": len(items) > size,
            })
            return
        self.send_error(HTTPStatus.NOT_FOUND, "Endpoint not found")

    def do_DELETE(self) -> None:  # noqa: N802
        if not self._verify_same_origin():
            return
        parsed_url = urlparse(self.path)
        path = parsed_url.path
        if path == "/api/history":
            if not self._history_is_current():
                return
            if not parsed_url.query:
                self.server.engine.clear_history(keep_starred=True)
                self._send_json({"cleared": True})
                return
            qs = parse_qs(parsed_url.query, keep_blank_values=True)
            ids = qs.get("id", [])
            if (set(qs) != {"id"} or len(ids) != 1 or len(ids[0]) > 19
                    or not ids[0].isascii() or not ids[0].isdecimal()
                    or not 0 < int(ids[0]) < 2**63):
                self._send_json({"error": "Invalid record id"}, status=HTTPStatus.BAD_REQUEST)
                return
            record_id = int(ids[0])
            deleted = self.server.engine.delete_history_item(record_id)
            self._send_json({"deleted": deleted, "id": record_id})
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def _learning(self, goal=None):
        try:
            self._send_json(learning.summary(self.server.engine.store, goal))
        except ValueError as exc:
            self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
        except (OSError, sqlite3.Error):
            self._send_json({"error": "学习记录暂不可用"}, status=HTTPStatus.SERVICE_UNAVAILABLE)

    def _save_settings(self, body):
        if sys.platform != "win32" and body.get("launch_at_startup"):
            self._send_json({"error": "开机自启仅支持 Windows"}, status=HTTPStatus.BAD_REQUEST)
            return
        hk_sel = str(body.get("hotkey_selection", self.server.config.hotkey_selection)).strip()
        hk_inp = str(body.get("hotkey_input", self.server.config.hotkey_input)).strip()
        g1_model = str(body.get("gear1_model", self.server.config.gear1_model)).strip()
        g2_model = str(body.get("gear2_model", self.server.config.gear2_model)).strip()
        auto_copy = bool(body.get("auto_copy_gear1", self.server.config.auto_copy_gear1))
        try:
            parse_hotkey(hk_sel)
            parse_hotkey(hk_inp)
        except ValueError as exc:
            self._send_json({"error": f"热键格式无效：{exc}"}, status=HTTPStatus.BAD_REQUEST)
            return
        if not g1_model or not g2_model:
            self._send_json({"error": "模型名称不能为空"}, status=HTTPStatus.BAD_REQUEST)
            return
        cfg = self.server.config
        backup = cfg.fallback
        if "antigravity_enabled" in body or any(k.startswith("fallback_") for k in body):
            if not self._is_workbench_json():
                self._send_json({"error": "仅限本机工作台设置备用模型"}, status=HTTPStatus.FORBIDDEN)
                return
            try:
                backup = cfg.fallback.updated(body)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return
        # Keep the live models available for the engine's worker comparison.
        staged = replace(cfg)
        try:
            saved = staged.update_settings(
                hotkey_selection=hk_sel,
                hotkey_input=hk_inp,
                gear1_model=g1_model,
                gear2_model=g2_model,
                auto_copy_gear1=auto_copy,
                antigravity_enabled=body.get("antigravity_enabled", cfg.antigravity_enabled) is True,
                fallback=backup,
            )
        except (OSError, ValueError):
            self._send_json({"error": "无法保存设置，请检查配置文件和用户权限"}, status=500)
            return
        cfg.hotkey_selection = staged.hotkey_selection
        cfg.hotkey_input = staged.hotkey_input
        cfg.auto_copy_gear1 = staged.auto_copy_gear1
        cfg.antigravity_enabled = staged.antigravity_enabled
        cfg.fallback = staged.fallback
        self.server.engine.apply_model_settings(g1_model, g2_model)
        if "launch_at_startup" in body:
            try:
                saved["launch_at_startup"] = set_launch_at_startup(bool(body.get("launch_at_startup")))
            except OSError as exc:
                self._send_json({"error": f"开机自启设置失败：{exc}"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                return
        else:
            saved["launch_at_startup"] = is_launch_at_startup_enabled()
        saved.pop("fallback_key", None)
        saved.update(cfg.fallback.public())
        self._send_json({"ok": True, "settings": saved})
        return

    def do_POST(self) -> None:  # noqa: N802
        if not self._verify_same_origin():
            return
        parsed_url = urlparse(self.path)
        path = parsed_url.path
        qs = parse_qs(parsed_url.query)
        if path in ("/api/learning/today", "/api/learning/attempts"):
            from . import study
            body = self._read_json_body()
            if not self._is_workbench_json():
                self._send_json({"error": "仅限本机工作台"}, status=HTTPStatus.FORBIDDEN)
                return
            try:
                self._send_json(study.exchange(self.server.engine.store, body, write=path.endswith("/attempts")))
            except materials.Conflict as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.CONFLICT)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except (OSError, sqlite3.Error):
                self._send_json({"error": "学习进度未保存，请重试"}, status=HTTPStatus.SERVICE_UNAVAILABLE)
            return
        if path in ("/api/materials/collect", "/api/desktop/selection"):
            body = self._read_json_body()
            if (not _EXT_ORIGIN_RE.fullmatch(self.headers.get("Origin", "")) or
                    self.headers.get_content_type() != "application/json"):
                self._send_json({"error": "仅限浏览器扩展"}, status=HTTPStatus.FORBIDDEN)
                return
            if path == "/api/desktop/selection":
                text = body.get("text")
                if set(body) != {"text"} or not isinstance(text, str) or not text.strip() or len(text)>12000:
                    self._send_json({"error": "请选取 1 至 12000 个字符"}, status=400)
                elif self.server.on_selection is None:
                    self._send_json({"error": "请启动 WPF 工作台"}, status=503)
                else:
                    self.server.on_selection(text)
                    self._send_json({"sent": True})
                return
            store = self.server.engine.store
            if not store or store.db_path is None:
                self._send_json({"error": "临时模式无法收藏"}, status=HTTPStatus.SERVICE_UNAVAILABLE)
                return
            try:
                store.collect_material(body, "extension")
                # Never disclose existing entries or their contents to an extension.
                self._send_json({"saved": True})
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except (OSError, sqlite3.Error):
                self._send_json({"error": "个人材料读写失败，请重试。"}, status=HTTPStatus.SERVICE_UNAVAILABLE)
            return
        if path in ("/api/materials", "/api/materials/rate", "/api/materials/edit",
                    "/api/materials/enroll", "/api/materials/wordbooks"):
            if not self._is_workbench_json():
                self._send_json({"error": "仅限本机工作台"}, status=HTTPStatus.FORBIDDEN)
                return
            size = self._content_length()
            if size > MAX_MATERIAL_SAVE_BYTES:
                self.close_connection = True
                self._send_json({"error": f"材料请求超过 {MAX_MATERIAL_SAVE_BYTES} 字节，请缩短内容或分段保存。"},
                                status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
                return
            # The operation is inside the JSON. Check it before opening a transaction.
            body = self._read_json_body(MAX_MATERIAL_SAVE_BYTES)
            if size > MAX_JSON_BYTES and body.get("action") != "save":
                self._send_json({"error": f"此材料操作超过 {MAX_JSON_BYTES} 字节，请缩短请求内容。"},
                                status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
                return
            bound_material = path in ("/api/materials/edit", "/api/materials/enroll")
            if bound_material:
                actions = ("get", "revision", "save", "restore", "delete") if path == "/api/materials/edit" else ("enroll",)
                if (body.get("action") not in actions
                        or not isinstance(body.get("kind"), str)
                        or type(body.get("id")) is not int or body["id"] <= 0
                        or (body.get("action") != "get" and "generation" not in body)
                        or ("generation" in body and (not isinstance(body.get("base_token"), str)
                            or type(body.get("base")) is not int or body["base"] <= 0))):
                    self._send_json({"error": "缺少有效的材料版本。请重新打开材料。"}, status=HTTPStatus.BAD_REQUEST)
                    return
                if "generation" in body and body["generation"] != self.server.history_generation:
                    self._send_json({"error": "本机服务已重启，请重新打开材料。"}, status=HTTPStatus.CONFLICT)
                    return
            # Only old clients grade via the generic route without a generation.
            # The server owns one immutable engine. Its store checks version and
            # attempt count inside the same write transaction as the grade.
            action = body.get("action")
            book_write = action in ("mastery", "book_save")
            bound_book = path == "/api/materials/wordbooks"
            if bound_book and not book_write:
                self._send_json({"error": "仅支持词条掌握和收录操作。"}, status=HTTPStatus.BAD_REQUEST)
                return
            if (book_write and (bound_book or "generation" in body)
                    and body.get("generation") != self.server.history_generation):
                self._send_json({"error": "本机服务已变化，请刷新词书后重试。"}, status=HTTPStatus.CONFLICT)
                return
            strict = path == "/api/materials/rate"
            if strict and action != "rate":
                self._send_json({"error": "仅支持每日复习评分。"}, status=HTTPStatus.BAD_REQUEST)
                return
            guarded = strict or "generation" in body or "request_id" in body
            if (action in ("daily", "rate") and guarded
                    and body.get("generation") != self.server.history_generation):
                self._send_json({"error": "工作台服务已变化，请刷新复习队列后重新评分。"}, status=HTTPStatus.CONFLICT)
                return
            store = self.server.engine.store
            if not store or store.db_path is None:
                self._send_json({"error": "临时模式未启用本机数据库，无法保存或读取个人材料。"},
                                status=HTTPStatus.SERVICE_UNAVAILABLE)
                return
            try:
                result = store.material_request(body)
                if (bound_material or bound_book or action in ("daily", "rate", "wordbooks", "search")
                        or (action in ("get", "save") and body.get("editor_view") is True)
                        or (action == "library" and "id" in body and body.get("kind") != "history")):
                    result["generation"] = self.server.history_generation
                self._send_json(result)
            except materials.Conflict as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.CONFLICT)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except sqlite3.Error:
                self._send_json({"error": "个人材料读写失败，请重试。"}, status=HTTPStatus.SERVICE_UNAVAILABLE)
            return
        if path == "/api/learning":
            body = self._read_json_body()
            if self.headers.get("Origin") not in self._allowed_origins() or self.headers.get_content_type() != "application/json":
                self._send_json({"error": "仅限本机工作台"}, status=HTTPStatus.FORBIDDEN)
            else:
                self._learning(body.get("goal") if body.get("goal") is not None else 0)
            return
        if path == "/api/practice":
            body = self._read_json_body()
            if not self.headers.get("Origin") or self.headers.get_content_type() != "application/json":
                self._send_json({"error": "仅限工作台和扩展"}, status=HTTPStatus.FORBIDDEN)
                return
            try:
                self._send_json(practice.exchange(body))
            except practice.StaleProgress as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.CONFLICT)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except (OSError, sqlite3.Error):
                self._send_json({"error": "训练记录不可用"}, status=HTTPStatus.SERVICE_UNAVAILABLE)
            return
        if path == "/api/flow/catalog":
            self._send_json(flow.catalog())
            return
        if path == "/api/speech/rate":
            origin = self.headers.get("Origin", "")
            body = self._read_json_body()
            if (not origin or self.headers.get_content_type() != "application/json"
                    or set(body) != {"rate"}):
                self._send_json({"error": "仅允许同步语速"}, status=HTTPStatus.BAD_REQUEST)
                return
            try:
                save_rate(body["rate"])
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return
            except OSError:
                self._send_json({"error": "无法保存语速"}, status=HTTPStatus.SERVICE_UNAVAILABLE)
                return
            self._send_json(body)
            return
        if path in ("/api/speech", "/api/speech/warm", "/api/speech/assess"):
            # Only an explicit same-origin workbench action can use the local
            # synthesizer or spend Azure quota. Extension origins are excluded.
            body = self._read_json_body(870_000 if path == "/api/speech/assess" else 512_000)
            origin = self.headers.get("Origin")
            if (origin not in self._allowed_origins() or origin != f"http://{self.headers.get('Host')}"
                    or self.headers.get_content_type() != "application/json"):
                self._send_json({"error": "仅限本机工作台调用"}, status=HTTPStatus.FORBIDDEN)
                return
            if path == "/api/speech/assess":
                from .assessment import assess
                try:
                    self._send_json(assess(body))
                except SpeechError as exc:
                    self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return
            if path == "/api/speech/warm":
                warm_azure()
                self._send_json({"ok": True})
                return
            streaming = body.get("stream") is True and body.get("provider") == "azure"
            started = False

            def send_audio(data):
                nonlocal started
                if not started:
                    started = True
                    self.protocol_version = "HTTP/1.1"
                    self.close_connection = True
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "audio/mpeg")
                    self.send_header("Transfer-Encoding", "chunked")
                    self.send_header("Connection", "close")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")

            try:
                if streaming:
                    synthesize(body.get("text"), body.get("lang"), "azure", on_audio=send_audio)
                    try:
                        self.wfile.write(b"0\r\n\r\n")
                    except OSError:
                        pass
                    return
                options = {}
                marks = []
                if body.get("wav") is True:
                    options = {"wav": True, "rate": body.get("rate", 1), "marks": marks}
                mime, audio = synthesize(body.get("text"), body.get("lang"), body.get("provider", "local"), **options)
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return
            except SpeechError as exc:
                if started:
                    return  # Leave the chunked response incomplete so clients reject it.
                self._send_json({"error": str(exc)}, status=HTTPStatus.SERVICE_UNAVAILABLE)
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime)
            if marks:
                self.send_header("X-Word-Times", json.dumps(marks[:100], separators=(",", ":")))
            self.send_header("Content-Length", str(len(audio)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(audio)
            except OSError:
                pass  # Stopped or switched tracks during synthesis.
            return
        if path in ("/api/review", "/api/review/commit"):
            guarded = path == "/api/review/commit"
            store = self.server.engine.store
            body = self._read_json_body()
            if not self._history_is_current(required=guarded):
                return
            if store is None or (guarded and store.db_path is None):
                self._send_json({"error": "未启用本地记录"}, status=HTTPStatus.SERVICE_UNAVAILABLE)
                return
            try:
                if (guarded or "base" in body) and type(body.get("base")) is not int:
                    raise ValueError("无效的复习版本")
                if guarded and not isinstance(body.get("request_id"), str):
                    raise ValueError("缺少复习请求编号")
                revision = store.save_review(body.get("cards"), body.get("base"), body.get("request_id"))
            except materials.Conflict as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.CONFLICT)
                return
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": True, "revision": revision, "generation": self.server.history_generation})
            return
        if path == "/api/warmup":
            body = self._read_json_body()
            warm_pool = (qs.get("pool") or ["0"])[0] in ("1", "true") or bool(body.get("pool"))
            if warm_pool:
                self.server.engine.prewarm_batch_pool()
            else:
                self.server.engine.rotate_gear1_now()
            self._send_json({"ok": True, "pool": warm_pool})
            return
        if path == "/api/history/star":
            body = self._read_json_body()
            if not self._history_is_current():
                return
            rec_id = body.get("id")
            if type(rec_id) is not int or not 0 < rec_id < 2**63:
                self._send_json({"error": "Invalid record id"}, status=HTTPStatus.BAD_REQUEST)
                return
            starred = bool(body.get("starred", True))
            ok = self.server.engine.set_history_starred(rec_id, starred)
            self._send_json({"ok": ok, "id": rec_id, "starred": starred})
            return
        if path == "/api/history/commit":
            body = self._read_json_body()
            if not self._history_is_current(required=True):
                return
            action, record_id = body.get("action"), body.get("id")
            engine = self.server.engine
            if action == "clear_unstarred" and set(body) == {"action"}:
                engine.clear_history(keep_starred=True)
                ok = True
            elif type(record_id) is int and 0 < record_id < 2**63:
                if action == "star" and set(body) == {"action", "id", "starred"} and type(body["starred"]) is bool:
                    ok = engine.set_history_starred(record_id, body["starred"])
                elif action == "delete" and set(body) == {"action", "id"}:
                    ok = engine.delete_history_item(record_id)
                else:
                    self._send_json({"error": "Invalid history update"}, status=HTTPStatus.BAD_REQUEST)
                    return
            else:
                self._send_json({"error": "Invalid history update"}, status=HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"ok": ok, "generation": self.server.history_generation})
            return
        if path == "/api/settings/test-fallback":
            body = self._read_json_body()
            if not self._is_workbench_json():
                self._send_json({"error": "仅限本机工作台测试备用模型"}, status=HTTPStatus.FORBIDDEN)
                return
            if not all(isinstance(body.get(k), str) and body[k].strip()
                       for k in ("fallback_url", "fallback_model")):
                self._send_json({"error": "请先填写 API 地址和模型名称"}, status=HTTPStatus.BAD_REQUEST)
                return
            try:
                candidate = self.server.config.fallback.updated({**body, "fallback_enabled": True})
                start = time.monotonic()
                candidate.complete("Reply only with OK.", "Connection test")
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except RuntimeError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_GATEWAY)
            else:
                self._send_json({"ok": True, "duration_ms": round((time.monotonic() - start) * 1000)})
            return
        if path == "/api/settings":
            body = self._read_json_body()
            with self.server.settings_lock:
                self._save_settings(body)
            return
        if path == "/api/glossary":
            body = self._read_json_body()
            terms = body.get("terms")
            dnt = body.get("do_not_translate")
            if not isinstance(terms, dict) or not isinstance(dnt, list):
                self._send_json({"error": "Invalid glossary payload"}, status=HTTPStatus.BAD_REQUEST)
                return
            try:
                snap = self.server.engine.glossary.update(
                    terms, dnt, expected_fingerprint=body.get("fingerprint"))
            except GlossaryBusy:
                self._send_json({"error": "其他窗口正在保存术语表，请稍后核对并重试"}, status=503)
                return
            except GlossaryConflict as exc:
                current = exc.current
                self._send_json({
                    "error": "术语表已在其他窗口更改，已加载最新内容，请核对后重试",
                    "current": {"terms": current.terms, "do_not_translate": list(current.do_not_translate),
                                "fingerprint": current.fingerprint},
                }, status=409)
                return
            except ValueError:
                self._send_json({"error": "术语表格式异常，请修复 glossary.json 后重试"}, status=409)
                return
            except OSError:
                self._send_json({"error": "无法保存术语表，请检查文件权限"}, status=500)
                return
            self._send_json(
                {
                    "terms": snap.terms,
                    "do_not_translate": list(snap.do_not_translate),
                    "fingerprint": snap.fingerprint,
                }
            )
            return
        if path == "/api/translate/stream":
            self._handle_translate_stream()
            return
        if path == "/api/translate/batch":
            self._handle_translate_batch()
            return
        if path == "/api/phonetics":
            text = self._read_json_body().get("text")
            try:
                tokens = phonetics.transcribe(text if isinstance(text, str) else "")
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except phonetics.Unavailable as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.SERVICE_UNAVAILABLE)
            else:
                self._send_json({"tokens": tokens})
            return
        if path == "/api/flow":
            body = self._read_json_body()
            try:
                self._send_json(flow.analyze(
                    body.get("text"),
                    lang=body.get("lang", "en-US"),
                    focus=body.get("focus"),
                ))
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return
        if path == "/api/dictionary":
            text = self._read_json_body().get("text")
            self._send_json({"meaning": ecdict.lookup(text) if isinstance(text, str) else ""})
            return
        if path == "/api/pronunciation":
            word = self._read_json_body().get("word")
            try:
                result = pronunciation.lookup(word if isinstance(word, str) else "")
            except ValueError as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            else:
                self._send_json(result)
            return
        if path in ("/api/grammar", "/api/analyze/stream"):
            self._handle_analysis(local=path == "/api/grammar")
            return
        if path == "/api/ask/stream":
            self._handle_ask_stream()
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def _open_ndjson_stream(self) -> tuple[Callable[[dict], None], Callable[[], bool]]:
        self.send_response(int(HTTPStatus.OK))
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self._send_cors_headers()
        self.end_headers()

        write_lock = threading.Lock()
        client_disconnected = threading.Event()
        last_write = time.monotonic()

        def _write_event(obj: dict) -> None:
            nonlocal last_write
            if client_disconnected.is_set():
                return
            line = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
            with write_lock:
                try:
                    self.wfile.write(line)
                    self.wfile.flush()
                    last_write = time.monotonic()
                except OSError:
                    client_disconnected.set()

        def disconnected() -> bool:
            if client_disconnected.is_set():
                return True
            idle = time.monotonic() - last_write
            probe = idle >= 1.0
            if not probe and idle >= 0.05:
                # After the request body, readability can signal an aborted fetch.
                # Probe with a write since half-closed clients may still be listening.
                try:
                    probe = bool(select.select([self.connection], [], [], 0)[0])
                except (ValueError, OSError):
                    # Descriptors outside select's range retain the idle heartbeat.
                    pass
            if probe:
                _write_event({"type": "ping"})
            return client_disconnected.is_set()

        return _write_event, disconnected

    def _handle_analysis(self, *, local: bool) -> None:
        body = self._read_json_body()
        text = str(body.get("text", "")).strip()
        translation = str(body.get("translation", "") or "").strip()
        direction = str(body.get("direction", "auto"))
        if direction not in ("auto", "zh2en", "en2zh"):
            direction = "auto"
        if not text:
            self._send_json({"error": "待解读内容不能为空"}, status=HTTPStatus.BAD_REQUEST)
            return
        if len(text) > MAX_TUTOR_CHARS or len(translation) > MAX_TUTOR_CHARS:
            self._send_json({"error": f"语法解读单次最多支持 {MAX_TUTOR_CHARS} 字"}, status=HTTPStatus.BAD_REQUEST)
            return

        if local:
            target = pick_analysis_target(text, translation, direction)
            if not re.search("[a-zA-Z]", target):
                self._send_json({"error": "请输入英文，或先将中文译成英文。"}, status=HTTPStatus.BAD_REQUEST)
                return
            try:
                sentences = grammar.analyze(target)
                if "tree_index" in body:
                    index = body["tree_index"]
                    if type(index) is not int or not 0 <= index < len(sentences):
                        self._send_json({"error": "请选择有效的句子。"}, status=HTTPStatus.BAD_REQUEST)
                        return
                    tree = grammar.parse_tree(sentences[index]["tokens"])
                    self._send_json({"tree": tree})
                    return
            except grammar.Unavailable as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.SERVICE_UNAVAILABLE)
            else:
                self._send_json({"sentences": sentences})
            return

        write_event, disconnected = self._open_ndjson_stream()
        try:
            res = self.server.engine.analyze(
                text,
                translation=translation,
                direction_override=direction,
                on_delta=lambda partial: write_event({"type": "delta", "text": partial}),
                is_cancelled=disconnected,
                bypass_cache=bool(body.get("bypass_cache", False)),
            )
            write_event(
                {
                    "type": "result",
                    "result": {
                        "target_text": res.source_text,
                        "markdown": res.translation,
                        "model": res.model,
                        "duration_ms": res.duration_ms,
                        "cached": res.cached,
                    },
                }
            )
        except Exception as exc:
            write_event({"type": "error", "error": str(exc)})

    def _handle_ask_stream(self) -> None:
        body = self._read_json_body()
        context = str(body.get("context", "")).strip()
        question = str(body.get("question", "")).strip()
        translation = str(body.get("translation", "") or "").strip()
        raw_history = body.get("history")
        history = [h for h in raw_history if isinstance(h, dict)] if isinstance(raw_history, list) else []
        if not context or not question:
            self._send_json({"error": "原文上下文与问题均不能为空"}, status=HTTPStatus.BAD_REQUEST)
            return
        if len(context) > MAX_TUTOR_CHARS or len(translation) > MAX_TUTOR_CHARS or len(question) > 2000:
            self._send_json({"error": "上下文或问题过长"}, status=HTTPStatus.BAD_REQUEST)
            return

        write_event, disconnected = self._open_ndjson_stream()
        try:
            res = self.server.engine.ask(
                context,
                question,
                translation=translation,
                history=history,
                on_delta=lambda partial: write_event({"type": "delta", "text": partial}),
                is_cancelled=disconnected,
            )
            write_event(
                {
                    "type": "result",
                    "result": {
                        "question": res["question"],
                        "answer": res["answer"],
                        "model": res["model"],
                        "duration_ms": res["duration_ms"],
                    },
                }
            )
        except Exception as exc:
            write_event({"type": "error", "error": str(exc)})

    def _handle_translate_stream(self) -> None:
        if self._content_length() > MAX_JSON_BYTES:
            self.close_connection = True
            self._send_json({"error": f"翻译请求超过 {MAX_JSON_BYTES} 字节（含 UTF-8 编码和 JSON 转义），请分段翻译。"},
                            status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            return
        body = self._read_json_body()
        text = str(body.get("text", "")).strip()
        gear = 2 if int(body.get("gear", 1)) == 2 else 1
        direction = str(body.get("direction", "auto"))
        if direction not in ("auto", "zh2en", "en2zh"):
            direction = "auto"
        bypass_cache = bool(body.get("bypass_cache", False))

        if not text:
            self._send_json({"error": "待翻译内容不能为空"}, status=HTTPStatus.BAD_REQUEST)
            return

        _write_event, disconnected = self._open_ndjson_stream()
        try:
            res = self.server.engine.translate(
                text,
                gear=gear,
                direction_override=direction,
                on_delta=lambda partial: _write_event({"type": "delta", "gear": gear, "text": partial}),
                is_cancelled=disconnected,
                bypass_cache=bypass_cache,
            )
            _write_event(
                {
                    "type": "result",
                    "result": {
                        "source_text": res.source_text,
                        "direction": res.direction,
                        "gear": res.gear,
                        "model": res.model,
                        "raw_output": res.raw_output,
                        "translation": res.translation,
                        "naming_suggestions": list(res.naming_suggestions),
                        "variants": list(res.variants),
                        "note": res.note,
                        "duration_ms": res.duration_ms,
                        "cached": res.cached,
                        "is_markdown": res.is_markdown,
                    },
                }
            )
        except Exception as exc:
            _write_event({"type": "error", "error": str(exc)})

    def _handle_translate_batch(self) -> None:
        body = self._read_json_body()
        raw_items = body.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            self._send_json({"error": "items 必须为非空数组"}, status=HTTPStatus.BAD_REQUEST)
            return
        if len(raw_items) > 15 or sum(len(str(item.get("text", ""))) for item in raw_items
                                      if isinstance(item, dict)) > 3800:
            self._send_json({"error": "网页单次最多翻译 15 段、3800 字符"}, status=HTTPStatus.BAD_REQUEST)
            return

        direction = str(body.get("direction", "auto"))
        if direction not in ("auto", "zh2en", "en2zh"):
            direction = "auto"
        bypass_cache = bool(body.get("bypass_cache", False))

        items = [item for item in raw_items if isinstance(item, dict) and str(item.get("text", "")).strip()]
        if not items:
            self._send_json({"error": "待翻译段落不能为空"}, status=HTTPStatus.BAD_REQUEST)
            return

        _write_event, disconnected = self._open_ndjson_stream()
        try:
            done_items = self.server.engine.translate_batch(
                items,
                direction_override=direction,
                on_item=lambda item_res: _write_event({"type": "item", "item": item_res}),
                on_partial=lambda part_res: _write_event({"type": "partial", "partial": part_res}),
                is_cancelled=disconnected,
                bypass_cache=bypass_cache,
                record_history=False,
            )
            _write_event({"type": "done", "total": len(done_items)})
        except Exception as exc:
            _write_event({"type": "error", "error": str(exc)})


class WorkbenchServer:
    """Lifecycle manager for the localhost TranslateCraft Web Workbench server."""

    def __init__(
        self,
        config: AppConfig,
        engine: TranslationEngine,
        port: int | None = None,
        icon_path: Path | None = None,
        on_selection: Callable[[str], None] | None = None,
    ) -> None:
        self.config = config
        self.engine = engine
        self._on_selection = on_selection
        self._requested_port = config.web_port if port is None else port
        self._icon_path = icon_path or (Path.home() / ".translatecraft" / "translatecraft.ico")
        self._httpd: _WorkbenchHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        if self._httpd is None:
            return 0
        return int(self._httpd.server_port)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> str:
        """Bind to ``127.0.0.1`` and start serving in a daemon thread."""
        if not self._icon_path.exists():
            generate_tray_icon_file(self._icon_path)
        candidates = workbench_ports(self._requested_port)
        # Retain an OS-assigned port as a last resort for the desktop and standalone UI.
        for port in (*candidates, 0) if self._requested_port else candidates:
            try:
                self._httpd = _WorkbenchHTTPServer(
                    ("127.0.0.1", port), self.config, self.engine, self._icon_path)
                break
            except OSError as exc:
                if not port:
                    raise OSError("本机工作台无法监听，请检查端口占用和本机网络权限后重试") from exc

        self._httpd.requested_port = self._requested_port
        self._httpd.on_selection = self._on_selection
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="tc-workbench-http",
            daemon=True,
        )
        self._thread.start()
        return self.url

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
