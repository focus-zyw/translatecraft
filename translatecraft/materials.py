"""Personal materials and immutable revisions, independent of cache and history."""
import hashlib
import sqlite3
import time

from . import ecdict, pronunciation

KINDS = {"final": "定稿", "word": "生词", "sentence": "例句", "expression": "表达",
         "grammar": "语法点", "mistake": "错题"}
STUDY = {"grammar", "mistake"}

_MATERIALS = """
CREATE TABLE IF NOT EXISTS personal_materials (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    source_text TEXT NOT NULL,
    direction TEXT NOT NULL,
    topic TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    current_version INTEGER NOT NULL DEFAULT 0,
    UNIQUE(kind, source_text, direction, topic)
);
"""
SCHEMA = _MATERIALS + """
CREATE INDEX IF NOT EXISTS idx_material_recent ON personal_materials(kind, updated_at DESC, id DESC);
CREATE TABLE IF NOT EXISTS study_lessons (
    material_id INTEGER NOT NULL REFERENCES personal_materials(id) ON DELETE CASCADE,
    mode TEXT NOT NULL CHECK(mode IN ('recall','dictation')),
    PRIMARY KEY(material_id,mode)
);
-- Existing enrollments keep their original task keys until explicitly removed.
-- INSERT OR IGNORE on an already enrolled lesson must not rotate its identity.
CREATE TABLE IF NOT EXISTS study_enrollments (
    material_id INTEGER NOT NULL,
    mode TEXT NOT NULL,
    token TEXT NOT NULL,
    PRIMARY KEY(material_id,mode),
    FOREIGN KEY(material_id,mode) REFERENCES study_lessons(material_id,mode) ON DELETE CASCADE
);
CREATE TRIGGER IF NOT EXISTS identify_study_enrollment AFTER INSERT ON study_lessons
BEGIN
    INSERT INTO study_enrollments VALUES (NEW.material_id,NEW.mode,lower(hex(randomblob(16))));
END;
CREATE TABLE IF NOT EXISTS material_schedule (
    material_id INTEGER PRIMARY KEY REFERENCES personal_materials(id) ON DELETE CASCADE,
    introduced TEXT NOT NULL,
    last_day TEXT NOT NULL,
    rating TEXT NOT NULL,
    attempts INTEGER NOT NULL,
    interval_days INTEGER NOT NULL,
    due INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_material_due ON material_schedule(due);
-- Keep only aggregate counts when deleting a material cascades to its schedule.
CREATE TABLE IF NOT EXISTS deleted_introductions (
    day TEXT PRIMARY KEY,
    total INTEGER NOT NULL
);
CREATE TRIGGER IF NOT EXISTS count_deleted_introductions
AFTER DELETE ON material_schedule BEGIN
    INSERT INTO deleted_introductions(day,total) VALUES(OLD.introduced,1)
    ON CONFLICT(day) DO UPDATE SET total=total+1;
END;
-- A card may be reviewed many times on a later day but contributes one card.
CREATE TABLE IF NOT EXISTS deleted_reviewed_cards (
    day TEXT PRIMARY KEY,
    total INTEGER NOT NULL
);
CREATE TRIGGER IF NOT EXISTS count_deleted_reviewed_cards
AFTER DELETE ON material_schedule BEGIN
    INSERT INTO deleted_reviewed_cards(day,total) VALUES(OLD.last_day,1)
    ON CONFLICT(day) DO UPDATE SET total=total+1;
END;
CREATE TABLE IF NOT EXISTS material_origins (
    material_id INTEGER NOT NULL REFERENCES personal_materials(id) ON DELETE CASCADE,
    channel TEXT NOT NULL CHECK(channel IN ('web','hud','extension')),
    PRIMARY KEY(material_id, channel)
);
CREATE TABLE IF NOT EXISTS material_versions (
    material_id INTEGER NOT NULL REFERENCES personal_materials(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    content TEXT NOT NULL,
    generated TEXT NOT NULL,
    model TEXT NOT NULL,
    gear INTEGER NOT NULL,
    variant TEXT NOT NULL,
    restored_from INTEGER,
    created_at INTEGER NOT NULL,
    PRIMARY KEY(material_id, version)
);
-- A restored database can issue the same version number for different content.
-- Leave existing revisions untagged so their ledger keys remain valid.
CREATE TABLE IF NOT EXISTS study_revisions (
    material_id INTEGER NOT NULL,
    version INTEGER NOT NULL,
    token TEXT NOT NULL,
    PRIMARY KEY(material_id,version),
    FOREIGN KEY(material_id,version) REFERENCES material_versions(material_id,version) ON DELETE CASCADE
);
CREATE TRIGGER IF NOT EXISTS identify_study_revision AFTER INSERT ON material_versions
BEGIN
    INSERT INTO study_revisions VALUES (NEW.material_id,NEW.version,lower(hex(randomblob(16))));
END;
CREATE TABLE IF NOT EXISTS material_details (
    material_id INTEGER NOT NULL,
    version INTEGER NOT NULL,
    context TEXT NOT NULL,
    notes TEXT NOT NULL,
    us TEXT NOT NULL,
    uk TEXT NOT NULL,
    PRIMARY KEY(material_id, version),
    FOREIGN KEY(material_id, version) REFERENCES material_versions(material_id, version) ON DELETE CASCADE
);
"""

_VERSIONS = """SELECT v.*, d.context, d.notes, d.us, d.uk
               FROM material_versions v LEFT JOIN material_details d USING(material_id, version)"""
_FIELDS = ("context", "notes", "us", "uk")


def initialize(db):
    """Upgrade the former sentence-only unique constraint without renumbering revisions."""
    db.create_function("word_matches", 2, lambda text, tag: int(tag in ecdict.profile(text).get("tags", [])))
    db.create_function("word_lemma", 1, lambda text: ecdict.profile(text).get("lemma", ""))
    # executescript commits pending work before running its first statement.
    # Start the transaction inside it so DDL and origin backfill roll back together.
    db.commit()
    columns = {r[1] for r in db.execute("PRAGMA table_info(personal_materials)")}
    rebuild = bool(columns) and "topic" not in columns
    if rebuild:
        db.execute("PRAGMA foreign_keys=OFF")
    try:
        with db:
            db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
            db.execute("""INSERT OR IGNORE INTO material_origins(material_id,channel)
                          SELECT id,'web' FROM personal_materials m WHERE NOT EXISTS
                          (SELECT 1 FROM material_origins WHERE material_id=m.id)""")
            # A concurrent opener may have completed the rebuild while we waited.
            if any(r[1] == "topic" for r in db.execute("PRAGMA table_info(personal_materials)")):
                return
            db.execute(_MATERIALS.replace("personal_materials", "materials_upgrade"))
            cols = "id,kind,source_text,direction,created_at,updated_at,current_version"
            db.execute(f"INSERT INTO materials_upgrade({cols}) SELECT {cols} FROM personal_materials")
            db.execute("""UPDATE sqlite_sequence SET seq=max(seq,coalesce(
                       (SELECT seq FROM sqlite_sequence WHERE name='personal_materials'),0))
                       WHERE name='materials_upgrade'""")
            db.execute("DROP TABLE personal_materials")
            db.execute("ALTER TABLE materials_upgrade RENAME TO personal_materials")
            db.execute("CREATE INDEX idx_material_recent ON personal_materials(kind, updated_at DESC, id DESC)")
            if db.execute("PRAGMA foreign_key_check(material_versions)").fetchone():
                raise sqlite3.IntegrityError("材料版本关联异常")
    finally:
        db.execute("PRAGMA foreign_keys=ON")


class Conflict(Exception):
    """Another editor changed or removed this material."""


def _text(data, key, maximum=100000, optional=False):
    value = data.get(key, "")
    if (not isinstance(value, str) or len(value) > maximum or "\x00" in value
            or not optional and not value.strip()):
        raise ValueError(f"字段 {key} 为空或过长（最多 {maximum} 字）")
    return value


def _number(data, key, minimum=1):
    value = data.get(key)
    if type(value) is not int or not minimum <= value <= 2**63 - 1:
        raise ValueError("无效的材料编号或版本")
    return value


def _identity(data, kind):
    direction = data.get("direction") if kind == "final" else data.get("direction", "en2zh")
    if kind != "final":
        source = _text(data, "source_text", 200 if kind == "word" else 10000)
        if direction != "en2zh" or not any(c.isascii() and c.isalpha() for c in source):
            raise ValueError("请填写英文原文。")
        if kind in STUDY:
            return source, direction, _text(data, "topic", 2200, optional=True).strip()
        return " ".join(source.split()), direction, ""
    if direction not in ("zh2en", "en2zh"):
        raise ValueError("无效的翻译方向")
    return _text(data, "source_text").strip(), direction, ""


def _find(db, data, kind):
    if "id" in data:
        return db.execute("SELECT * FROM personal_materials WHERE kind=? AND id=?",
                          (kind, _number(data, "id"))).fetchone()
    return db.execute("SELECT * FROM personal_materials WHERE kind=? AND source_text=? AND direction=? AND topic=?",
                      (kind, *_identity(data, kind))).fetchone()


def _revision_token(db, mid, version):
    row = db.execute("SELECT token FROM study_revisions WHERE material_id=? AND version=?",
                     (mid, version)).fetchone()
    # Pre-upgrade revisions have no token. Distinguish them from newer branches.
    return row[0] if row else ""


def _detail(db, row, editor=False):
    if row is None:
        return None
    query = _VERSIONS + " WHERE v.material_id=? ORDER BY v.version DESC"
    versions = db.execute(query + (" LIMIT 1" if editor else ""), (row["id"],))
    origins = db.execute("SELECT channel FROM material_origins WHERE material_id=? ORDER BY channel", (row["id"],))
    result = {**dict(row), "versions": [dict(v) for v in versions], "origins": [r[0] for r in origins]}
    result["revision_token"] = _revision_token(db, row["id"], row["current_version"])
    if editor:
        index = db.execute("""SELECT version, created_at, variant, restored_from FROM material_versions
                              WHERE material_id=? ORDER BY version DESC""", (row["id"],))
        result["version_index"] = [dict(v) for v in index]
    if row["kind"] == "word":
        result["vocabulary"] = ecdict.study_word(row["source_text"])
    return result


def _editor_match(db, material, query):
    """Return at most one extra revision, newest first, in the editor's read transaction."""
    needle = query.lower()
    if not needle or needle in material["source_text"].lower() or needle in material["topic"].lower():
        return None

    def matches(row):
        return any(needle in (row[key] or "").lower() for key in ("content", "generated", *_FIELDS))

    if matches(material["versions"][0]):
        return None
    rows = db.execute(_VERSIONS + " WHERE v.material_id=? AND v.version<? ORDER BY v.version DESC",
                      (material["id"], material["current_version"]))
    return next((dict(row) for row in rows if matches(row)), None)


def _search(db, data, kind):
    q = _text(data, "query", 500, optional=True).strip()
    exam = data.get("exam", "")
    if exam != "" and (kind != "word" or exam not in ecdict.EXAMS):
        raise ValueError("无效的考试类别")
    offset = _number(data, "offset", 0) if "offset" in data else 0
    items = db.execute("""
        SELECT m.id, m.direction, m.updated_at, m.current_version, m.topic,
               coalesce(r.token,'') AS revision_token,
               (SELECT group_concat(channel) FROM material_origins WHERE material_id=m.id) AS channels,
               substr(m.source_text,1,160) AS source_text, substr(v.content,1,160) AS content
        FROM personal_materials m JOIN material_versions v
        ON v.material_id=m.id AND v.version=m.current_version
        LEFT JOIN study_revisions r ON r.material_id=m.id AND r.version=m.current_version
        WHERE m.kind=? AND (?='' OR word_matches(m.source_text,?))
          AND (?='' OR instr(lower(m.source_text),lower(?)) OR instr(lower(m.topic),lower(?)) OR
            (m.kind='word' AND instr(word_lemma(m.source_text),lower(?))) OR
            EXISTS (SELECT 1 FROM material_versions h LEFT JOIN material_details d USING(material_id, version)
                    WHERE h.material_id=m.id AND (instr(lower(h.content),lower(?))
                    OR instr(lower(h.generated),lower(?)) OR instr(lower(d.context),lower(?))
                    OR instr(lower(d.notes),lower(?)) OR instr(d.us,?) OR instr(d.uk,?))))
        ORDER BY m.updated_at DESC, m.id DESC LIMIT 21 OFFSET ?
    """, (kind, exam, exam, *([q] * 10), offset)).fetchall()
    results = [dict(row) for row in items[:20]]
    if kind == "word":
        for item in results:
            item["vocabulary"] = ecdict.profile(item["source_text"])
    return {"items": results, "has_more": len(items) > 20}


