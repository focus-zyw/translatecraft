"""SQLite-backed persistent translation cache and searchable/starred Translation Record store."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sqlite3
import threading
import time

from .cache import TranslationResult


class TranslationStore:
    """Thread-safe SQLite persistence for cross-restart cache hits and Translation Records."""

    def __init__(
        self,
        db_path: Path | str,
        max_cache_entries: int = 1024,
        max_unstarred_records: int = 200,
    ) -> None:
        self.db_path = Path(db_path) if str(db_path) != ":memory:" else None
        if self.db_path is not None:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._max_cache_entries = max(32, max_cache_entries)
        self._max_unstarred_records = max(20, max_unstarred_records)
        self._lock = threading.Lock()
        target = str(self.db_path) if self.db_path is not None else ":memory:"
        self._conn = sqlite3.connect(target, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS translation_cache (
                    cache_key TEXT PRIMARY KEY,
                    source_text TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    gear INTEGER NOT NULL,
                    glossary_fp TEXT NOT NULL,
                    model TEXT NOT NULL,
                    raw_output TEXT NOT NULL,
                    translation TEXT NOT NULL,
                    naming_json TEXT NOT NULL,
                    variants_json TEXT NOT NULL,
                    note TEXT NOT NULL,
                    is_markdown INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_cache_updated
                    ON translation_cache(updated_at DESC);

                CREATE TABLE IF NOT EXISTS translation_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    dedup_key TEXT NOT NULL UNIQUE,
                    source_text TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    gear INTEGER NOT NULL,
                    model TEXT NOT NULL,
                    raw_output TEXT NOT NULL,
                    translation TEXT NOT NULL,
                    naming_json TEXT NOT NULL,
                    variants_json TEXT NOT NULL,
                    note TEXT NOT NULL,
                    duration_ms INTEGER NOT NULL DEFAULT 0,
                    cached INTEGER NOT NULL DEFAULT 0,
                    is_markdown INTEGER NOT NULL DEFAULT 0,
                    starred INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_records_updated
                    ON translation_records(updated_at DESC, id DESC);
                """
            )
            self._conn.commit()

    @staticmethod
    def _cache_hash(text: str, gear: int, direction: str, glossary_fp: str) -> str:
        raw = json.dumps([text.strip(), int(gear), direction, glossary_fp], ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @staticmethod
    def _record_hash(text: str, gear: int, direction: str) -> str:
        raw = json.dumps([text.strip(), int(gear), direction], ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get_cached(
        self,
        text: str,
        gear: int,
        direction: str,
        glossary_fp: str,
    ) -> TranslationResult | None:
        """Look up a persisted translation result in SQLite (returns ``cached=True, duration_ms=0``)."""
        key = self._cache_hash(text, gear, direction, glossary_fp)
        now = int(time.time())
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM translation_cache WHERE cache_key = ?",
                (key,),
            ).fetchone()
            if row is None:
                return None
            self._conn.execute(
                "UPDATE translation_cache SET updated_at = ? WHERE cache_key = ?",
                (now, key),
            )
            self._conn.commit()

        naming = tuple(json.loads(row["naming_json"] or "[]"))
        variants = tuple(json.loads(row["variants_json"] or "[]"))
        return TranslationResult(
            source_text=row["source_text"],
            direction=row["direction"],
            gear=int(row["gear"]),
            model=row["model"],
            raw_output=row["raw_output"],
            translation=row["translation"],
            naming_suggestions=naming,
            variants=variants,
            note=row["note"],
            duration_ms=0,
            cached=True,
            is_markdown=bool(row["is_markdown"]),
        )

    def put_cached(self, glossary_fp: str, result: TranslationResult) -> None:
        """Persist a translation result into the bounded SQLite cache."""
        key = self._cache_hash(result.source_text, result.gear, result.direction, glossary_fp)
        now = int(time.time())
        naming_json = json.dumps(list(result.naming_suggestions), ensure_ascii=False)
        variants_json = json.dumps(list(result.variants), ensure_ascii=False)

        with self._lock:
            self._conn.execute(
                """
                INSERT INTO translation_cache (
                    cache_key, source_text, direction, gear, glossary_fp, model,
                    raw_output, translation, naming_json, variants_json, note,
                    is_markdown, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    model = excluded.model,
                    raw_output = excluded.raw_output,
                    translation = excluded.translation,
                    naming_json = excluded.naming_json,
                    variants_json = excluded.variants_json,
                    note = excluded.note,
                    is_markdown = excluded.is_markdown,
                    updated_at = excluded.updated_at
                """,
                (
                    key,
                    result.source_text.strip(),
                    result.direction,
                    int(result.gear),
                    glossary_fp,
                    result.model,
                    result.raw_output,
                    result.translation,
                    naming_json,
                    variants_json,
                    result.note,
                    int(bool(result.is_markdown)),
                    now,
                ),
            )
            self._conn.execute(
                """
                DELETE FROM translation_cache
                WHERE cache_key NOT IN (
                    SELECT cache_key FROM translation_cache
                    ORDER BY updated_at DESC
                    LIMIT ?
                )
                """,
                (self._max_cache_entries,),
            )
            self._conn.commit()

    def record(self, result: TranslationResult) -> int:
        """Upsert a Translation Record while preserving any existing ``starred`` flag."""
        dedup = self._record_hash(result.source_text, result.gear, result.direction)
        now = int(time.time())
        naming_json = json.dumps(list(result.naming_suggestions), ensure_ascii=False)
        variants_json = json.dumps(list(result.variants), ensure_ascii=False)

        with self._lock:
            self._conn.execute(
                """
                INSERT INTO translation_records (
                    dedup_key, source_text, direction, gear, model, raw_output,
                    translation, naming_json, variants_json, note,
                    duration_ms, cached, is_markdown, starred, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                ON CONFLICT(dedup_key) DO UPDATE SET
                    model = excluded.model,
                    raw_output = excluded.raw_output,
                    translation = excluded.translation,
                    naming_json = excluded.naming_json,
                    variants_json = excluded.variants_json,
                    note = excluded.note,
                    duration_ms = excluded.duration_ms,
                    cached = excluded.cached,
                    is_markdown = excluded.is_markdown,
                    updated_at = excluded.updated_at
                """,
                (
                    dedup,
                    result.source_text.strip(),
                    result.direction,
                    int(result.gear),
                    result.model,
                    result.raw_output,
                    result.translation,
                    naming_json,
                    variants_json,
                    result.note,
                    int(result.duration_ms),
                    int(bool(result.cached)),
                    int(bool(result.is_markdown)),
                    now,
                ),
            )
            # Prune oldest unstarred records while keeping all starred favorites
            self._conn.execute(
                """
                DELETE FROM translation_records
                WHERE starred = 0 AND id NOT IN (
                    SELECT id FROM translation_records
                    WHERE starred = 0
                    ORDER BY updated_at DESC, id DESC
                    LIMIT ?
                )
                """,
                (self._max_unstarred_records,),
            )
            row = self._conn.execute(
                "SELECT id FROM translation_records WHERE dedup_key = ?",
                (dedup,),
            ).fetchone()
            self._conn.commit()
            return int(row["id"]) if row else 0

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict:
        return {
            "id": int(row["id"]),
            "source_text": row["source_text"],
            "direction": row["direction"],
            "gear": int(row["gear"]),
            "model": row["model"],
            "raw_output": row["raw_output"],
            "translation": row["translation"],
            "naming_suggestions": json.loads(row["naming_json"] or "[]"),
            "variants": json.loads(row["variants_json"] or "[]"),
            "note": row["note"],
            "duration_ms": int(row["duration_ms"]),
            "cached": bool(row["cached"]),
            "is_markdown": bool(row["is_markdown"]),
            "starred": bool(row["starred"]),
            "timestamp": int(row["updated_at"]),
        }

    def list_records(
        self,
        query: str = "",
        starred_only: bool = False,
        limit: int = 50,
    ) -> list[dict]:
        """Query Translation Records with optional substring search and starred filter."""
        clauses: list[str] = []
        params: list[object] = []
        q = query.strip()
        if starred_only:
            clauses.append("starred = 1")
        if q:
            escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like = f"%{escaped}%"
            clauses.append("(source_text LIKE ? ESCAPE '\\' OR translation LIKE ? ESCAPE '\\')")
            params.extend([like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT * FROM translation_records
            {where_sql}
            ORDER BY updated_at DESC, id DESC
            LIMIT ?
        """
        params.append(max(1, min(200, int(limit))))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def set_starred(self, record_id: int, starred: bool) -> bool:
        """Toggle favorite status on a Translation Record."""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE translation_records SET starred = ? WHERE id = ?",
                (1 if starred else 0, int(record_id)),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def delete_record(self, record_id: int) -> bool:
        """Delete a single Translation Record by ID."""
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM translation_records WHERE id = ?",
                (int(record_id),),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def clear_records(self, keep_starred: bool = True) -> int:
        """Delete Translation Records (preserving starred items when ``keep_starred=True``)."""
        with self._lock:
            if keep_starred:
                cur = self._conn.execute("DELETE FROM translation_records WHERE starred = 0")
            else:
                cur = self._conn.execute("DELETE FROM translation_records")
            self._conn.commit()
            return cur.rowcount

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass
