"""TranslateCraft worker pool and translation orchestration."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import hashlib
import json
import re
from pathlib import Path
import threading
import time
from weakref import WeakValueDictionary

from . import antigravity, ecdict
from .cache import TranslationCache, TranslationResult
from .codex_worker import CancelCheck, CodexWorker, DeltaCallback, TurnCancelled, WorkerStreamError, check_cancelled
from .config import AppConfig, GlossarySnapshot, HotReloadGlossary, resolve_codex_path
from .storage import TranslationStore
from .prompts import (
    TUTOR_GEAR,
    CodeBlocks,
    build_analyze_prompt,
    build_ask_prompt,
    build_worker_instructions,
    build_batch_turn_prompt,
    build_gear1_turn_prompt,
    build_gear2_turn_prompt,
    detect_direction,
    is_markdown_text,
    is_short_concept,
    checked_batch_segments,
    contains_batch_marker,
    parse_gear1_output,
    parse_gear2_output,
    pick_analysis_target,
    protect_code_fences,
    restore_code_fences,
    strip_spurious_markdown_fence,
)

StatusCallback = Callable[[str, str], None]


def _check_code_blocks(raw: str, gear: int, count: int, prefix: str) -> None:
    """Check complete provider output before restoring fences or publishing a result."""
    versions = [raw] if gear == 1 else [v["text"] for v in parse_gear2_output(raw)["variants"]]
    expected = [f"{prefix}{i}>>" for i in range(count)]
    # A token in a note, header or inline span cannot replace a standalone block.
    line = re.compile(rf"(`?)({re.escape(prefix)}[0-9]+>>)\1")
    for version in versions:
        actual = [m[2] for part in version.splitlines() if (m := line.fullmatch(part.strip()))]
        if actual != expected:
            raise WorkerStreamError("译文中的代码块缺失、重复或顺序错误，请重试。")
    if raw.count(prefix) != count * len(versions):
        raise WorkerStreamError("译文中的代码块标记异常，请重试。")


def _codex_limited(error: WorkerStreamError) -> bool:
    message = str(error).lower()
    return any(marker in message for marker in (
        "rate limit", "rate_limit", "usage limit", "usage_limit", "quota exceeded",
        "insufficient_quota", "too many requests", "http 429", "额度已用尽", "请求过于频繁",
    ))


class _WriteOrder:
    """Only overlapping requests for one translation need shared ordering state."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.issued = 0
        self.last_forced = 0


class _PendingTranslation:
    """Share cumulative text, never run another client's callback on the producer thread."""

    def __init__(self) -> None:
        self.changed = threading.Condition()
        self.latest = ""
        self.done = False
        self.result: TranslationResult | None = None
        self.error: BaseException | None = None

    def publish(self, text: str) -> None:
        with self.changed:
            self.latest = text
            self.changed.notify_all()

    def follow(
        self, on_delta: DeltaCallback | None, is_cancelled: CancelCheck | None,
    ) -> TranslationResult | None:
        seen = ""
        while True:
            check_cancelled(is_cancelled)
            with self.changed:
                if self.latest == seen:
                    if self.done:
                        if self.error is not None:
                            raise self.error
                        return self.result
                    self.changed.wait(0.1 if is_cancelled else None)
                    continue
                seen = self.latest
            if on_delta is not None:
                on_delta(seen)


class TranslationEngine:
    """High-level Gear 1 / Gear 2 translation engine with warmup, caching, and rotation."""

    def __init__(
        self,
        config: AppConfig,
        on_status: StatusCallback | None = None,
        worker_factory: Callable[[int, str, str], CodexWorker] | None = None,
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
        self.sandbox_dir = Path.home() / ".translatecraft" / "codex-sandbox"
        self._codex_path: str | None = None
        self._worker_factory = worker_factory
        self._agy_lock = threading.Lock()

        self._state_lock = threading.Lock()
        self._write_orders = WeakValueDictionary()
        self._refresh_stamp = 0
        self._pending: dict[tuple[str, int, str, str], _PendingTranslation] = {}
        self._closed = False
        self._warming: list[CodexWorker] = []
        self._gear1_worker: CodexWorker | None = None
        self._gear1_boot_lock = threading.Lock()
        self._aux_workers: list[CodexWorker | None] = [None] * 5
        self._aux_boot_locks: list[threading.Lock] = [threading.Lock() for _ in range(5)]
        self._aux_idle_timer: threading.Timer | None = None
        self._pool_ready = threading.Condition(self._state_lock)
        self._busy_slots: set[int] = set()
        self._pool_queue: list[object] = []
        self._gear2_worker: CodexWorker | None = None
        self._gear2_boot_lock = threading.Lock()
        self._gear2_idle_timer: threading.Timer | None = None
        self._tutor_worker: CodexWorker | None = None
        self._tutor_boot_lock = threading.Lock()
        self._tutor_idle_timer: threading.Timer | None = None
        self._tutor_rotating = False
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

    def _get_codex_path(self) -> str:
        if self._codex_path is None:
            self._codex_path = resolve_codex_path(self.config.codex_path)
        return self._codex_path

    def _create_worker(self, gear: int, slot: int = 0) -> CodexWorker:
        model = self.config.gear1_model if gear == 1 else self.config.gear2_model
        effort = self.config.gear1_effort if gear == 1 else self.config.gear2_effort
        if self._worker_factory is not None:
            return self._worker_factory(gear, model, effort)
        worker_sandbox = (
            self.sandbox_dir / f"g{gear}-slot{slot}"
            if slot > 0 or gear != 1
            else self.sandbox_dir
        )
        return CodexWorker(
            codex_path=self._get_codex_path(),
            model=model,
            effort=effort,
            gear=gear,
            sandbox_dir=worker_sandbox,
        )

    def _warm_and_swap(self, gear: int, slot: int = 0) -> tuple[CodexWorker, CodexWorker | None]:
        """Keep the worker visible to close() throughout warmup and publication."""
        with self._state_lock:
            if self._closed:
                raise RuntimeError("翻译引擎已关闭")
        snap = self.glossary.snapshot()
        worker = self._create_worker(gear, slot=slot)
        try:
            with self._state_lock:
                if self._closed:
                    raise RuntimeError("翻译引擎已关闭")
                self._warming.append(worker)
            worker.warmup(snap.format_summary())
            with self._state_lock:
                if self._closed:
                    raise RuntimeError("翻译引擎已关闭")
                self._warming.remove(worker)
                if slot:
                    old = self._aux_workers[slot - 1]
                    self._aux_workers[slot - 1] = worker
                else:
                    attr = self._WORKER_ATTRS[gear]
                    old = getattr(self, attr)
                    setattr(self, attr, worker)
                return worker, old
        except Exception:
            with self._state_lock:
                if worker in self._warming:
                    self._warming.remove(worker)
            worker.close()
            raise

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

    _WORKER_ATTRS = {1: "_gear1_worker", 2: "_gear2_worker", TUTOR_GEAR: "_tutor_worker"}

    def _ensure_worker(self, gear: int, force_new: bool = False) -> CodexWorker:
        boot_lock = {1: self._gear1_boot_lock, 2: self._gear2_boot_lock}.get(gear, self._tutor_boot_lock)
        attr = self._WORKER_ATTRS.get(gear, "_tutor_worker")
        with boot_lock:
            with self._state_lock:
                current = getattr(self, attr)

            if not force_new and current is not None and current.is_alive() and current.warmed:
                return current

            new_worker, old_worker = self._warm_and_swap(gear)

            if old_worker is not None and old_worker is not new_worker:
                threading.Thread(
                    target=self._retire_worker,
                    args=(old_worker,),
                    name=f"tc-retire-g{gear}",
                    daemon=True,
                ).start()
            return new_worker

    @staticmethod
    def _retire_worker(worker: CodexWorker) -> None:
        with worker.lock:
            worker.close()

    def rotate_gear1_now(self) -> None:
        """Proactively warm a fresh Gear 1 worker in the background and swap it in."""
        with self._state_lock:
            if self._closed or self._rotating:
                return
            self._rotating = True

        def _rotate() -> None:
            try:
                self._emit_status("warming", "后台换血预热中...")
                _, old = self._warm_and_swap(gear=1)
                self._emit_status("ready", "1档热备")
                if old is not None:
                    self._retire_worker(old)
            except Exception as exc:
                self._emit_status("error", str(exc))
            finally:
                with self._state_lock:
                    self._rotating = False

        threading.Thread(target=_rotate, name="tc-gear1-rotate", daemon=True).start()

    def _maybe_schedule_rotation(self, worker: CodexWorker) -> None:
        if worker.user_turns >= self.config.max_turns_before_rotate:
            self.rotate_gear1_now()

    def _reset_gear2_idle_timer(self) -> None:
        with self._state_lock:
            if self._closed:
                return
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

    def _reset_tutor_idle_timer(self) -> None:
        with self._state_lock:
            if self._closed:
                return
            if self._tutor_idle_timer is not None:
                self._tutor_idle_timer.cancel()
            timer = threading.Timer(self.config.gear2_idle_seconds, self._reap_idle_tutor)
            timer.daemon = True
            timer.start()
            self._tutor_idle_timer = timer

    def _reap_idle_tutor(self) -> None:
        with self._state_lock:
            worker = self._tutor_worker
            self._tutor_worker = None
            self._tutor_idle_timer = None
        if worker is not None:
            self._retire_worker(worker)

    def _maybe_rotate_tutor(self, worker: CodexWorker) -> None:
        if worker.user_turns < self.config.max_turns_before_rotate:
            return
        with self._state_lock:
            if self._tutor_rotating:
                return
            self._tutor_rotating = True

        def _rotate() -> None:
            try:
                self._ensure_worker(TUTOR_GEAR, force_new=True)
            except Exception:
                pass
            finally:
                with self._state_lock:
                    self._tutor_rotating = False

        threading.Thread(target=_rotate, name="tc-tutor-rotate", daemon=True).start()

    def _run_tutor_turn(
        self,
        prompt: str,
        on_delta: DeltaCallback | None,
        is_cancelled: CancelCheck | None,
    ) -> tuple[str, dict]:
        last_error: Exception | None = None
        for attempt in range(2):
            check_cancelled(is_cancelled)
            try:
                worker = self._ensure_worker(TUTOR_GEAR, force_new=attempt > 0)
                raw_output, usage = worker.send_turn(prompt, on_delta=on_delta, is_cancelled=is_cancelled)
                self._reset_tutor_idle_timer()
                self._maybe_rotate_tutor(worker)
                return raw_output, usage
            except WorkerStreamError as exc:
                last_error = exc
                if attempt == 0 and not _codex_limited(exc):
                    continue
                raise
        raise WorkerStreamError(str(last_error or "Unknown tutor worker error"))

    def _cache_snapshot(self, gear: int) -> GlossarySnapshot:
        """Scope memory, SQLite and in-flight sharing to the same provider configuration."""
        snap = self.glossary.snapshot()
        cfg = self.config
        backup = cfg.fallback
        identity = (
            snap.fingerprint,
            cfg.gear1_model if gear == 1 else cfg.gear2_model,
            cfg.gear1_effort if gear == 1 else cfg.gear2_effort,
            cfg.antigravity_enabled,
            (backup.url, backup.model) if backup.enabled else None,
        )
        # Only conflicting glossaries need to retire results from the old prompts.
        if snap.do_not_translate and len(snap.prompt_terms()) != len(snap.terms):
            identity += ("keep-untranslated-first",)
        fingerprint = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        return replace(snap, fingerprint=fingerprint)

    def analyze(
        self,
        text: str,
        translation: str = "",
        direction_override: str = "auto",
        on_delta: DeltaCallback | None = None,
        is_cancelled: CancelCheck | None = None,
        bypass_cache: bool = False,
    ) -> TranslationResult:
        """Produce an on-demand Markdown grammar breakdown of the English side of ``text``."""
        target = pick_analysis_target(text, translation, direction_override)
        if not target:
            raise ValueError("待解读内容不能为空")
        glossary_snap = self._cache_snapshot(TUTOR_GEAR)
        if not bypass_cache:
            cached = self.cache.get(target, TUTOR_GEAR, "analyze", glossary_snap.fingerprint)
            if cached is None and self.store is not None:
                cached = self.store.get_cached(target, TUTOR_GEAR, "analyze", glossary_snap.fingerprint)
                if cached is not None:
                    self.cache.put(glossary_snap.fingerprint, cached)
            if cached is not None:
                return cached

        prompt = build_analyze_prompt(target, glossary_snap.format_hint_for_text(target))
        t0 = time.perf_counter()
        raw_output, usage, model = self._run_turn(TUTOR_GEAR, prompt, on_delta, is_cancelled)
        markdown = strip_spurious_markdown_fence(target, raw_output).strip()
        result = TranslationResult(
            source_text=target,
            direction="analyze",
            gear=TUTOR_GEAR,
            model=model,
            raw_output=raw_output,
            translation=markdown,
            duration_ms=int((time.perf_counter() - t0) * 1000),
            cached=False,
            is_markdown=True,
            usage=usage,
        )
        self.cache.put(glossary_snap.fingerprint, result)
        if self.store is not None:
            self.store.put_cached(glossary_snap.fingerprint, result)
        return result

    def ask(
        self,
        context_text: str,
        question: str,
        translation: str = "",
        history: list[dict] | None = None,
        on_delta: DeltaCallback | None = None,
        is_cancelled: CancelCheck | None = None,
    ) -> dict:
        """Answer a learner question grounded in ``context_text`` (and optional translation/history)."""
        ctx = context_text.strip()
        q = question.strip()
        if not ctx:
            raise ValueError("缺少提问所依据的原文上下文")
        if not q:
            raise ValueError("问题不能为空")
        prompt = build_ask_prompt(ctx, q, translation=translation, history=history)
        t0 = time.perf_counter()
        raw_output, usage, model = self._run_turn(TUTOR_GEAR, prompt, on_delta, is_cancelled)
        return {
            "question": q,
            "answer": strip_spurious_markdown_fence(q, raw_output).strip(),
            "model": model,
            "duration_ms": int((time.perf_counter() - t0) * 1000),
            "usage": usage,
        }

    def _reset_aux_idle_timer(self) -> None:
        with self._state_lock:
            if self._closed:
                return
            if self._aux_idle_timer is not None:
                self._aux_idle_timer.cancel()
            timer = threading.Timer(self.config.batch_idle_seconds, self._reap_idle_aux_workers,
                                    kwargs={"timed": True})
            timer.daemon = True
            timer.start()
            self._aux_idle_timer = timer

    def _reap_idle_aux_workers(self, *, timed: bool = False) -> None:
        with self._state_lock:
            # Timed cleanup must not retire a slot during a translation. Explicit
            # model changes still retire all old sessions after their current turn.
            if timed and threading.current_thread() is not self._aux_idle_timer:
                return
            if not timed and self._aux_idle_timer is not None:
                self._aux_idle_timer.cancel()
            stale = []
            for idx, worker in enumerate(self._aux_workers):
                if worker is not None and (not timed or idx + 1 not in self._busy_slots):
                    stale.append(worker)
                    self._aux_workers[idx] = None
            self._aux_idle_timer = None
        for worker in stale:
            self._retire_worker(worker)

    def _ensure_pool_slot(self, slot: int, force_new: bool = False) -> CodexWorker:
        if slot <= 0:
            return self._ensure_worker(gear=1, force_new=force_new)
        aux_idx = slot - 1
        boot_lock = self._aux_boot_locks[aux_idx]
        with boot_lock:
            with self._state_lock:
                current = self._aux_workers[aux_idx]
            if not force_new and current is not None and current.is_alive() and current.warmed:
                return current
            new_worker, old_worker = self._warm_and_swap(gear=1, slot=slot)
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

    def _reserve_slot(self, preferred: int, is_cancelled: CancelCheck | None) -> int:
        """Share Gear 1 capacity across HTTP requests, including cold starts."""
        ticket = object()
        with self._pool_ready:
            self._pool_queue.append(ticket)
        try:
            while True:
                # Callbacks may perform socket I/O. Never call them under the state lock.
                check_cancelled(is_cancelled)
                with self._pool_ready:
                    if self._closed:
                        raise RuntimeError("翻译引擎已关闭")
                    if self._pool_queue[0] is ticket:
                        count = max(1, min(6, self.config.batch_concurrency))
                        workers = [self._gear1_worker, *self._aux_workers[:count - 1]]
                        free = [i for i in range(count) if i not in self._busy_slots]
                        if free:
                            warm = [i for i in free if workers[i] is not None
                                    and workers[i].warmed and workers[i].is_alive()]
                            choices = warm or free
                            slot = preferred if preferred in choices else choices[0]
                            self._busy_slots.add(slot)
                            return slot
                    self._pool_ready.wait(0.1 if is_cancelled else None)
        finally:
            with self._pool_ready:
                self._pool_queue.remove(ticket)
                self._pool_ready.notify_all()

    def _run_pool_turn_with_recovery(
        self,
        preferred_slot: int,
        prompt: str,
        on_delta: DeltaCallback | None,
        is_cancelled: CancelCheck | None,
    ) -> tuple[str, dict]:
        slot = self._reserve_slot(preferred_slot, is_cancelled)
        try:
            for attempt in range(2):
                check_cancelled(is_cancelled)
                try:
                    worker = self._ensure_pool_slot(slot, force_new=attempt > 0)
                    result = worker.send_turn(prompt, on_delta=on_delta, is_cancelled=is_cancelled)
                except WorkerStreamError as exc:
                    if attempt or _codex_limited(exc):
                        raise
                    continue
                if slot == 0:
                    self._maybe_schedule_rotation(worker)
                elif worker.user_turns >= self.config.max_turns_before_rotate:
                    threading.Thread(target=self._ensure_pool_slot, args=(slot, True), daemon=True).start()
                return result
        finally:
            with self._pool_ready:
                self._busy_slots.remove(slot)
                self._pool_ready.notify_all()
            if slot:
                self._reset_aux_idle_timer()

    @staticmethod
    def _local_translation(text: str, direction: str, glossary: GlossarySnapshot) -> TranslationResult | None:
        if direction != "en2zh":
            return None
        started = time.perf_counter()
        key = ecdict.normalize(text)
        if not key:
            return None
        if any(key == term.lower() for term in glossary.do_not_translate):
            translation = text
        else:
            translation = next((target for source, target in glossary.terms.items()
                                if source.lower() == key), "")
            if not translation:
                translation = next((source for source, target in glossary.terms.items()
                                    if target.lower() == key), "")
        model = "Glossary"
        if not translation:
            translation = ecdict.lookup(key)
            model = "ECDICT"
        if not translation:
            return None
        return TranslationResult(
            source_text=text, direction=direction, gear=1, model=model,
            raw_output=translation, translation=translation,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )

    def _begin_translation(self, forced: bool) -> int:
        stamp = self.store.refresh_stamp(forced) if self.store else 0
        with self._state_lock:
            if stamp > self._refresh_stamp:
                self.cache.clear()
                self._refresh_stamp = stamp
        return stamp

    def _translation_writer(self, text: str, gear: int, direction: str, fingerprint: str, forced: bool, stamp: int):
        key = self.cache.make_key(text, gear, direction, fingerprint)
        with self._state_lock:
            order = self._write_orders.setdefault(key, _WriteOrder())
            order.issued += 1
            ticket = stamp if self.store else order.issued

        def commit(result: TranslationResult, *, cache=False, history=False):
            with order.lock:
                if ticket < order.last_forced:
                    return
                if cache:
                    if self.store is not None and not result.cached:
                        if not self.store.put_cached(fingerprint, result, stamp=stamp, forced=forced):
                            return
                    with self._state_lock:
                        if stamp == self._refresh_stamp:
                            self.cache.put(fingerprint, result)
                    if forced:
                        order.last_forced = ticket
                if history:
                    self._record_history(result, stamp=stamp, forced=forced)

        return commit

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
        check_cancelled(is_cancelled)
        cleaned = text.strip()
        if not cleaned:
            raise ValueError("待翻译内容不能为空")

        direction = detect_direction(cleaned, override=direction_override)
        glossary_snap = self._cache_snapshot(gear)

        stamp = self._begin_translation(bypass_cache)
        commit = self._translation_writer(cleaned, gear, direction, glossary_snap.fingerprint, bypass_cache, stamp)
        local = self._local_translation(cleaned, direction, glossary_snap) if gear == 1 and not bypass_cache else None
        if local is not None:
            result = local
            if on_delta is not None:
                on_delta(result.translation)
        elif bypass_cache:
            result = self._translate_uncached(cleaned, gear, direction, glossary_snap, on_delta, is_cancelled)
        else:
            result = self._translate_shared(cleaned, gear, direction, glossary_snap, on_delta, is_cancelled, commit)
        commit(result, cache=bypass_cache, history=record_history)
        return result

    def _translate_shared(
        self, text: str, gear: int, direction: str, glossary: GlossarySnapshot,
        on_delta: DeltaCallback | None, is_cancelled: CancelCheck | None, commit: Callable,
    ) -> TranslationResult:
        key = self.cache.make_key(text, gear, direction, glossary.fingerprint)
        while True:
            check_cancelled(is_cancelled)
            with self._state_lock:
                cached = self.cache.get(*key)
                if cached is not None:
                    return cached
                pending = self._pending.get(key)
                if pending is None:
                    pending = self._pending[key] = _PendingTranslation()
                    break
            shared = pending.follow(on_delta, is_cancelled)
            if shared is not None:
                return shared
            # A cancelled producer releases its key for another client to take over.

        def publish(text: str) -> None:
            pending.publish(text)
            if on_delta is not None:
                on_delta(text)

        result = None
        error = None
        try:
            result = self.store.get_cached(*key) if self.store is not None else None
            if result is None:
                result = self._translate_uncached(text, gear, direction, glossary, publish, is_cancelled)
            commit(result, cache=True)
            return result
        except TurnCancelled:
            raise
        except BaseException as exc:
            error = exc
            raise
        finally:
            with self._state_lock:
                del self._pending[key]
            with pending.changed:
                pending.result = result
                pending.error = error
                pending.done = True
                pending.changed.notify_all()

    def _translate_uncached(
        self, cleaned: str, gear: int, direction: str, glossary_snap: GlossarySnapshot,
        on_delta: DeltaCallback | None, is_cancelled: CancelCheck | None,
        *, preferred_slot: int | None = None,
    ) -> TranslationResult:
        markdown_mode = is_markdown_text(cleaned)
        protected_text, code_blocks = protect_code_fences(cleaned) if markdown_mode else (cleaned, CodeBlocks(""))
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
        raw_output, usage, model = self._run_turn(
            gear=gear,
            prompt=prompt,
            on_delta=delta_cb,
            preferred_slot=preferred_slot,
            is_cancelled=is_cancelled,
        )
        duration_ms = int((time.perf_counter() - t0) * 1000)

        # A final delta can discover a disconnected client just as the worker returns.
        # Stop before either the shared or forced path can publish its result.
        check_cancelled(is_cancelled)
        if code_blocks:
            _check_code_blocks(raw_output, gear, len(code_blocks), code_blocks.prefix)
        restored_raw = restore_code_fences(raw_output, code_blocks) if code_blocks else raw_output
        if gear == 1:
            translation, naming = parse_gear1_output(restored_raw)
            if markdown_mode:
                translation = strip_spurious_markdown_fence(cleaned, translation)
            if not translation.strip():
                raise WorkerStreamError("模型未返回有效译文，请重试。")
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
            if (not variants or any(not v["text"].strip() for v in variants)
                    or len({v["index"] for v in variants}) != len(variants)):
                raise WorkerStreamError("精修结果缺少译文或版本编号重复，请重试。")
            first_text = variants[0]["text"]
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

        if code_blocks and result.checked_fences() is None:
            raise WorkerStreamError("译文中的代码块与原文不一致，请重试。")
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
        glossary_snap = self._cache_snapshot(1)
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

        # Group before lookup so duplicate segments cost one probe and one history write.
        for entry in normalized:
            dedup_groups.setdefault((entry["direction"], entry["text"]), []).append(entry)

        stamp = self._begin_translation(bypass_cache)
        writers = {
            pair: self._translation_writer(pair[1], 1, pair[0], glossary_snap.fingerprint, bypass_cache, stamp)
            for pair in dedup_groups
        }

        def emit_cached(pair: tuple[str, str], hit: TranslationResult) -> None:
            if record_history:
                writers[pair](hit, history=True)
            _emit_group(dedup_groups.pop(pair), hit.translation, hit.direction, hit.model, True, 0)

        if not bypass_cache:
            for pair in list(dedup_groups):
                check_cancelled(is_cancelled)
                direction, text = pair
                local = self._local_translation(text, direction, glossary_snap)
                if local is not None:
                    if record_history:
                        writers[pair](local, history=True)
                    _emit_group(dedup_groups.pop(pair), local.translation, direction, local.model,
                                False, local.duration_ms)
                    continue
                hit = self.cache.get(text, 1, direction, glossary_snap.fingerprint)
                if hit is not None:
                    emit_cached(pair, hit)
            if dedup_groups and self.store is not None:
                hits = self.store.get_cached_many(list(dedup_groups), 1, glossary_snap.fingerprint)
                for pair in list(dedup_groups):
                    check_cancelled(is_cancelled)
                    if pair in hits:
                        writers[pair](hits[pair], cache=True)
                        emit_cached(pair, hits[pair])

        if not dedup_groups:
            return [results_by_pos[i] for i in range(len(normalized)) if i in results_by_pos]

        concurrency = max(1, min(4, self.config.batch_concurrency))

        # 2. Pack up to max_batch_items (15) per turn so per-turn initiation cost (~1.7s) is amortized,
        # while streaming @@0@@, @@1@@, ... out immediately in reading order; fan out to Slot 1 only when > 1 batch!
        tasks: list[tuple[int, str, list[tuple[str, list[dict]]]]] = []
        slot_cursor = 0
        isolated_documents = set()

        for direction in ("en2zh", "zh2en"):
            unique_items = [
                (txt, grp) for (d, txt), grp in dedup_groups.items() if d == direction
            ]
            if not unique_items:
                continue

            cur_shard: list[tuple[str, list[dict]]] = []
            cur_chars = 0
            for txt, grp in unique_items:
                # Keep document placeholders out of the numbered paragraph protocol.
                if contains_batch_marker(txt) or (("```" in txt or "~~~" in txt) and protect_code_fences(txt)[1]):
                    isolated_documents.add(txt)
                    tasks.append((slot_cursor % concurrency, direction, [(txt, grp)]))
                    slot_cursor += 1
                    continue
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
                isolated = txt in isolated_documents
                last_p = [0.0]

                def _single_delta(partial_raw: str) -> None:
                    if on_partial is None:
                        return
                    now = time.perf_counter()
                    if now - last_p[0] < 0.06:
                        return
                    preview = partial_raw.strip() if isolated else partial_raw.split("NAMING:")[0].strip()
                    if preview:
                        last_p[0] = now
                        for entry in grp:
                            on_partial({"id": entry["id"], "text": preview})

                if isolated:
                    tr = self._translate_uncached(txt, 1, direction, glossary_snap, _single_delta,
                                                  is_cancelled, preferred_slot=slot_id)
                    writers[(direction, txt)](tr, cache=True, history=record_history)
                    _emit_group(grp, tr.translation, direction, tr.model, False, tr.duration_ms)
                    return

                hint = glossary_snap.format_hint_for_text(txt)
                prompt = build_gear1_turn_prompt(txt, direction, False, hint, markdown_mode=False)
                raw_out, _, model = self._run_turn(
                    gear=1,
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
                    model=model,
                    raw_output=cleaned_out,
                    translation=cleaned_out,
                    duration_ms=elapsed,
                    cached=False,
                    is_markdown=False,
                )
                writers[(direction, txt)](tr, cache=True, history=record_history)
                _emit_group(
                    grp,
                    translation=cleaned_out,
                    direction=direction,
                    model=model,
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

            last_preview: dict[int, str] = {}
            emitted_indices: set[int] = set()
            last_partial_ts: dict[int, float] = {}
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
                    model=model,
                    raw_output=translated_text,
                    translation=translated_text,
                    duration_ms=elapsed,
                    cached=False,
                    is_markdown=False,
                )
                writers[(direction, src_txt)](tr, cache=True, history=record_history)
                _emit_group(
                    grp,
                    translation=translated_text,
                    direction=direction,
                    model=model,
                    cached=False,
                    duration_ms=elapsed,
                )

            def _on_batch_delta(partial: str) -> None:
                # A disconnected turn may be replaced by a different worker or provider.
                # Keep even closed segments provisional until the turn succeeds.
                if on_partial is None:
                    return
                completed, active, _ = checked_batch_segments(partial, len(shard), final=False)
                now = time.perf_counter()
                if active and now - last_partial_ts.get(active[0], -1) >= 0.06:
                    completed.setdefault(*active)
                for idx, preview in sorted(completed.items()):
                    if not 0 <= idx < len(shard) or last_preview.get(idx) == preview:
                        continue
                    last_preview[idx] = preview
                    last_partial_ts[idx] = now
                    for entry in shard[idx][1]:
                        on_partial({"id": entry["id"], "text": preview})

            raw_output, _, model = self._run_turn(
                gear=1,
                preferred_slot=slot_id,
                prompt=prompt,
                on_delta=_on_batch_delta,
                is_cancelled=is_cancelled,
            )
            final_map, _, invalid = checked_batch_segments(raw_output, len(shard), final=True)
            for local_idx, out_txt in sorted(final_map.items()):
                _store_and_emit(local_idx, out_txt)

            if invalid:
                raise WorkerStreamError("批量译文的段落编号异常，请重试未完成的段落。")

            # Safety net: recover any paragraph whose prefix was omitted by the model
            for local_idx, (src_txt, grp) in enumerate(shard):
                if local_idx in emitted_indices:
                    continue
                if is_cancelled is not None and is_cancelled():
                    break
                fallback = self._translate_uncached(src_txt, 1, direction, glossary_snap, None, is_cancelled)
                writers[(direction, src_txt)](fallback, cache=True, history=record_history)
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

    def _record_history(self, result: TranslationResult, *, stamp: int, forced: bool) -> None:
        if self.store is not None:
            self.store.record(result, stamp=stamp, forced=forced)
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
        offset: int = 0,
    ) -> list[dict]:
        """Return Translation Records newest-first with optional search and favorite filter."""
        if self.store is not None:
            return self.store.list_records(query=query, starred_only=starred_only, limit=limit, offset=offset)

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
        start = max(0, offset)
        return items[start : start + max(1, limit)]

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
        with self._state_lock:
            live_tutor_model = self._tutor_worker.model if self._tutor_worker is not None else None
        if live_tutor_model is not None and live_tutor_model != gear2_model:
            self._reap_idle_tutor()

    def _run_backup(self, gear, prompt, is_cancelled):
        instructions = build_worker_instructions(gear, "")
        if self.config.antigravity_enabled:
            try:
                while not self._agy_lock.acquire(timeout=0.2):
                    check_cancelled(is_cancelled)
                try:
                    check_cancelled(is_cancelled)
                    self._emit_status("warming", "Codex 不可用，正在使用 Antigravity CLI")
                    output, usage = antigravity.translate(instructions, prompt, is_cancelled)
                    return output, usage, "Antigravity CLI"
                finally:
                    self._agy_lock.release()
            except (WorkerStreamError, OSError) as exc:
                check_cancelled(is_cancelled)
                if not self.config.fallback.enabled:
                    detail = str(exc) if isinstance(exc, WorkerStreamError) else "无法运行 Antigravity CLI"
                    self._emit_status("error", detail)
                    raise WorkerStreamError(f"Codex 不可用，{detail}") from None
        check_cancelled(is_cancelled)
        backup = self.config.fallback
        self._emit_status("warming", f"正在使用备用模型 {backup.model}")
        try:
            output, usage = backup.complete(instructions, prompt)
        except RuntimeError as exc:
            check_cancelled(is_cancelled)
            self._emit_status("error", str(exc))
            raise WorkerStreamError(f"CLI 不可用，{exc}") from None
        return output, usage, f"API · {backup.model}"

    def _run_turn(
        self, gear: int, prompt: str, on_delta: DeltaCallback | None,
        is_cancelled: CancelCheck | None, preferred_slot: int | None = None,
    ) -> tuple[str, dict, str]:
        """Try Codex recovery, then Antigravity CLI and the optional API."""
        model = self.config.gear1_model if gear == 1 else self.config.gear2_model
        try:
            if gear == TUTOR_GEAR:
                output, usage = self._run_tutor_turn(prompt, on_delta, is_cancelled)
            elif preferred_slot is not None:
                output, usage = self._run_pool_turn_with_recovery(
                    preferred_slot=preferred_slot, prompt=prompt, on_delta=on_delta, is_cancelled=is_cancelled)
            else:
                output, usage = self._run_with_recovery(gear, prompt, on_delta, is_cancelled)
        except (WorkerStreamError, FileNotFoundError, PermissionError, TimeoutError):
            check_cancelled(is_cancelled)
            if not (self.config.antigravity_enabled or self.config.fallback.enabled):
                raise
            output, usage, model = self._run_backup(gear, prompt, is_cancelled)
            check_cancelled(is_cancelled)
            self._emit_status("ready", f"备用模型 {model}")
            # Batch results are committed after the caller receives the actual model name.
            if on_delta and preferred_slot is None:
                on_delta(output)
        else:
            if gear == 1:
                self._emit_status("ready", "1档热备")
        return output, usage, model

    def _run_with_recovery(
        self,
        gear: int,
        prompt: str,
        on_delta: DeltaCallback | None,
        is_cancelled: CancelCheck | None,
    ) -> tuple[str, dict]:
        if gear == 1:
            try:
                return self._run_pool_turn_with_recovery(0, prompt, on_delta, is_cancelled)
            except WorkerStreamError as exc:
                self._emit_status("error", str(exc))
                raise
        last_error: Exception | None = None
        for attempt in range(2):
            check_cancelled(is_cancelled)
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
                return raw_output, usage
            except WorkerStreamError as exc:
                last_error = exc
                if attempt == 0 and not _codex_limited(exc):
                    continue
                self._emit_status("error", str(exc))
                raise
        raise WorkerStreamError(str(last_error or "Unknown worker error"))

    def close(self) -> None:
        """Shutdown all active CLI workers and idle timers."""
        with self._state_lock:
            if self._closed:
                return
            self._closed = True
            self._pool_ready.notify_all()
            if self._gear2_idle_timer is not None:
                self._gear2_idle_timer.cancel()
                self._gear2_idle_timer = None
            if self._aux_idle_timer is not None:
                self._aux_idle_timer.cancel()
                self._aux_idle_timer = None
            if self._tutor_idle_timer is not None:
                self._tutor_idle_timer.cancel()
                self._tutor_idle_timer = None
            workers = [
                w
                for w in (self._gear1_worker, self._gear2_worker, self._tutor_worker, *self._aux_workers, *self._warming)
                if w is not None
            ]
            self._gear1_worker = None
            self._gear2_worker = None
            self._tutor_worker = None
            for idx in range(len(self._aux_workers)):
                self._aux_workers[idx] = None
        for worker in workers:
            worker.close()
        if self.store is not None:
            self.store.close()