def capture_data(data):
    """Prepare the restricted quick-save payload outside the database lock."""
    if not isinstance(data, dict) or set(data) - {"kind", "english", "chinese"}:
        raise ValueError("无效的收藏内容")
    kind = data.get("kind")
    if kind not in ("word", "expression", "sentence"):
        raise ValueError("请选择生词、表达或例句")
    english = _text(data, "english", 10000).strip()
    chinese = _text(data, "chinese", 10000, optional=True).strip()
    if not any(c.isascii() and c.isalpha() for c in english):
        raise ValueError("请选择英文内容")
    us = ""
    if kind == "word":
        try:
            entry = pronunciation.lookup(english)
        except ValueError:
            raise ValueError("请选择一个英文单词，短语请收藏为表达") from None
        except OSError:
            entry = {"readings": [], "meaning": ecdict.lookup(english)}
        if entry["readings"]:
            us = entry["readings"][0]["ipa"]
        chinese = chinese or entry["meaning"]
    elif kind == "expression" and not chinese:
        chinese = ecdict.lookup(english)
    return dict(action="save", base=0, kind=kind, source_text=english, content=chinese,
                us=us, direction="en2zh")


def capture(db, data, channel):
    """One transaction. A duplicate can record its channel but never replace a user's revision."""
    row = _find(db, data, data["kind"])
    if row:
        db.execute("INSERT OR IGNORE INTO material_origins VALUES(?,?)", (row["id"], channel))
        return False
    exchange(db, data, channel)
    return True


def _library(db, data):
    kind = data.get("kind", "")
    origin = data.get("origin", "")
    days = data.get("days", 0)
    if (kind not in ("", "history", *KINDS) or origin not in ("", "web", "extension", "hud")
            or type(days) is not int or days not in (0, 1, 7, 30)):
        raise ValueError("无效的搜索范围")
    query = _text(data, "query", 500, optional=True).strip()
    offset = _number(data, "offset", 0) if "offset" in data else 0
    detail = "id" in data
    if detail and not kind:
        raise ValueError("请指定类型")
    params = dict(kind=kind, origin=origin, query=query, offset=offset,
                  since=int((time.time()-days*86400)*1000) if days else 0,
                  item=_number(data, "id") if detail else 0, size=100000 if detail else 160)
    rows = db.execute("""
        WITH entries AS (
            SELECT m.kind,m.id,m.source_text,v.content,m.topic,m.updated_at,m.direction,
                m.current_version,(SELECT group_concat(channel) FROM material_origins
                                    WHERE material_id=m.id) AS channels
            FROM personal_materials m JOIN material_versions v
                ON v.material_id=m.id AND v.version=m.current_version
            UNION ALL
            SELECT 'history',id,source_text,translation,'',updated_at*1000,direction,0,''
            FROM translation_records
        )
        SELECT kind,id,substr(source_text,1,:size) AS source_text,substr(content,1,:size) AS content,
            updated_at,direction,current_version,channels,topic FROM entries
        WHERE (:kind='' OR kind=:kind) AND (:item=0 OR id=:item) AND updated_at>=:since
            AND (:origin='' OR instr(channels,:origin))
            AND (:query='' OR instr(lower(source_text),lower(:query))
                OR instr(lower(content),lower(:query)) OR instr(lower(topic),lower(:query)))
        ORDER BY CASE kind WHEN 'final' THEN 0 WHEN 'history' THEN 2 ELSE 1 END,
            updated_at DESC,id DESC LIMIT 21 OFFSET :offset
    """, params).fetchall()
    items = [dict(row) for row in rows[:20]]
    if detail and kind != "history":
        for item in items:
            item["revision_token"] = _revision_token(db, item["id"], item["current_version"])
    return {"items": items, "more": len(rows)>20}


