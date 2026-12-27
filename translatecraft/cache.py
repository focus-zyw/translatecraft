"""Thread-safe LRU translation cache and shared result models."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field, replace
import threading

from .prompts import protect_code_fences


@dataclass(frozen=True, slots=True)
class TranslationResult:
    """Completed or cached translation result across Gear 1 and Gear 2."""

    source_text: str
    direction: str
    gear: int
    model: str
    raw_output: str
    translation: str
    naming_suggestions: tuple[str, ...] = ()
    variants: tuple[dict[str, str], ...] = ()
    note: str = ""
    duration_ms: int = 0
    cached: bool = False
    is_markdown: bool = False
    usage: dict = field(default_factory=dict)

    def checked_fences(self) -> TranslationResult | None:
        """Treat older damaged translations as misses without evicting unrelated data."""
        if self.gear not in (1, 2) or ("```" not in self.source_text and "~~~" not in self.source_text):
            return self
        _, expected = protect_code_fences(self.source_text)
        if not expected:
            return self
        for text in [self.translation, *(v.get("text", "") for v in self.variants)]:
            # Include standalone output fences even when the provider omitted all prose.
            if protect_code_fences(text, include_standalone=True)[1] != expected:
                return None
        return self if self.is_markdown else replace(self, is_markdown=True)


class TranslationCache:
    """Thread-safe bounded LRU cache keyed by normalized text, gear, direction, and glossary."""

    def __init__(self, max_size: int = 256) -> None:
        self._max_size = max(1, max_size)
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[str, int, str, str], TranslationResult] = OrderedDict()

    @staticmethod
    def make_key(
        text: str,
        gear: int,
        direction: str,
        glossary_fingerprint: str,
    ) -> tuple[str, int, str, str]:
        """Build a canonical cache key for a translation request."""
        return (text.strip(), gear, direction, glossary_fingerprint)

    def get(
        self,
        text: str,
        gear: int,
        direction: str,
        glossary_fingerprint: str,
    ) -> TranslationResult | None:
        """Retrieve a cached result with ``cached=True`` and ``duration_ms=0`` if present."""
        key = self.make_key(text, gear, direction, glossary_fingerprint)
        with self._lock:
            item = self._entries.get(key)
            if item is None:
                return None
            self._entries.move_to_end(key)
        return replace(item, cached=True, duration_ms=0).checked_fences()

    def put(self, glossary_fingerprint: str, result: TranslationResult) -> None:
        """Insert or update a translation result in the LRU cache."""
        key = self.make_key(result.source_text, result.gear, result.direction, glossary_fingerprint)
        with self._lock:
            self._entries[key] = replace(result, cached=False)
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_size:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        """Evict all cached entries."""
        with self._lock:
            self._entries.clear()
