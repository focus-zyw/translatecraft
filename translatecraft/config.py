"""Configuration, Codex CLI path discovery, and hot-reloading glossary."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field, replace
import errno
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time

from .fallback import Fallback


def _publish_json(path: Path, payload: dict) -> None:
    """Each publisher owns its staging file, including across processes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                       prefix=path.name + ".", suffix=".tmp", delete=False)
    try:
        with temp:
            json.dump(payload, temp, ensure_ascii=False, indent=2)
            temp.write("\n")
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def project_root() -> Path:
    """Return the TranslateCraft repository root directory."""
    return Path(__file__).resolve().parent.parent


def _settings_root() -> Path:
    """Keep checkout settings beside the source and installed settings per user."""
    root = project_root()
    if root.name.lower() in {"site-packages", "dist-packages"} or any(root.glob("translatecraft-*.dist-info")):
        return Path.home() / ".translatecraft"
    return root


class ConfigError(ValueError):
    """Safe to display without disclosing configuration values."""

    def __init__(self, path, reason):
        super().__init__(f"{path}：{reason}。请保留原文件，修复或用已知有效的备份还原后重试。")


def _read_config(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        if path.is_symlink():
            raise ConfigError(path, "配置文件链接失效") from None
        return None
    except OSError:
        raise ConfigError(path, "无法读取配置，请检查路径和权限") from None
    except json.JSONDecodeError as exc:
        raise ConfigError(path, f"JSON 格式错误（第 {exc.lineno} 行，第 {exc.colno} 列）") from None
    except (ValueError, RecursionError):
        raise ConfigError(path, "请检查 UTF-8 编码及 JSON 格式") from None
    if not isinstance(data, dict):
        raise ConfigError(path, "配置必须是 JSON 对象")
    for name in ("web_port", "cache_size", "max_turns_before_rotate", "gear2_idle_seconds",
                 "batch_concurrency", "batch_idle_seconds"):
        if name in data:
            try:
                if type(data[name]) not in (int, str):
                    raise ValueError
                int(data[name])
            except ValueError:
                raise ConfigError(path, f"{name} 必须是整数") from None
    for name in ("auto_copy_gear1", "antigravity_enabled"):
        if name in data and type(data[name]) is not bool:
            raise ConfigError(path, f"{name} 必须是 true 或 false")
    for name in ("db_path", "codex_path", "hotkey_selection", "hotkey_input",
                 "gear1_model", "gear2_model", "gear1_effort", "gear2_effort"):
        if name in data and (not isinstance(data[name], str) or "\0" in data[name]):
            raise ConfigError(path, f"{name} 必须是有效文本")
    return data


def check_config() -> str:
    path = _settings_root() / "config.json"
    if _read_config(path) is None:
        return f"{path} 不存在，将使用默认配置。"
    return f"{path} 配置格式检查通过。"


_DEFAULT_MODEL = "gpt-6.2-sol"
_DEFAULT_GEAR1_EFFORT = "low"
_DEFAULT_GEAR2_EFFORT = "medium"


@dataclass(slots=True)
class AppConfig:
    """Runtime configuration loaded from ``config.json``."""

    codex_path: str = ""
    hotkey_selection: str = "Alt+Q"
    hotkey_input: str = "Alt+Shift+Q"
    gear1_model: str = _DEFAULT_MODEL
    gear1_effort: str = _DEFAULT_GEAR1_EFFORT
    gear2_model: str = _DEFAULT_MODEL
    gear2_effort: str = _DEFAULT_GEAR2_EFFORT
    max_turns_before_rotate: int = 16
    gear2_idle_seconds: int = 600
    batch_concurrency: int = 2
    batch_idle_seconds: int = 300
    cache_size: int = 256
    auto_copy_gear1: bool = False
    web_port: int = 18765
    db_path: Path | None = None
    config_path: Path = field(default_factory=lambda: _settings_root() / "config.json")
    glossary_path: Path = field(default_factory=lambda: _settings_root() / "glossary.json")
    fallback: Fallback = field(default_factory=Fallback)
    antigravity_enabled: bool = False

    @classmethod
    def load(
        cls,
        config_path: Path | None = None,
        glossary_path: Path | None = None,
        db_path: Path | None | bool = True,
    ) -> AppConfig:
        """Load configuration from JSON, falling back to defaults for omitted fields."""
        cfg_file = config_path or (_settings_root() / "config.json")
        gls_file = glossary_path or (cfg_file.parent / "glossary.json")
        raw = _read_config(cfg_file) or {}
        resolved_db: Path | None
        if db_path is True:
            raw_db = str(raw.get("db_path", "")).strip()
            resolved_db = (
                Path(os.path.expandvars(raw_db)).expanduser()
                if raw_db
                else (Path.home() / ".translatecraft" / "translatecraft.db")
            )
        elif db_path is False or db_path is None:
            resolved_db = None
        else:
            resolved_db = Path(db_path)

        legacy_backend = "agy_path" in raw and "codex_path" not in raw
        gear1_model = str(raw.get("gear1_model") or _DEFAULT_MODEL)
        gear2_model = str(raw.get("gear2_model") or _DEFAULT_MODEL)
        migrate_gear1 = legacy_backend or gear1_model.startswith("gemini-")
        migrate_gear2 = legacy_backend or gear2_model.startswith("gemini-")

        return cls(
            codex_path=str(raw.get("codex_path", "")),
            hotkey_selection=str(raw.get("hotkey_selection", "Alt+Q")),
            hotkey_input=str(raw.get("hotkey_input", "Alt+Shift+Q")),
            gear1_model=_DEFAULT_MODEL if migrate_gear1 else gear1_model,
            gear1_effort=_DEFAULT_GEAR1_EFFORT if migrate_gear1 else str(raw.get("gear1_effort", _DEFAULT_GEAR1_EFFORT)),
            gear2_model=_DEFAULT_MODEL if migrate_gear2 else gear2_model,
            gear2_effort=_DEFAULT_GEAR2_EFFORT if migrate_gear2 else str(raw.get("gear2_effort", _DEFAULT_GEAR2_EFFORT)),
            max_turns_before_rotate=max(1, int(raw.get("max_turns_before_rotate", 16))),
            gear2_idle_seconds=max(30, int(raw.get("gear2_idle_seconds", 600))),
            batch_concurrency=max(1, min(4, int(raw.get("batch_concurrency", 2)))),
            batch_idle_seconds=max(30, int(raw.get("batch_idle_seconds", 300))),
            cache_size=max(16, int(raw.get("cache_size", 256))),
            auto_copy_gear1=bool(raw.get("auto_copy_gear1", False)),
            web_port=max(1024, min(65535, int(raw.get("web_port", 18765)))),
            db_path=resolved_db,
            config_path=cfg_file,
            glossary_path=gls_file,
            fallback=Fallback.load(cfg_file),
            antigravity_enabled=raw.get("antigravity_enabled") is True,
        )

    def update_settings(
        self,
        *,
        hotkey_selection: str | None = None,
        hotkey_input: str | None = None,
        gear1_model: str | None = None,
        gear2_model: str | None = None,
        auto_copy_gear1: bool | None = None,
        antigravity_enabled: bool | None = None,
        fallback: Fallback | None = None,
    ) -> dict:
        """Publish runtime changes only after both settings files are saved."""
        changes = {}
        for name, value in (("hotkey_selection", hotkey_selection), ("hotkey_input", hotkey_input),
                            ("gear1_model", gear1_model), ("gear2_model", gear2_model)):
            if value is not None and value.strip():
                changes[name] = value.strip()
        if auto_copy_gear1 is not None:
            changes["auto_copy_gear1"] = bool(auto_copy_gear1)
        if antigravity_enabled is not None:
            changes["antigravity_enabled"] = antigravity_enabled

        previous = _read_config(self.config_path)
        existing = dict(previous or {})
        existing.pop("agy_path", None)
        # The workbench cannot edit these fields. Keep changes made on disk
        # since startup, while still seeding defaults for a new config.
        for name in ("codex_path", "gear1_effort", "gear2_effort", "max_turns_before_rotate",
                     "gear2_idle_seconds", "cache_size", "web_port"):
            existing.setdefault(name, getattr(self, name))
        existing.update(
            {
                "antigravity_enabled": self.antigravity_enabled,
                "hotkey_selection": self.hotkey_selection,
                "hotkey_input": self.hotkey_input,
                "gear1_model": self.gear1_model,
                "gear2_model": self.gear2_model,
                "auto_copy_gear1": self.auto_copy_gear1,
            }
        )
        existing.update(changes)
        _publish_json(self.config_path, existing)
        if fallback is not None and fallback != self.fallback:
            try:
                fallback.save(self.config_path)
            except (OSError, ValueError):
                # Avoid undoing another instance's intervening settings change.
                if json.loads(self.config_path.read_text(encoding="utf-8")) == existing:
                    if previous is None:
                        self.config_path.unlink()
                    else:
                        _publish_json(self.config_path, previous)
                raise
            self.fallback = fallback
        for name, value in changes.items():
            setattr(self, name, value)
        return existing


def resolve_codex_path(configured_path: str = "") -> str:
    """Find Codex on PATH or in the Windows desktop installation."""
    if configured_path.strip():
        path = Path(os.path.expandvars(configured_path.strip())).expanduser()
        if path.is_file():
            return str(path.resolve())
        raise FileNotFoundError(f"config.json 中的 codex_path 无效：{path}")

    found = shutil.which("codex.exe") or shutil.which("codex")
    if found:
        return str(Path(found).absolute())

    if os.name == "nt":
        try:
            packages = subprocess.run(
                [
                    "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                    "Get-AppxPackage -Name OpenAI.Codex | Select-Object -ExpandProperty InstallLocation",
                ],
                capture_output=True,
                text=True,
                errors="replace",
                timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except (OSError, subprocess.TimeoutExpired):
            packages = None
        if packages is not None and packages.returncode == 0:
            for location in packages.stdout.splitlines():
                path = Path(location.strip()) / "app" / "resources" / "codex.exe"
                if path.is_file():
                    return str(path)

    raise FileNotFoundError("未找到 Codex CLI。请安装 Codex，或在 config.json 的 codex_path 中指定路径。")


@dataclass(frozen=True, slots=True)
class GlossarySnapshot:
    """Immutable point-in-time glossary data and fingerprint."""

    terms: dict[str, str]
    do_not_translate: tuple[str, ...]
    fingerprint: str
    warning: str = ""

    def prompt_terms(self) -> dict[str, str]:
        """Match local lookup precedence without discarding editable mappings."""
        keep = {term.lower() for term in self.do_not_translate}
        return {src: tgt for src, tgt in self.terms.items() if src.lower() not in keep}

    def format_summary(self) -> str:
        """Format full glossary instructions for session warmup or prompt injection."""
        lines: list[str] = []
        terms = self.prompt_terms()
        if terms:
            pairs = "; ".join(f"{src} -> {tgt}" for src, tgt in terms.items())
            lines.append(f"Glossary terms: {pairs}")
        if self.do_not_translate:
            lines.append(f"Keep untranslated: {', '.join(self.do_not_translate)}")
        return "\n".join(lines)

    def format_hint_for_text(self, text: str) -> str:
        """Return matching glossary terms for the input text (or concise summary if small)."""
        lowered = text.lower()
        terms = self.prompt_terms()
        matched_terms = [
            f"{src} -> {tgt}"
            for src, tgt in terms.items()
            if src.lower() in lowered or tgt.lower() in lowered
        ]
        matched_keep = [term for term in self.do_not_translate if term.lower() in lowered]

        parts: list[str] = []
        if matched_terms:
            parts.append("Mandatory glossary: " + "; ".join(matched_terms))
        elif len(self.terms) <= 20 and terms:
            parts.append(
                "Glossary: " + "; ".join(f"{src} -> {tgt}" for src, tgt in terms.items())
            )
        if matched_keep:
            parts.append("Do not translate: " + ", ".join(matched_keep))
        return "\n".join(parts)


class GlossaryConflict(Exception):
    """A full replacement was based on an outdated glossary."""

    def __init__(self, current: GlossarySnapshot):
        super().__init__("Glossary changed")
        self.current = current


class GlossaryBusy(OSError):
    """A different process is still publishing this glossary."""


@contextmanager
def _glossary_writer(path: Path):
    # Lock a stable sibling, never the JSON inode replaced by _publish_json.
    # Closing the handle releases the OS lock even if the writer exits abruptly.
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(path.name + ".lock").open("a+b") as handle:
        deadline = time.monotonic() + 3
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                if time.monotonic() >= deadline:
                    raise GlossaryBusy from exc
                time.sleep(0.025)
        yield


class GlossaryUnavailable(ValueError):
    """An existing glossary cannot be used and no validated snapshot is available."""


class HotReloadGlossary:
    """Thread-safe glossary loader that reloads automatically when ``glossary.json`` changes."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._last_stamp: tuple[int, ...] | None = None
        self._snapshot = GlossarySnapshot(terms={}, do_not_translate=(), fingerprint="empty")

    @staticmethod
    def _validate(terms, keep):
        if not isinstance(terms, dict) or not isinstance(keep, list):
            raise ValueError("Invalid glossary structure")
        for value in (*terms, *terms.values(), *keep):
            if not isinstance(value, str) or not value.strip():
                raise ValueError("Invalid glossary entry")
            value.encode("utf-8")

    def _read_payload(self) -> dict:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except RecursionError:
            raise ValueError("Invalid glossary structure") from None
        if not isinstance(payload, dict):
            raise ValueError("Invalid glossary structure")
        self._validate(payload.get("terms", {}), payload.get("do_not_translate", []))
        return payload

    def _unavailable(self) -> GlossarySnapshot:
        if self._snapshot.fingerprint == "empty":
            raise GlossaryUnavailable("无法读取术语表，请检查 glossary.json 的权限和格式后重试。") from None
        return replace(self._snapshot, warning="术语表读取失败，沿用上次有效内容。请检查 glossary.json 后刷新。")

    def snapshot(self) -> GlossarySnapshot:
        """Never turn an unreadable glossary into a cacheable empty prompt."""
        with self._lock:
            try:
                stat = self.path.stat()
            except FileNotFoundError:
                if self.path.is_symlink():
                    return self._unavailable()
                self._last_stamp = None
                self._snapshot = GlossarySnapshot(terms={}, do_not_translate=(), fingerprint="empty")
                return self._snapshot
            except OSError:
                return self._unavailable()

            stamp = (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, stat.st_ino)
            if self._last_stamp != stamp:
                try:
                    self._snapshot = self._from_payload(self._read_payload())
                except (OSError, ValueError):
                    return self._unavailable()
                self._last_stamp = stamp
            return self._snapshot

    @staticmethod
    def _from_payload(payload: dict) -> GlossarySnapshot:
        raw_terms = payload.get("terms") or {}
        terms = {
            str(k).strip(): str(v).strip()
            for k, v in raw_terms.items()
            if str(k).strip() and str(v).strip()
        }
        raw_keep = payload.get("do_not_translate") or []
        keep = tuple(str(item).strip() for item in raw_keep if str(item).strip())
        canonical = json.dumps(
            {"terms": terms, "do_not_translate": keep},
            ensure_ascii=False,
            sort_keys=True,
        )
        fp = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
        return GlossarySnapshot(terms=terms, do_not_translate=keep, fingerprint=fp)

    def update(self, terms: dict[str, str], do_not_translate: list[str], *,
               expected_fingerprint: str | None = None) -> GlossarySnapshot:
        """Atomically persist updated glossary terms and refresh the in-memory snapshot."""
        self._validate(terms, do_not_translate)
        clean_terms = {
            str(k).strip(): str(v).strip()
            for k, v in terms.items()
            if str(k).strip() and str(v).strip()
        }
        seen: set[str] = set()
        clean_keep: list[str] = []
        for item in do_not_translate:
            cleaned = str(item).strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                clean_keep.append(cleaned)

        with self._lock, _glossary_writer(self.path):
            notes = "在此添加固定术语译法（保存即热生效，无需重启应用）"
            try:
                existing = self._read_payload()
            except FileNotFoundError:
                if self.path.is_symlink():
                    raise
                existing = {}
                current = GlossarySnapshot(terms={}, do_not_translate=(), fingerprint="empty")
            else:
                current = self._from_payload(existing)
            if expected_fingerprint is not None and current.fingerprint != expected_fingerprint:
                self._last_stamp = None
                self._snapshot = current
                raise GlossaryConflict(current)
            if isinstance(existing.get("notes"), str) and existing["notes"].strip():
                notes = existing["notes"]

            payload = {
                "notes": notes,
                "terms": clean_terms,
                "do_not_translate": clean_keep,
            }
            _publish_json(self.path, payload)
            # Another instance may have replaced our file before a post-write stat.
            self._last_stamp = None
            self._snapshot = self._from_payload(payload)
            return self._snapshot