_LESSONS = """SELECT m.id,m.current_version,m.kind,l.mode,m.direction,m.created_at,
                   e.token AS enrollment,r.token AS revision_token
            FROM study_lessons l JOIN personal_materials m ON m.id=l.material_id
            LEFT JOIN study_revisions r ON r.material_id=m.id AND r.version=m.current_version
            LEFT JOIN study_enrollments e ON e.material_id=l.material_id AND e.mode=l.mode"""


def lesson_history_key(row):
    identity = f"{row['id']}/{row['created_at']}/{row['current_version']}/{row['mode']}"
    if row.get("revision_token"):
        identity += "/" + row["revision_token"]
    return hashlib.sha256(identity.encode()).hexdigest()


def lesson_task_key(row):
    history = lesson_history_key(row)
    if not row.get("enrollment"):
        return history
    return hashlib.sha256(f"{history}/{row['enrollment']}".encode()).hexdigest()


def exchange(db, data, channel="web"):
    """Caller owns the connection lock and transaction."""
    action = data.get("action")
    if action == "library":
        return _library(db, data)
    if action == "lessons":
        rows = db.execute(_LESSONS + " ORDER BY m.updated_at DESC,m.id DESC")
        return {"items": [dict(r) for r in rows]}
    if action in ("enroll", "unenroll"):
        mid, mode = _number(data, "id"), data.get("mode")
        if mode not in ("recall", "dictation"):
            raise ValueError("请选择听写或复述")
        row = db.execute("""SELECT m.current_version,m.kind,m.direction,m.source_text,v.content
            FROM personal_materials m JOIN material_versions v ON m.id=v.material_id AND m.current_version=v.version
            WHERE m.id=?""", (mid,)).fetchone()
        if not row or row["current_version"] != _number(data, "base"):
            raise Conflict("材料已变化，请刷新后重试")
        if action == "enroll":
            if "base_token" in data and (row["kind"] != data.get("kind")
                    or data["base_token"] != _revision_token(db, mid, row["current_version"])):
                raise Conflict("材料版本已变化，请重新打开材料。")
            english, chinese = row["source_text"], row["content"]
            if row["direction"] == "zh2en":
                english, chinese = chinese, english
            if not english.strip() or len(english)>500 or not any("a" <= c <= "z" for c in english.lower()):
                raise ValueError("请先保存一段不超过 500 字符的英文材料")
            if mode == "recall" and not chinese.strip():
                raise ValueError("复述练习需要中文提示，请先补充译文")
            db.execute("INSERT OR IGNORE INTO study_lessons VALUES (?,?)", (mid,mode))
        else:
            # Older clients only send the material version. Today also sends
            # the exact enrollment it displayed, checked under BEGIN IMMEDIATE.
            if "task" in data:
                lesson = db.execute(_LESSONS + " WHERE l.material_id=? AND l.mode=?", (mid, mode)).fetchone()
                if not lesson or data["task"] != lesson_task_key(dict(lesson)):
                    raise Conflict("练习已变化，请刷新今日学习后重试")
            db.execute("DELETE FROM study_lessons WHERE material_id=? AND mode=?", (mid, mode))
        return {"ok": True}
    kind = data.get("kind", "final")
    if not isinstance(kind, str) or kind not in KINDS:
        raise ValueError("无效的材料类型")
    if action == "search":
        return _search(db, data, kind)
    editor = data.get("editor_view") is True
    if action not in ("get", "revision", "save", "restore", "delete"):
        raise ValueError("未知材料操作")
    row = _find(db, data, kind)
    # A restored database can reuse the same numeric base on a different branch.
    # Check the original base even on read-only reconciliation after a lost reply.
    if "base_token" in data and row is not None:
        expected = _number(data, "base")
        if (not 1 <= expected <= row["current_version"] or
                data["base_token"] != _revision_token(db, row["id"], expected)):
            raise Conflict("材料版本已变化，请复制当前修改后重新打开。")
    if action == "revision":
        mid, version = _number(data, "id"), _number(data, "version")
        if "base_token" in data and version > _number(data, "base"):
            raise Conflict("所选版本不在当前材料快照中，请重新打开。")
        item = db.execute(_VERSIONS + " WHERE v.material_id=? AND v.version=?",
                          (mid, version)).fetchone() if row else None
        if item is None:
            raise ValueError("找不到所选版本，请重新打开材料。")
        return {"revision": dict(item)}
    if action == "get":
        result = {"material": _detail(db, row, editor)}
        if editor and row is not None and data.get("query"):
            result["match"] = _editor_match(db, result["material"], _text(data, "query", 500, optional=True).strip())
        if kind == "word" and row is None and "id" not in data:
            result["vocabulary"] = ecdict.study_word(data["source_text"])
        return result
    base = _number(data, "base", 0)
    if (row is None and ("id" in data or action != "save" or base)) or (row and row["current_version"] != base):
        raise Conflict("材料已被更新或删除，请复制当前修改后重新打开。")
    if action == "delete":
        db.execute("DELETE FROM personal_materials WHERE id=?", (row["id"],))
        return {"deleted": True}

    now = time.time_ns() // 1_000_000
    previous = _number(data, "version") if action == "restore" else base
    origin = None
    if previous:
        origin = db.execute(_VERSIONS + " WHERE v.material_id=? AND v.version=?",
                            (row["id"], previous)).fetchone()
        if origin is None:
            raise ValueError("找不到所选版本")
    if action == "save" and origin and kind != "final":
        # Partial edits inherit omitted fields. Explicit empty strings still clear them.
        data = {key: origin[key] or "" for key in ("content", *_FIELDS)} | data
    content = origin["content"] if action == "restore" else _text(data, "content", optional=kind != "final")
    details = (None,) * len(_FIELDS)
    if kind != "final":
        generated, model, gear, variant = "", "", 0, KINDS[kind]
        if kind in STUDY:
            if origin and (action == "restore" or "generated" not in data):
                generated, model = origin["generated"], origin["model"]
            else:
                generated = _text(data, "generated", optional=True)
                model = _text(data, "model", 256, optional=True)
        if action == "restore":
            details = tuple(origin[k] for k in _FIELDS)
        else:
            details = tuple(_text(data, k, 500 if k in ("us", "uk") else 10000, optional=True)
                            if k in ("notes", "context") or kind == "word" else "" for k in _FIELDS)
    elif origin and (action == "restore" or "generated" not in data):
        generated, model, gear, variant = (origin[k] for k in ("generated", "model", "gear", "variant"))
    else:
        generated = _text(data, "generated")
        model = _text(data, "model", 256, optional=True)
        gear = _number(data, "gear")
        if gear not in (1, 2):
            raise ValueError("无效的翻译档位")
        variant = _text(data, "variant", 160)

    if row is None:
        source, direction, topic = _identity(data, kind)
        mid = db.execute("""INSERT INTO personal_materials(kind,source_text,direction,topic,created_at,updated_at)
                            VALUES(?,?,?,?,?,?)""", (kind, source, direction, topic, now, now)).lastrowid
        db.execute("INSERT INTO material_origins VALUES(?,?)", (mid, channel))
    else:
        mid = row["id"]
        if action == "save":
            db.execute("INSERT OR IGNORE INTO material_origins VALUES(?,?)", (mid, channel))
        current = db.execute(_VERSIONS + " WHERE v.material_id=? AND v.version=?", (mid, base)).fetchone()
        keys = ("content", "generated", "model", "gear", "variant", *_FIELDS)
        if tuple(current[k] for k in keys) == (content, generated, model, gear, variant, *details):
            return {"material": _detail(db, row, editor), "unchanged": True}
    db.execute("""INSERT INTO material_versions
        (material_id,version,content,generated,model,gear,variant,restored_from,created_at)
        VALUES(?,?,?,?,?,?,?,?,?)""",
        (mid, base + 1, content, generated, model, gear, variant, previous if action == "restore" else None, now))
    if kind != "final":
        db.execute("INSERT INTO material_details(material_id,version,context,notes,us,uk) VALUES(?,?,?,?,?,?)",
                   (mid, base + 1, *details))
    db.execute("UPDATE personal_materials SET current_version=?, updated_at=? WHERE id=?", (base + 1, now, mid))
    return {"material": _detail(db, _find(db, {"id": mid}, kind), editor)}
