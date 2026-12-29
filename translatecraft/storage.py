"""SQLite-backed persistent translation cache and searchable/starred Translation Record store."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
import time

from .cache import TranslationResult
from . import materials, spaced_review, wordbooks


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
            self._conn.execute("PRAGMA foreign_keys=ON;")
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

                CREATE TABLE IF NOT EXISTS refresh_clock (
                    id INTEGER PRIMARY KEY CHECK(id=1), tick INTEGER NOT NULL
                );
                INSERT OR IGNORE INTO refresh_clock VALUES(1,0);
                CREATE TABLE IF NOT EXISTS forced_translations (
                    cache_key TEXT PRIMARY KEY REFERENCES translation_cache(cache_key) ON DELETE CASCADE,
                    dedup_key TEXT NOT NULL, started INTEGER NOT NULL, published INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_forced_record ON forced_translations(dedup_key);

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

                CREATE TABLE IF NOT EXISTS daily_reviews (
                    day TEXT PRIMARY KEY, known INTEGER NOT NULL, retry INTEGER NOT NULL
                );
                -- Daily receipts only confirm requests to this running instance.
                CREATE TEMP TABLE daily_grade_receipts (request_id TEXT UNIQUE NOT NULL);
                CREATE TABLE IF NOT EXISTS review_round (
                    position INTEGER PRIMARY KEY,
                    record_id INTEGER UNIQUE NOT NULL REFERENCES translation_records(id) ON DELETE CASCADE,
                    grade TEXT NOT NULL CHECK(grade IN ('pending','known','retry'))
                );
                CREATE TABLE IF NOT EXISTS review_revision (
                    id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL
                );
                INSERT OR IGNORE INTO review_revision VALUES(1,0);
                CREATE TABLE IF NOT EXISTS review_receipt (
                    id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, request_id TEXT NOT NULL
                );
                CREATE TRIGGER IF NOT EXISTS invalidate_removed_review
                AFTER DELETE ON review_round BEGIN
                    UPDATE review_revision SET revision=revision+1 WHERE id=1;
                END;
                CREATE TRIGGER IF NOT EXISTS finish_review_after_removal
                AFTER DELETE ON review_round WHEN OLD.grade != 'known'
                    AND NOT EXISTS (SELECT 1 FROM review_round WHERE grade != 'known')
                BEGIN
                    DELETE FROM review_round;
                END;
                CREATE TRIGGER IF NOT EXISTS remove_unstarred_review
                AFTER UPDATE OF starred ON translation_records WHEN NEW.starred = 0
                BEGIN
                    DELETE FROM review_round WHERE record_id = NEW.id;
                END;
                """
            )
            self._finish_review()
            materials.initialize(self._conn)
            wordbooks.initialize(self._conn)
            self._conn.commit()

    def collect_material(self, payload: dict, channel: str) -> bool:
        if self.db_path is None:
            raise ValueError("临时模式无法收藏")
        data = materials.capture_data(payload)
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            return materials.capture(self._conn, data, channel)

    @contextmanager
    def study_lessons(self, *, writing):
        """Keep enrollment and versions stable until the separate ledger commits."""
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE" if writing else "BEGIN")
            yield materials.exchange(self._conn, {"action": "lessons"})["items"]

    def material_request(self, data: dict) -> dict:
        with self._lock, self._conn:
            write = data.get("action") in ("capture", "save", "restore", "delete", "rate", "mastery", "book_save", "enroll", "unenroll")
            self._conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if data.get("action") in ("wordbooks", "mastery", "book_save"):
                return wordbooks.exchange(self._conn, data)
            if data.get("action") in ("daily", "rate"):
                return spaced_review.exchange(self._conn, data)
            origin = data.get("origin") if data.get("action") in ("save", "capture") else None
            channel = origin if origin in ("hud", "extension") else "web"
            if data.get("action") == "capture":
                if "id" in data or data.get("kind") not in ("word", "sentence", "expression"):
                    raise ValueError("请选择生词、表达或例句")
                payload = dict(data, action="save", base=0)
                return {"created": materials.capture(self._conn, payload, channel)}
            return materials.exchange(self._conn, data, channel)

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
        pair = (direction, text.strip())
        return self.get_cached_many([pair], gear, glossary_fp).get(pair)

    def get_cached_many(
        self, pairs: list[tuple[str, str]], gear: int, glossary_fp: str,
    ) -> dict[tuple[str, str], TranslationResult]:
        """Fetch unique (direction, text) pairs and refresh recency in bounded transactions."""
        keys = list(dict.fromkeys(self._cache_hash(t, gear, d, glossary_fp) for d, t in pairs))
        hits = {}
        for start in range(0, len(keys), 500):
            chunk = keys[start:start + 500]
            params = ",".join("?" for _ in chunk)
            with self._lock, self._conn:
                rows = self._conn.execute(
                    f"SELECT * FROM translation_cache WHERE cache_key IN ({params})", chunk
                ).fetchall()
                now = int(time.time())
                if any(row["updated_at"] != now for row in rows):
                    self._conn.execute(
                        f"UPDATE translation_cache SET updated_at = ? WHERE cache_key IN ({params})",
                        [now, *chunk],
                    )
            for row in rows:
                # Older builds could cache an empty translation after unwrapping Markdown.
                if gear == 1 and not row["translation"].strip():
                    continue
                hit = self._cached_result(row).checked_fences()
                if hit is not None:
                    hits[(row["direction"], row["source_text"])] = hit
        return hits

    @staticmethod
    def _cached_result(row: sqlite3.Row) -> TranslationResult:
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

    def _tick(self, advance: bool) -> int:
        if advance:
            self._conn.execute("UPDATE refresh_clock SET tick=tick+1 WHERE id=1")
        return self._conn.execute("SELECT tick FROM refresh_clock WHERE id=1").fetchone()[0]

    def refresh_stamp(self, forced: bool) -> int:
        """One clock read per request or batch. Only explicit refreshes advance it."""
        with self._lock, self._conn:
            return self._tick(forced)

    def _superseded(self, stamp, forced, *, cache_key=None, dedup_key=None) -> bool:
        if stamp is None:
            return False
        self._conn.execute("BEGIN IMMEDIATE")
        # Forced requests compete by start order. Other reads must see the publication.
        column = "started" if forced else "published"
        key = "cache_key" if cache_key is not None else "dedup_key"
        return self._conn.execute(
            f"SELECT 1 FROM forced_translations WHERE {key}=? AND {column}>? LIMIT 1",
            (cache_key or dedup_key, stamp),
        ).fetchone() is not None

    def put_cached(self, glossary_fp: str, result: TranslationResult, *, stamp=None, forced=False) -> bool:
        """Persist a translation result into the bounded SQLite cache."""
        key = self._cache_hash(result.source_text, result.gear, result.direction, glossary_fp)
        now = int(time.time())
        naming_json = json.dumps(list(result.naming_suggestions), ensure_ascii=False)
        variants_json = json.dumps(list(result.variants), ensure_ascii=False)

        with self._lock, self._conn:
            if self._superseded(stamp, forced, cache_key=key):
                return False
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
            if forced:
                dedup = self._record_hash(result.source_text, result.gear, result.direction)
                self._conn.execute("INSERT OR REPLACE INTO forced_translations VALUES(?,?,?,?)",
                                   (key, dedup, stamp, self._tick(True)))
            self._conn.execute(
                """
                DELETE FROM translation_cache
                WHERE rowid IN (
                    SELECT rowid FROM translation_cache
                    ORDER BY updated_at DESC, rowid DESC
                    LIMIT -1 OFFSET ?
                )
                """,
                (self._max_cache_entries,),
            )

        return True

    def record(self, result: TranslationResult, *, stamp=None, forced=False) -> int:
        """Upsert a Translation Record while preserving any existing ``starred`` flag."""
        dedup = self._record_hash(result.source_text, result.gear, result.direction)
        now = int(time.time())
        naming_json = json.dumps(list(result.naming_suggestions), ensure_ascii=False)
        variants_json = json.dumps(list(result.variants), ensure_ascii=False)

        with self._lock, self._conn:
            if self._superseded(stamp, forced, dedup_key=dedup):
                return 0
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
        offset: int = 0,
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
            LIMIT ? OFFSET ?
        """
        params.append(max(1, min(200, int(limit))))
        params.append(max(0, int(offset)))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def load_review(self) -> list[dict]:
        """Read current translations without keeping a second copy of the text."""
        return self.review_snapshot()[1]

    def _review_revision(self) -> int:
        return self._conn.execute("SELECT revision FROM review_revision WHERE id=1").fetchone()[0]

    def review_snapshot(self) -> tuple[int, list[dict]]:
        revision, cards, _ = self.review_state()
        return revision, cards

    def review_state(self) -> tuple[int, list[dict], str | None]:
        with self._lock, self._conn:
            self._conn.execute("BEGIN")
            revision = self._review_revision()
            receipt = self._conn.execute(
                "SELECT request_id FROM review_receipt WHERE id=1 AND revision=?", (revision,)
            ).fetchone()
            rows = self._conn.execute("""
                SELECT r.id, r.source_text, r.translation, r.direction, r.gear, q.grade
                FROM review_round q JOIN translation_records r ON r.id = q.record_id
                WHERE r.starred = 1 ORDER BY q.position
            """).fetchall()
        return revision, [dict(row) for row in rows], receipt[0] if receipt else None

    def _finish_review(self) -> None:
        self._conn.execute("""
            DELETE FROM review_round
            WHERE NOT EXISTS (SELECT 1 FROM review_round WHERE grade != 'known')
        """)

    def save_review(self, cards: list[dict], base: int | None = None, request_id: str | None = None) -> int:
        if request_id is not None and (not isinstance(request_id, str) or len(request_id) != 32
                                       or any(c not in "0123456789abcdef" for c in request_id)):
            raise ValueError("Invalid review request ID")
        if not isinstance(cards, list) or len(cards) > 50:
            raise ValueError("Invalid review size")
        seen = set()
        pending = False
        for card in cards:
            if not isinstance(card, dict):
                raise ValueError("Invalid card")
            key, grade = card.get("id"), card.get("grade")
            if type(key) is not int or not 0 < key < 2**63 or key in seen:
                raise ValueError("Invalid record id")
            if grade not in ("pending", "known", "retry") or (pending and grade != "pending"):
                raise ValueError("Invalid grade order")
            pending = grade == "pending"
            seen.add(key)
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            if base is not None and (type(base) is not int or base != self._review_revision()):
                raise materials.Conflict("复习进度已变化，请重新打开收藏复习。")
            previous = dict(self._conn.execute("SELECT record_id,grade FROM review_round"))
            self._conn.execute("DELETE FROM review_round")
            inserted = self._conn.executemany("""
                INSERT INTO review_round(position, record_id, grade)
                SELECT ?, id, ? FROM translation_records WHERE id = ? AND starred = 1
            """, [(i, c["grade"], c["id"]) for i, c in enumerate(cards)])
            # A stale history page can start a new round with a fresh revision
            # but removed favorites. Roll back instead of saving a partial round.
            if base is not None and inserted.rowcount != len(cards):
                raise materials.Conflict("收藏已变化，请刷新历史记录后重新复习。")
            graded = [grade for key, grade in self._conn.execute("SELECT record_id,grade FROM review_round")
                      if previous.get(key) == "pending" and grade != "pending"]
            if graded:
                self._conn.execute("""
                    INSERT INTO daily_reviews VALUES(date('now','localtime'),?,?)
                    ON CONFLICT(day) DO UPDATE SET known=known+excluded.known, retry=retry+excluded.retry
                """, (graded.count("known"), graded.count("retry")))
            self._finish_review()
            self._conn.execute("UPDATE review_revision SET revision=revision+1 WHERE id=1")
            revision = self._review_revision()
            # A completed round has no cards left. Keep only the latest commit marker.
            if request_id is not None:
                self._conn.execute("INSERT OR REPLACE INTO review_receipt VALUES(1,?,?)", (revision, request_id))
            else:
                self._conn.execute("DELETE FROM review_receipt")
            return revision

    def learning_counts(self):
        with self._lock:
            reviews = {day: (known, retry) for day, known, retry in
                       self._conn.execute("SELECT day,known,retry FROM daily_reviews")}
            favorites = self._conn.execute("SELECT count(*) FROM translation_records WHERE starred=1").fetchone()[0]
            pending = self._conn.execute("SELECT count(*) FROM review_round WHERE grade != 'known'").fetchone()[0]
            return reviews, favorites, pending

    def set_starred(self, record_id: int, starred: bool) -> bool:
        """Toggle favorite status on a Translation Record."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                "UPDATE translation_records SET starred = ? WHERE id = ?",
                (1 if starred else 0, int(record_id)),
            )
            return cur.rowcount > 0

    def delete_record(self, record_id: int) -> bool:
        """Delete a single Translation Record by ID."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                "DELETE FROM translation_records WHERE id = ?",
                (int(record_id),),
            )
            return cur.rowcount > 0

    def clear_records(self, keep_starred: bool = True) -> int:
        """Delete Translation Records (preserving starred items when ``keep_starred=True``)."""
        with self._lock, self._conn:
            if keep_starred:
                cur = self._conn.execute("DELETE FROM translation_records WHERE starred = 0")
            else:
                cur = self._conn.execute("DELETE FROM translation_records")
            return cur.rowcount

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass
