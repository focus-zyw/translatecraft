"""Localhost-only HTTP + NDJSON streaming server for TranslateCraft Web Workbench."""

from __future__ import annotations

from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import shutil
import subprocess
import threading
from urllib.parse import parse_qs, urlparse
import webbrowser

from . import __version__
from .engine import TranslationEngine
from .config import AppConfig
from .win32_integration import (
    generate_tray_icon_file,
    is_launch_at_startup_enabled,
    parse_hotkey,
    set_launch_at_startup,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_TUTOR_CHARS = 6000
_EXT_ORIGIN_RE = re.compile(r"^(?:chrome-extension|moz-extension|extension)://[a-zA-Z0-9._-]+$")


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
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        config: AppConfig,
        engine: TranslationEngine,
        icon_path: Path,
    ) -> None:
        self.config = config
        self.engine = engine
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

    def _send_json(self, payload: object, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(int(status))
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._send_cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, content_type: str | None = None) -> None:
        if not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        data = path.read_bytes()
        ctype = content_type or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        if ctype.startswith(("text/", "application/javascript")):
            ctype = f"{ctype}; charset=utf-8"
        self.send_response(int(HTTPStatus.OK))
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _read_json_body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return {}
        if length <= 0 or length > 512_000:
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
        if path == "/api/status":
            state, detail = self.server.engine.status_snapshot()
            self._send_json(
                {
                    "state": state,
                    "detail": detail,
                    "version": __version__,
                    "gear1_model": self.server.config.gear1_model,
                    "gear2_model": self.server.config.gear2_model,
                    "hotkey_selection": self.server.config.hotkey_selection,
                    "hotkey_input": self.server.config.hotkey_input,
                    "auto_copy_gear1": self.server.config.auto_copy_gear1,
                    "port": self.server.server_port,
                }
            )
            return
        if path == "/api/settings":
            cfg = self.server.config
            self._send_json(
                {
                    "hotkey_selection": cfg.hotkey_selection,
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
            snap = self.server.engine.glossary.snapshot()
            self._send_json(
                {
                    "terms": snap.terms,
                    "do_not_translate": list(snap.do_not_translate),
                    "fingerprint": snap.fingerprint,
                }
            )
            return
        if path == "/api/history":
            query = (qs.get("q") or [""])[0]
            starred_only = (qs.get("starred") or ["0"])[0] in ("1", "true", "yes")
            self._send_json(
                {
                    "items": self.server.engine.history(
                        query=query,
                        starred_only=starred_only,
                        limit=50,
                    )
                }
            )
            return
        self.send_error(HTTPStatus.NOT_FOUND, "Endpoint not found")

    def do_DELETE(self) -> None:  # noqa: N802
        if not self._verify_same_origin():
            return
        parsed_url = urlparse(self.path)
        path = parsed_url.path
        qs = parse_qs(parsed_url.query)
        if path == "/api/history":
            raw_id = (qs.get("id") or [""])[0].strip()
            if raw_id.isdigit():
                deleted = self.server.engine.delete_history_item(int(raw_id))
                self._send_json({"deleted": deleted, "id": int(raw_id)})
            else:
                self.server.engine.clear_history(keep_starred=True)
                self._send_json({"cleared": True})
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:  # noqa: N802
        if not self._verify_same_origin():
            return
        parsed_url = urlparse(self.path)
        path = parsed_url.path
        qs = parse_qs(parsed_url.query)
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
            rec_id = body.get("id")
            if not isinstance(rec_id, int):
                self._send_json({"error": "Invalid record id"}, status=HTTPStatus.BAD_REQUEST)
                return
            starred = bool(body.get("starred", True))
            ok = self.server.engine.set_history_starred(rec_id, starred)
            self._send_json({"ok": ok, "id": rec_id, "starred": starred})
            return
        if path == "/api/settings":
            body = self._read_json_body()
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
            self.server.engine.apply_model_settings(g1_model, g2_model)
            saved = self.server.config.update_settings(
                hotkey_selection=hk_sel,
                hotkey_input=hk_inp,
                gear1_model=g1_model,
                gear2_model=g2_model,
                auto_copy_gear1=auto_copy,
            )
            if "launch_at_startup" in body:
                try:
                    saved["launch_at_startup"] = set_launch_at_startup(bool(body.get("launch_at_startup")))
                except OSError as exc:
                    self._send_json({"error": f"开机自启设置失败：{exc}"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                    return
            else:
                saved["launch_at_startup"] = is_launch_at_startup_enabled()
            self._send_json({"ok": True, "settings": saved})
            return
        if path == "/api/glossary":
            body = self._read_json_body()
            terms = body.get("terms")
            dnt = body.get("do_not_translate")
            if not isinstance(terms, dict) or not isinstance(dnt, list):
                self._send_json({"error": "Invalid glossary payload"}, status=HTTPStatus.BAD_REQUEST)
                return
            snap = self.server.engine.glossary.update(terms, [str(x) for x in dnt])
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
        if path == "/api/analyze/stream":
            self._handle_analyze_stream()
            return
        if path == "/api/ask/stream":
            self._handle_ask_stream()
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def _open_ndjson_stream(self) -> tuple[Callable[[dict], None], threading.Event]:
        self.send_response(int(HTTPStatus.OK))
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self._send_cors_headers()
        self.end_headers()

        write_lock = threading.Lock()
        client_disconnected = threading.Event()

        def _write_event(obj: dict) -> None:
            if client_disconnected.is_set():
                return
            line = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
            with write_lock:
                try:
                    self.wfile.write(line)
                    self.wfile.flush()
                except OSError:
                    client_disconnected.set()

        return _write_event, client_disconnected

    def _handle_analyze_stream(self) -> None:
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

        write_event, disconnected = self._open_ndjson_stream()
        try:
            res = self.server.engine.analyze(
                text,
                translation=translation,
                direction_override=direction,
                on_delta=lambda partial: write_event({"type": "delta", "text": partial}),
                is_cancelled=disconnected.is_set,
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
                is_cancelled=disconnected.is_set,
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

        self.send_response(int(HTTPStatus.OK))
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self._send_cors_headers()
        self.end_headers()

        write_lock = threading.Lock()
        client_disconnected = threading.Event()

        def _write_event(obj: dict) -> None:
            if client_disconnected.is_set():
                return
            line = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
            with write_lock:
                try:
                    self.wfile.write(line)
                    self.wfile.flush()
                except OSError:
                    client_disconnected.set()

        try:
            res = self.server.engine.translate(
                text,
                gear=gear,
                direction_override=direction,
                on_delta=lambda partial: _write_event({"type": "delta", "gear": gear, "text": partial}),
                is_cancelled=client_disconnected.is_set,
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
        if len(raw_items) > 60:
            self._send_json({"error": "单次批量翻译最多支持 60 个段落"}, status=HTTPStatus.BAD_REQUEST)
            return

        direction = str(body.get("direction", "auto"))
        if direction not in ("auto", "zh2en", "en2zh"):
            direction = "auto"
        bypass_cache = bool(body.get("bypass_cache", False))

        items = [item for item in raw_items if isinstance(item, dict) and str(item.get("text", "")).strip()]
        if not items:
            self._send_json({"error": "待翻译段落不能为空"}, status=HTTPStatus.BAD_REQUEST)
            return

        self.send_response(int(HTTPStatus.OK))
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self._send_cors_headers()
        self.end_headers()

        write_lock = threading.Lock()
        client_disconnected = threading.Event()

        def _write_event(obj: dict) -> None:
            if client_disconnected.is_set():
                return
            line = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
            with write_lock:
                try:
                    self.wfile.write(line)
                    self.wfile.flush()
                except OSError:
                    client_disconnected.set()

        try:
            done_items = self.server.engine.translate_batch(
                items,
                direction_override=direction,
                on_item=lambda item_res: _write_event({"type": "item", "item": item_res}),
                on_partial=lambda part_res: _write_event({"type": "partial", "partial": part_res}),
                is_cancelled=client_disconnected.is_set,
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
    ) -> None:
        self.config = config
        self.engine = engine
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
        try:
            self._httpd = _WorkbenchHTTPServer(
                ("127.0.0.1", self._requested_port),
                self.config,
                self.engine,
                self._icon_path,
            )
        except OSError:
            self._httpd = _WorkbenchHTTPServer(
                ("127.0.0.1", 0),
                self.config,
                self.engine,
                self._icon_path,
            )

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
