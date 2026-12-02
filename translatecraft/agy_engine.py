"""Persistent Antigravity CLI (agy.exe) stream-json worker pool and orchestrator."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import threading
import time

from .cache import TranslationCache, TranslationResult
from .config import AppConfig, HotReloadGlossary, resolve_agy_path
from .storage import TranslationStore
from .prompts import (
    build_batch_turn_prompt,
    build_gear1_turn_prompt,
    build_gear2_turn_prompt,
    build_warmup_prompt,
    detect_direction,
    is_markdown_text,
    is_short_concept,
    parse_batch_output,
    parse_batch_streaming,
    parse_gear1_output,
    parse_gear2_output,
    protect_code_fences,
    restore_code_fences,
    strip_spurious_markdown_fence,
)

StatusCallback = Callable[[str, str], None]
DeltaCallback = Callable[[str], None]
CancelCheck = Callable[[], bool]


class WorkerStreamError(RuntimeError):
    """Raised when the underlying agy.exe stream-json process fails or exits unexpectedly."""


class AgyStreamWorker:
    """Single long-lived ``agy.exe`` process communicating via NDJSON ``stream-json``."""

    def __init__(
        self,
        agy_path: str,
        model: str,
        effort: str,
        gear: int,
        sandbox_dir: Path,
    ) -> None:
        self.agy_path = agy_path
        self.model = model
        self.effort = effort
        self.gear = gear
        self.sandbox_dir = sandbox_dir
        self.lock = threading.Lock()
        self.user_turns = 0
        self.warmed = False
        self.closed = False
        self.proc: subprocess.Popen[str] | None = None
        self._stderr_tail: list[str] = []
        self._stderr_lock = threading.Lock()

    def _build_command(self) -> list[str]:
        settings_json = json.dumps(
            {
                "permissions": {
                    "deny": ["command(*)", "write_file(*)", "edit_file(*)"],
                }
            },
            separators=(",", ":"),
        )
        cmd = [
            self.agy_path,
            "--model",
            self.model,
        ]
        # Model slugs with explicit effort suffixes (e.g. -low/-high) conflict with a differing --effort flag.
        has_effort_suffix = self.model.endswith(("-low", "-medium", "-high", "-xhigh", "-max"))
        if self.effort.strip() and not has_effort_suffix:
            cmd.extend(["--effort", self.effort.strip()])
        cmd.extend(
            [
                "--disable-slash-commands",
                "--settings",
                settings_json,
                "--input-format",
                "stream-json",
                "--output-format",
                "stream-json",
            ]
        )
        return cmd

    def _drain_stderr(self, proc: subprocess.Popen[str]) -> None:
        if proc.stderr is None:
            return
        try:
            for line in proc.stderr:
                clean = line.strip()
                if not clean:
                    continue
                with self._stderr_lock:
                    self._stderr_tail.append(clean)
                    if len(self._stderr_tail) > 20:
                        self._stderr_tail.pop(0)
        except OSError:
            pass

    def _recent_stderr(self) -> str:
        with self._stderr_lock:
            return " | ".join(self._stderr_tail[-5:])

    def start(self) -> None:
        """Spawn the background ``agy.exe`` child process without opening a console window."""
        self.sandbox_dir.mkdir(parents=True, exist_ok=True)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.proc = subprocess.Popen(
            self._build_command(),
            cwd=str(self.sandbox_dir),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creationflags,
        )
        threading.Thread(
            target=self._drain_stderr,
            args=(self.proc,),
            name=f"agy-stderr-g{self.gear}",
            daemon=True,
        ).start()

    def is_alive(self) -> bool:
        """Return True if the child process is still running."""
        return self.proc is not None and self.proc.poll() is None and not self.closed

    def warmup(self, glossary_summary: str) -> None:
        """Send Turn 1 warmup instructions to prime Prompt Cache and verify ``READY``."""
        with self.lock:
            if not self.is_alive():
                self.start()
            prompt = build_warmup_prompt(self.gear, glossary_summary)
            self._execute_turn_locked(prompt, count_as_user_turn=False)
            self.warmed = True

    def send_turn(
        self,
        prompt: str,
        on_delta: DeltaCallback | None = None,
        is_cancelled: CancelCheck | None = None,
    ) -> tuple[str, dict]:
        """Run one prompt turn synchronously under lock, streaming text deltas via callback."""
        with self.lock:
            if not self.is_alive():
                raise WorkerStreamError("AGY worker process is not running")
            return self._execute_turn_locked(
                prompt,
                on_delta=on_delta,
                is_cancelled=is_cancelled,
                count_as_user_turn=True,
            )

    def try_send_turn(
        self,
        prompt: str,
        on_delta: DeltaCallback | None = None,
        is_cancelled: CancelCheck | None = None,
    ) -> tuple[str, dict] | None:
        """Non-blocking ``send_turn`` that returns ``None`` immediately if this worker is busy."""
        if not self.lock.acquire(blocking=False):
            return None
        try:
            if not self.is_alive():
                raise WorkerStreamError("AGY worker process is not running")
            return self._execute_turn_locked(
                prompt,
                on_delta=on_delta,
                is_cancelled=is_cancelled,
                count_as_user_turn=True,
            )
        finally:
            self.lock.release()

    def _execute_turn_locked(
        self,
        prompt: str,
        on_delta: DeltaCallback | None = None,
        is_cancelled: CancelCheck | None = None,
        count_as_user_turn: bool = True,
    ) -> tuple[str, dict]:
        proc = self.proc
        if proc is None or proc.stdin is None or proc.stdout is None:
            raise WorkerStreamError("AGY worker pipes are unavailable")

        payload = json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False)
        try:
            proc.stdin.write(payload + "\n")
            proc.stdin.flush()
        except OSError as exc:
            raise WorkerStreamError(f"Failed writing to agy stdin: {exc}") from exc

        accumulated: list[str] = []
        while True:
            raw_line = proc.stdout.readline()
            if not raw_line:
                err_tail = self._recent_stderr()
                raise WorkerStreamError(
                    f"agy.exe stream closed unexpectedly (rc={proc.poll()}, stderr={err_tail})"
                )

            line = raw_line.strip()
            if not line:
                continue

            try:
                event_obj = json.loads(line)
            except json.JSONDecodeError:
                continue

            ev_type = event_obj.get("event")
            if ev_type == "step_update":
                step = event_obj.get("step_update") or {}
                if step.get("step_type") == "agent_response":
                    delta = step.get("text_delta") or ""
                    if delta:
                        accumulated.append(delta)
                        if on_delta is not None and not (is_cancelled and is_cancelled()):
                            on_delta("".join(accumulated))
            elif ev_type == "result":
                res = event_obj.get("result") or {}
                status = res.get("status", "")
                if status != "SUCCESS":
                    err_msg = res.get("error") or f"AGY returned status={status}"
                    raise WorkerStreamError(err_msg)
                if count_as_user_turn:
                    self.user_turns += 1
                final_text = (res.get("response") or "".join(accumulated)).strip()
                usage = res.get("usage") or {}
                return final_text, usage

    def close(self) -> None:
        """Terminate the underlying ``agy.exe`` process and close all stdio pipes cleanly."""
        self.closed = True
        proc = self.proc
        self.proc = None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        try:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=2.0)
        except (OSError, subprocess.TimeoutExpired):
            try:
                proc.kill()
                proc.wait(timeout=1.0)
            except OSError:
                pass
        for pipe in (proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass


class TranslationEngine:
    """High-level Gear 1 / Gear 2 translation engine with warmup, caching, and rotation."""

    def __init__(
        self,
        config: AppConfig,
        on_status: StatusCallback | None = None,
        worker_factory: Callable[[int, str, str], AgyStreamWorker] | None = None,
    ) -> None:
        self.config = config
        self._on_status = on_status
        self.glossary = HotReloadGlossary(config.glossary_path)
        self.cache = TranslationCache(max_size=config.cache_size)
        self.store: TranslationStore | None = (
            TranslationStore(config.db_path, max_cache_entries=config.cache_size * 4)
            if config.db_path is not None
            else None
        )
        self.sandbox_dir = Path.home() / ".translatecraft" / "agy-sandbox"
        self._agy_path: str | None = None
        self._worker_factory = worker_factory

        self._state_lock = threading.Lock()
        self._gear1_worker: AgyStreamWorker | None = None
        self._gear1_boot_lock = threading.Lock()
        self._aux_workers: list[AgyStreamWorker | None] = [None] * 5
        self._aux_boot_locks: list[threading.Lock] = [threading.Lock() for _ in range(5)]
        self._aux_idle_timer: threading.Timer | None = None
        self._pool_rr = 0
        self._gear2_worker: AgyStreamWorker | None = None
        self._gear2_boot_lock = threading.Lock()
        self._gear2_idle_timer: threading.Timer | None = None
        self._rotating = False
        self._status = ("idle", "未预热")
        self._history: list[dict] = []
        self._history_seq = 0
        self._history_max = 50

    def _emit_status(self, state: str, detail: str) -> None:
        with self._state_lock:
            self._status = (state, detail)
        if self._on_status is not None:
            try:
                self._on_status(state, detail)
            except Exception:
                pass

    def status_snapshot(self) -> tuple[str, str]:
        """Return current ``(state, detail)`` tuple."""
        with self._state_lock:
            return self._status

    def _get_agy_path(self) -> str:
        if self._agy_path is None:
            self._agy_path = resolve_agy_path(self.config.agy_path)
        return self._agy_path

    def _create_worker(self, gear: int, slot: int = 0) -> AgyStreamWorker:
        model = self.config.gear1_model if gear == 1 else self.config.gear2_model
        effort = self.config.gear1_effort if gear == 1 else self.config.gear2_effort
        if self._worker_factory is not None:
            return self._worker_factory(gear, model, effort)
        worker_sandbox = (
            self.sandbox_dir / f"g{gear}-slot{slot}"
            if slot > 0 or gear == 2
            else self.sandbox_dir
        )
        return AgyStreamWorker(
            agy_path=self._get_agy_path(),
            model=model,
            effort=effort,
            gear=gear,
            sandbox_dir=worker_sandbox,
        )

    def _spawn_warmed_worker(self, gear: int, slot: int = 0) -> AgyStreamWorker:
        snap = self.glossary.snapshot()
        worker = self._create_worker(gear, slot=slot)
        try:
            worker.warmup(snap.format_summary())
        except Exception:
            worker.close()
            raise
        return worker

    def start_background_warmup(self) -> None:
        """Start warming Gear 1 in a daemon thread so initial boot never blocks UI."""
        self._emit_status("warming", "1档预热中...")
        threading.Thread(
            target=self._warmup_gear1_safe,
            name="tc-gear1-warmup",
            daemon=True,
        ).start()

    def _warmup_gear1_safe(self) -> None:
        try:
            self._ensure_worker(gear=1, force_new=False)
            self._emit_status("ready", "1档热备")
        except Exception as exc:
            self._emit_status("error", str(exc))

    def _ensure_worker(self, gear: int, force_new: bool = False) -> AgyStreamWorker:
        boot_lock = self._gear1_boot_lock if gear == 1 else self._gear2_boot_lock
        with boot_lock:
            with self._state_lock:
                current = self._gear1_worker if gear == 1 else self._gear2_worker

            if not force_new and current is not None and current.is_alive() and current.warmed:
                return current

            old_worker = current
            new_worker = self._spawn_warmed_worker(gear)
            with self._state_lock:
                if gear == 1:
                    self._gear1_worker = new_worker
                else:
                    self._gear2_worker = new_worker

            if old_worker is not None and old_worker is not new_worker:
                threading.Thread(
                    target=self._retire_worker,
                    args=(old_worker,),
                    name=f"tc-retire-g{gear}",
                    daemon=True,
                ).start()
            return new_worker

    @staticmethod
    def _retire_worker(worker: AgyStreamWorker) -> None:
        with worker.lock:
            worker.close()

    def rotate_gear1_now(self) -> None:
        """Proactively warm a fresh Gear 1 worker in the background and swap it in."""
        with self._state_lock:
            if self._rotating:
                return
            self._rotating = True

        def _rotate() -> None:
            try:
                self._emit_status("warming", "后台换血预热中...")
                fresh = self._spawn_warmed_worker(gear=1)
                with self._state_lock:
                    old = self._gear1_worker
                    self._gear1_worker = fresh
                self._emit_status("ready", "1档热备")
                if old is not None:
                    self._retire_worker(old)
            except Exception as exc:
                self._emit_status("error", str(exc))
            finally:
                with self._state_lock:
                    self._rotating = False

        threading.Thread(target=_rotate, name="tc-gear1-rotate", daemon=True).start()

    def _maybe_schedule_rotation(self, worker: AgyStreamWorker) -> None:
        if worker.user_turns >= self.config.max_turns_before_rotate:
            self.rotate_gear1_now()

    def _reset_gear2_idle_timer(self) -> None:
        with self._state_lock:
            if self._gear2_idle_timer is not None:
                self._gear2_idle_timer.cancel()
            timer = threading.Timer(self.config.gear2_idle_seconds, self._reap_idle_gear2)
            timer.daemon = True
            timer.start()
            self._gear2_idle_timer = timer

    def _reap_idle_gear2(self) -> None:
        with self._state_lock:
            worker = self._gear2_worker
            self._gear2_worker = None
            self._gear2_idle_timer = None
        if worker is not None:
            self._retire_worker(worker)

    def _reset_aux_idle_timer(self) -> None:
        with self._state_lock:
            if self._aux_idle_timer is not None:
                self._aux_idle_timer.cancel()
            timer = threading.Timer(self.config.batch_idle_seconds, self._reap_idle_aux_workers)
            timer.daemon = True
            timer.start()
            self._aux_idle_timer = timer

    def _reap_idle_aux_workers(self) -> None:
        with self._state_lock:
            stale = [w for w in self._aux_workers if w is not None]
            for idx in range(len(self._aux_workers)):
                self._aux_workers[idx] = None
            self._aux_idle_timer = None
        for worker in stale:
            self._retire_worker(worker)

    def _ensure_pool_slot(self, slot: int, force_new: bool = False) -> AgyStreamWorker:
        if slot <= 0:
            return self._ensure_worker(gear=1, force_new=force_new)
        aux_idx = slot - 1
        boot_lock = self._aux_boot_locks[aux_idx]
        with boot_lock:
            with self._state_lock:
                current = self._aux_workers[aux_idx]
            if not force_new and current is not None and current.is_alive() and current.warmed:
                return current
            old_worker = current
            new_worker = self._spawn_warmed_worker(gear=1, slot=slot)
            with self._state_lock:
                self._aux_workers[aux_idx] = new_worker
            if old_worker is not None and old_worker is not new_worker:
                threading.Thread(
                    target=self._retire_worker,
                    args=(old_worker,),
                    name=f"tc-retire-aux{slot}",
                    daemon=True,
                ).start()
            return new_worker

    def prewarm_batch_pool(self, count: int | None = None) -> None:
        """Warm up to ``batch_concurrency`` Gear 1 workers in parallel background threads."""
        target = max(1, min(6, count or self.config.batch_concurrency))
        self._reset_aux_idle_timer()
        for slot in range(target):
            threading.Thread(
                target=self._prewarm_slot_safe,
                args=(slot,),
                name=f"tc-prewarm-slot{slot}",
                daemon=True,
            ).start()

    def _prewarm_slot_safe(self, slot: int) -> None:
        try:
            self._ensure_pool_slot(slot, force_new=False)
            if slot == 0:
                self._emit_status("ready", "1档热备")
        except Exception as exc:
            if slot == 0:
                self._emit_status("error", str(exc))

    def _run_pool_turn_with_recovery(
        self,
        preferred_slot: int,
        prompt: str,
        on_delta: DeltaCallback | None,
        is_cancelled: CancelCheck | None,
    ) -> tuple[str, dict]:
        """Run a Gear 1 batch turn, preferring any immediately idle warm worker first."""
        concurrency = max(1, min(6, self.config.batch_concurrency))
        last_error: Exception | None = None

        for attempt in range(2):
            force_new = attempt > 0
            try:
                if not force_new:
                    # Fast path: grab any already-warm idle worker in 0ms without blocking!
                    with self._state_lock:
                        candidates: list[tuple[int, AgyStreamWorker]] = []
                        if self._gear1_worker is not None and self._gear1_worker.is_alive() and self._gear1_worker.warmed:
                            candidates.append((0, self._gear1_worker))
                        for idx in range(concurrency - 1):
                            w = self._aux_workers[idx]
                            if w is not None and w.is_alive() and w.warmed:
                                candidates.append((idx + 1, w))

                    for slot_id, warm_w in candidates:
                        res_pair: tuple[str, dict] | None = None
                        if hasattr(warm_w, "try_send_turn"):
                            res_pair = warm_w.try_send_turn(
                                prompt,
                                on_delta=on_delta,
                                is_cancelled=is_cancelled,
                            )
                        elif not warm_w.lock.locked():
                            res_pair = warm_w.send_turn(
                                prompt,
                                on_delta=on_delta,
                                is_cancelled=is_cancelled,
                            )
                        if res_pair is not None:
                            raw_out, usage = res_pair
                            if slot_id == 0:
                                self._maybe_schedule_rotation(warm_w)
                            elif warm_w.user_turns >= self.config.max_turns_before_rotate:
                                threading.Thread(
                                    target=self._ensure_pool_slot,
                                    args=(slot_id, True),
                                    daemon=True,
                                ).start()
                            return raw_out, usage

                slot = preferred_slot % concurrency
                worker = self._ensure_pool_slot(slot, force_new=force_new)
                raw_output, usage = worker.send_turn(
                    prompt,
                    on_delta=on_delta,
                    is_cancelled=is_cancelled,
                )
                if slot == 0:
                    self._maybe_schedule_rotation(worker)
                elif worker.user_turns >= self.config.max_turns_before_rotate:
                    threading.Thread(
                        target=self._ensure_pool_slot,
                        args=(slot, True),
                        daemon=True,
                    ).start()
                return raw_output, usage
            except WorkerStreamError as exc:
                last_error = exc
                if attempt == 0:
                    continue
                raise
        raise WorkerStreamError(str(last_error or "Unknown pool worker error"))

    def translate(
        self,
        text: str,
        gear: int = 1,
        direction_override: str = "auto",
        on_delta: DeltaCallback | None = None,
        is_cancelled: CancelCheck | None = None,
        bypass_cache: bool = False,
        record_history: bool = True,
    ) -> TranslationResult:
        """Translate ``text`` using Gear 1 (fast) or Gear 2 (3-variant polish)."""
        cleaned = text.strip()
        if not cleaned:
            raise ValueError("待翻译内容不能为空")

        direction = detect_direction(cleaned, override=direction_override)
        glossary_snap = self.glossary.snapshot()

        if not bypass_cache:
            cached = self.cache.get(cleaned, gear, direction, glossary_snap.fingerprint)
            if cached is not None:
                if record_history:
                    self._record_history(cached)
                return cached
            if self.store is not None:
                disk_cached = self.store.get_cached(
                    cleaned, gear, direction, glossary_snap.fingerprint
                )
                if disk_cached is not None:
                    self.cache.put(glossary_snap.fingerprint, disk_cached)
                    if record_history:
                        self._record_history(disk_cached)
                    return disk_cached

        markdown_mode = is_markdown_text(cleaned)
        protected_text, code_blocks = protect_code_fences(cleaned) if markdown_mode else (cleaned, [])
        short_concept = gear == 1 and not markdown_mode and is_short_concept(cleaned, direction)
        hint = glossary_snap.format_hint_for_text(cleaned)
        if gear == 1:
            prompt = build_gear1_turn_prompt(
                protected_text,
                direction,
                short_concept,
                hint,
                markdown_mode=markdown_mode,
            )
        else:
            prompt = build_gear2_turn_prompt(
                protected_text,
                direction,
                hint,
                markdown_mode=markdown_mode,
            )

        delta_cb: DeltaCallback | None = None
        if on_delta is not None:
            if code_blocks:
                delta_cb = lambda partial: on_delta(restore_code_fences(partial, code_blocks))
            else:
                delta_cb = on_delta

        t0 = time.perf_counter()
        raw_output, usage = self._run_with_recovery(
            gear=gear,
            prompt=prompt,
            on_delta=delta_cb,
            is_cancelled=is_cancelled,
        )
        duration_ms = int((time.perf_counter() - t0) * 1000)

        restored_raw = restore_code_fences(raw_output, code_blocks) if code_blocks else raw_output
        model = self.config.gear1_model if gear == 1 else self.config.gear2_model
        if gear == 1:
            translation, naming = parse_gear1_output(restored_raw)
            if markdown_mode:
                translation = strip_spurious_markdown_fence(cleaned, translation)
            result = TranslationResult(
                source_text=cleaned,
                direction=direction,
                gear=1,
                model=model,
                raw_output=restored_raw,
                translation=translation,
                naming_suggestions=tuple(naming),
                duration_ms=duration_ms,
                cached=False,
                is_markdown=markdown_mode,
                usage=usage,
            )
            self._emit_status("ready", "1档热备")
        else:
            parsed = parse_gear2_output(restored_raw)
            variants = tuple(
                {
                    "index": str(v["index"]),
                    "label": str(v["label"]),
                    "text": (
                        strip_spurious_markdown_fence(cleaned, str(v["text"]))
                        if markdown_mode
                        else str(v["text"])
                    ),
                }
                for v in parsed["variants"]
            )
            first_text = variants[0]["text"] if variants else restored_raw
            result = TranslationResult(
                source_text=cleaned,
                direction=direction,
                gear=2,
                model=model,
                raw_output=restored_raw,
                translation=first_text,
                variants=variants,
                note=str(parsed.get("note", "")),
                duration_ms=duration_ms,
                cached=False,
                is_markdown=markdown_mode,
                usage=usage,
            )
            self._reset_gear2_idle_timer()

        self.cache.put(glossary_snap.fingerprint, result)
        if self.store is not None:
            self.store.put_cached(glossary_snap.fingerprint, result)
        if record_history:
            self._record_history(result)
        return result

    def translate_batch(
        self,
        items: list[dict],
        direction_override: str = "auto",
        on_item: Callable[[dict], None] | None = None,
        on_partial: Callable[[dict], None] | None = None,
        is_cancelled: CancelCheck | None = None,
        bypass_cache: bool = False,
        record_history: bool = False,
        max_batch_items: int = 15,
        max_batch_chars: int = 3800,
    ) -> list[dict]:
        """Translate multiple webpage segments in parallel across the Gear 1 Warm Worker Pool."""
        glossary_snap = self.glossary.snapshot()
        normalized: list[dict] = []
        for idx, raw_item in enumerate(items):
            text = str(raw_item.get("text", "")).strip()
            if not text:
                continue
            item_id = str(raw_item.get("id", idx))
            item_dir_override = str(raw_item.get("direction", direction_override) or direction_override)
            if item_dir_override not in ("auto", "zh2en", "en2zh"):
                item_dir_override = "auto"
            direction = detect_direction(text, override=item_dir_override)
            normalized.append({"pos": len(normalized), "id": item_id, "text": text, "direction": direction})

        if not normalized:
            return []

        results_lock = threading.Lock()
        results_by_pos: dict[int, dict] = {}
        # Deduplicate identical (direction, text) pairs within the same batch
        dedup_groups: dict[tuple[str, str], list[dict]] = {}

        def _emit_group(group: list[dict], translation: str, direction: str, model: str, cached: bool, duration_ms: int) -> None:
            for entry in group:
                payload = {
                    "id": entry["id"],
                    "source_text": entry["text"],
                    "translation": translation,
                    "direction": direction,
                    "model": model,
                    "cached": cached,
                    "duration_ms": duration_ms,
                }
                with results_lock:
                    results_by_pos[entry["pos"]] = payload
                if on_item is not None:
                    on_item(payload)

        # 1. Serve L1 RAM & L2 SQLite cache hits immediately (0ms)
        for entry in normalized:
            if is_cancelled is not None and is_cancelled():
                break
            cached: TranslationResult | None = None
            if not bypass_cache:
                cached = self.cache.get(entry["text"], 1, entry["direction"], glossary_snap.fingerprint)
                if cached is None and self.store is not None:
                    cached = self.store.get_cached(
                        entry["text"], 1, entry["direction"], glossary_snap.fingerprint
                    )
                    if cached is not None:
                        self.cache.put(glossary_snap.fingerprint, cached)
            if cached is not None:
                if record_history:
                    self._record_history(cached)
                _emit_group(
                    [entry],
                    translation=cached.translation,
                    direction=cached.direction,
                    model=cached.model,
                    cached=True,
                    duration_ms=0,
                )
            else:
                dedup_groups.setdefault((entry["direction"], entry["text"]), []).append(entry)

        if not dedup_groups:
            return [results_by_pos[i] for i in range(len(normalized)) if i in results_by_pos]

        self._reset_aux_idle_timer()
        concurrency = max(1, min(4, self.config.batch_concurrency))

        # 2. Pack up to max_batch_items (15) per turn so per-turn initiation cost (~1.7s) is amortized,
        # while streaming @@0@@, @@1@@, ... out immediately in reading order; fan out to Slot 1 only when > 1 batch!
        tasks: list[tuple[int, str, list[tuple[str, list[dict]]]]] = []
        slot_cursor = 0

        for direction in ("en2zh", "zh2en"):
            unique_items = [
                (txt, grp) for (d, txt), grp in dedup_groups.items() if d == direction
            ]
            if not unique_items:
                continue

            cur_shard: list[tuple[str, list[dict]]] = []
            cur_chars = 0
            for txt, grp in unique_items:
                if cur_shard and (
                    len(cur_shard) >= max_batch_items or cur_chars + len(txt) > max_batch_chars
                ):
                    tasks.append((slot_cursor % concurrency, direction, cur_shard))
                    slot_cursor += 1
                    cur_shard = []
                    cur_chars = 0
                cur_shard.append((txt, grp))
                cur_chars += len(txt)
            if cur_shard:
                tasks.append((slot_cursor % concurrency, direction, cur_shard))
                slot_cursor += 1

        def _execute_shard(slot_id: int, direction: str, shard: list[tuple[str, list[dict]]]) -> None:
            if is_cancelled is not None and is_cancelled():
                return

            if len(shard) == 1:
                txt, grp = shard[0]
                t0 = time.perf_counter()
                last_p = [0.0]

                def _single_delta(partial_raw: str) -> None:
                    if on_partial is None:
                        return
                    now = time.perf_counter()
                    if now - last_p[0] < 0.06:
                        return
                    last_p[0] = now
                    preview = partial_raw.split("NAMING:")[0].strip()
                    if preview:
                        for entry in grp:
                            on_partial({"id": entry["id"], "text": preview})

                hint = glossary_snap.format_hint_for_text(txt)
                prompt = build_gear1_turn_prompt(txt, direction, False, hint, markdown_mode=False)
                raw_out, _ = self._run_pool_turn_with_recovery(
                    preferred_slot=slot_id,
                    prompt=prompt,
                    on_delta=_single_delta,
                    is_cancelled=is_cancelled,
                )
                elapsed = int((time.perf_counter() - t0) * 1000)
                cleaned_out, _ = parse_gear1_output(raw_out)
                tr = TranslationResult(
                    source_text=txt,
                    direction=direction,
                    gear=1,
                    model=self.config.gear1_model,
                    raw_output=cleaned_out,
                    translation=cleaned_out,
                    duration_ms=elapsed,
                    cached=False,
                    is_markdown=False,
                )
                self.cache.put(glossary_snap.fingerprint, tr)
                if self.store is not None:
                    self.store.put_cached(glossary_snap.fingerprint, tr)
                if record_history:
                    self._record_history(tr)
                _emit_group(
                    grp,
                    translation=cleaned_out,
                    direction=direction,
                    model=self.config.gear1_model,
                    cached=False,
                    duration_ms=elapsed,
                )
                return

            combined_text = "\n".join(txt for txt, _ in shard)
            hint = glossary_snap.format_hint_for_text(combined_text)
            prompt = build_batch_turn_prompt(
                [(idx, txt) for idx, (txt, _) in enumerate(shard)],
                direction=direction,
                glossary_hint=hint,
            )

            emitted_indices: set[int] = set()
            last_partial_ts = [0.0]
            t0 = time.perf_counter()

            def _store_and_emit(local_idx: int, translated_text: str) -> None:
                if local_idx in emitted_indices or not (0 <= local_idx < len(shard)):
                    return
                emitted_indices.add(local_idx)
                src_txt, grp = shard[local_idx]
                elapsed = int((time.perf_counter() - t0) * 1000)
                tr = TranslationResult(
                    source_text=src_txt,
                    direction=direction,
                    gear=1,
                    model=self.config.gear1_model,
                    raw_output=translated_text,
                    translation=translated_text,
                    duration_ms=elapsed,
                    cached=False,
                    is_markdown=False,
                )
                self.cache.put(glossary_snap.fingerprint, tr)
                if self.store is not None:
                    self.store.put_cached(glossary_snap.fingerprint, tr)
                if record_history:
                    self._record_history(tr)
                _emit_group(
                    grp,
                    translation=translated_text,
                    direction=direction,
                    model=self.config.gear1_model,
                    cached=False,
                    duration_ms=elapsed,
                )

            def _on_batch_delta(partial: str) -> None:
                completed, active = parse_batch_streaming(partial)
                for local_idx, out_txt in sorted(completed.items()):
                    _store_and_emit(local_idx, out_txt)
                if (
                    on_partial is not None
                    and active is not None
                    and active[0] not in emitted_indices
                    and 0 <= active[0] < len(shard)
                ):
                    now = time.perf_counter()
                    if now - last_partial_ts[0] >= 0.06:
                        last_partial_ts[0] = now
                        _, grp = shard[active[0]]
                        for entry in grp:
                            on_partial({"id": entry["id"], "text": active[1]})

            raw_output, _usage = self._run_pool_turn_with_recovery(
                preferred_slot=slot_id,
                prompt=prompt,
                on_delta=_on_batch_delta,
                is_cancelled=is_cancelled,
            )
            self._emit_status("ready", "1档热备")

            final_map = parse_batch_output(raw_output, include_incomplete=True)
            for local_idx, out_txt in sorted(final_map.items()):
                _store_and_emit(local_idx, out_txt)

            # Safety net: recover any paragraph whose prefix was omitted by the model
            for local_idx, (src_txt, grp) in enumerate(shard):
                if local_idx in emitted_indices:
                    continue
                if is_cancelled is not None and is_cancelled():
                    break
                fallback = self.translate(
                    src_txt,
                    gear=1,
                    direction_override=direction,
                    is_cancelled=is_cancelled,
                    bypass_cache=True,
                    record_history=record_history,
                )
                _emit_group(
                    grp,
                    translation=fallback.translation,
                    direction=fallback.direction,
                    model=fallback.model,
                    cached=False,
                    duration_ms=fallback.duration_ms,
                )

        if len(tasks) == 1:
            slot_id, d, sh = tasks[0]
            _execute_shard(slot_id, d, sh)
        else:
            with ThreadPoolExecutor(max_workers=min(len(tasks), concurrency), thread_name_prefix="tc-batch") as pool:
                futures = [pool.submit(_execute_shard, slot_id, d, sh) for slot_id, d, sh in tasks]
                for fut in futures:
                    fut.result()

        return [results_by_pos[i] for i in range(len(normalized)) if i in results_by_pos]

    def _record_history(self, result: TranslationResult) -> None:
        if self.store is not None:
            self.store.record(result)
            return

        with self._state_lock:
            existing_starred = False
            existing_id = None
            kept: list[dict] = []
            for item in self._history:
                if (
                    item["source_text"] == result.source_text
                    and item["gear"] == result.gear
                    and item["direction"] == result.direction
                ):
                    existing_starred = bool(item.get("starred", False))
                    existing_id = item.get("id")
                else:
                    kept.append(item)
            if existing_id is None:
                self._history_seq += 1
                existing_id = self._history_seq
            entry = {
                "id": int(existing_id),
                "source_text": result.source_text,
                "direction": result.direction,
                "gear": result.gear,
                "model": result.model,
                "raw_output": result.raw_output,
                "translation": result.translation,
                "naming_suggestions": list(result.naming_suggestions),
                "variants": list(result.variants),
                "note": result.note,
                "duration_ms": result.duration_ms,
                "cached": result.cached,
                "is_markdown": result.is_markdown,
                "starred": existing_starred,
                "timestamp": int(time.time()),
            }
            self._history = [entry, *kept][: self._history_max]

    def history(
        self,
        query: str = "",
        starred_only: bool = False,
        limit: int = 50,
    ) -> list[dict]:
        """Return Translation Records newest-first with optional search and favorite filter."""
        if self.store is not None:
            return self.store.list_records(query=query, starred_only=starred_only, limit=limit)

        q = query.strip().lower()
        with self._state_lock:
            items = [dict(item) for item in self._history]
        if starred_only:
            items = [x for x in items if x.get("starred")]
        if q:
            items = [
                x
                for x in items
                if q in str(x.get("source_text", "")).lower()
                or q in str(x.get("translation", "")).lower()
            ]
        return items[: max(1, limit)]

    def set_history_starred(self, record_id: int, starred: bool) -> bool:
        """Star or unstar a Translation Record."""
        if self.store is not None:
            return self.store.set_starred(record_id, starred)
        with self._state_lock:
            for item in self._history:
                if int(item.get("id", -1)) == int(record_id):
                    item["starred"] = bool(starred)
                    return True
        return False

    def delete_history_item(self, record_id: int) -> bool:
        """Delete a single Translation Record by ID."""
        if self.store is not None:
            return self.store.delete_record(record_id)
        with self._state_lock:
            before = len(self._history)
            self._history = [x for x in self._history if int(x.get("id", -1)) != int(record_id)]
            return len(self._history) < before

    def clear_history(self, keep_starred: bool = True) -> None:
        """Clear Translation Records (retaining starred favorites by default)."""
        if self.store is not None:
            self.store.clear_records(keep_starred=keep_starred)
            return
        with self._state_lock:
            if keep_starred:
                self._history = [x for x in self._history if x.get("starred")]
            else:
                self._history.clear()

    def apply_model_settings(self, gear1_model: str, gear2_model: str) -> None:
        """Hot-swap worker pool when model slugs are updated in settings."""
        with self._state_lock:
            live_g1_model = self._gear1_worker.model if self._gear1_worker is not None else None
            live_g2_model = self._gear2_worker.model if self._gear2_worker is not None else None
        g1_changed = gear1_model != self.config.gear1_model or (
            live_g1_model is not None and live_g1_model != gear1_model
        )
        g2_changed = gear2_model != self.config.gear2_model or (
            live_g2_model is not None and live_g2_model != gear2_model
        )
        self.config.gear1_model = gear1_model
        self.config.gear2_model = gear2_model
        if g1_changed:
            self._reap_idle_aux_workers()
            if live_g1_model is not None:
                self.rotate_gear1_now()
        if g2_changed and live_g2_model is not None:
            self._reap_idle_gear2()

    def _run_with_recovery(
        self,
        gear: int,
        prompt: str,
        on_delta: DeltaCallback | None,
        is_cancelled: CancelCheck | None,
    ) -> tuple[str, dict]:
        last_error: Exception | None = None
        for attempt in range(2):
            force_new = attempt > 0
            if gear == 2 and force_new is False:
                with self._state_lock:
                    needs_boot = self._gear2_worker is None or not self._gear2_worker.is_alive()
                if needs_boot:
                    self._emit_status("warming", "唤醒2档精修模型...")
            try:
                worker = self._ensure_worker(gear=gear, force_new=force_new)
                raw_output, usage = worker.send_turn(
                    prompt,
                    on_delta=on_delta,
                    is_cancelled=is_cancelled,
                )
                if gear == 1:
                    self._maybe_schedule_rotation(worker)
                return raw_output, usage
            except WorkerStreamError as exc:
                last_error = exc
                if attempt == 0:
                    continue
                self._emit_status("error", str(exc))
                raise
        raise WorkerStreamError(str(last_error or "Unknown worker error"))

    def close(self) -> None:
        """Shutdown all active CLI workers and idle timers."""
        with self._state_lock:
            if self._gear2_idle_timer is not None:
                self._gear2_idle_timer.cancel()
                self._gear2_idle_timer = None
            if self._aux_idle_timer is not None:
                self._aux_idle_timer.cancel()
                self._aux_idle_timer = None
            workers = [
                w
                for w in (self._gear1_worker, self._gear2_worker, *self._aux_workers)
                if w is not None
            ]
            self._gear1_worker = None
            self._gear2_worker = None
            for idx in range(len(self._aux_workers)):
                self._aux_workers[idx] = None
        for worker in workers:
            worker.close()
        if self.store is not None:
            self.store.close()
