"""Local learning ledger. No transcripts, user answers or audio in this database."""
from contextlib import closing, nullcontext
from datetime import date, timedelta
import hashlib
import re
import sqlite3

from . import materials, speech_config

MODES = ("shadow", "listening", "dictation", "recall")
LANGS = ("en-US", "en-GB")


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS study_attempts(
        uid TEXT PRIMARY KEY, day TEXT NOT NULL, mode TEXT NOT NULL, task TEXT NOT NULL,
        lang TEXT NOT NULL, outcome TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS study_by_day ON study_attempts(day, mode, task, lang)")
    db.execute("CREATE INDEX IF NOT EXISTS study_by_task ON study_attempts(task, lang, mode, day)")
    db.execute("""CREATE TABLE IF NOT EXISTS study_pending(
        task TEXT NOT NULL, mode TEXT NOT NULL, lang TEXT NOT NULL, day TEXT NOT NULL,
        status TEXT NOT NULL, PRIMARY KEY(task, mode, lang))""")

    # Older clients insert exactly five values in study_pending. Keep that table
    # intact and track identified cards separately, without copying user text.
    db.execute("""CREATE TABLE IF NOT EXISTS study_open_attempts(
        uid TEXT PRIMARY KEY, task TEXT NOT NULL, mode TEXT NOT NULL, lang TEXT NOT NULL,
        day TEXT NOT NULL)""")

    # Preserve the request identity for idempotent retries. Completed history
    # continues to use the stable material-version key for totals and scheduling.
    db.execute("""CREATE TABLE IF NOT EXISTS study_grade_keys(
        uid TEXT PRIMARY KEY, task TEXT NOT NULL)""")


def _identity(body):
    key, mode, lang = (body.get(k) for k in ("task", "mode", "lang"))
    if (not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key)
            or mode not in MODES or lang not in LANGS):
        raise ValueError("无效的练习标识、类型或口音")
    return key, mode, lang


def _history_key(row):
    return hashlib.sha256(f"{row['id']}/{row['created_at']}/{row['current_version']}/{row['mode']}".encode()).hexdigest()


def _task_key(row):
    history = _history_key(row)
    if not row.get("enrollment"):
        return history
    return hashlib.sha256(f"{history}/{row['enrollment']}".encode()).hexdigest()


def _write(db, body, today, lessons):
    key, mode, lang = _identity(body)
    outcome = body.get("outcome")
    uid = body.get("attempt_id")
    pending = outcome in ("started", "skip")
    if not pending and outcome not in (("complete",) if mode == "shadow" else ("known", "retry")):
        raise ValueError("无效的练习结果")
    # Older pending notifications omit the ID. Desktop starts share an ID
    # with the final answer, which must win even if the start arrives last.
    opened = None
    if not pending or uid is not None:
        if not isinstance(uid, str) or not re.fullmatch("[0-9a-f]{32}", uid):
            raise ValueError("无效的提交编号")
        previous = db.execute("""SELECT a.day,coalesce(k.task,a.task),a.mode,a.lang,a.outcome
            FROM study_attempts a LEFT JOIN study_grade_keys k ON k.uid=a.uid
            WHERE a.uid=?""", (uid,)).fetchone()
        if previous:
            if previous[1:4] != (key, mode, lang) or (not pending and previous[4] != outcome):
                raise ValueError("提交编号与练习内容不一致")
            return {"saved": True, "duplicate": True, "day": previous[0]}
        opened = db.execute("SELECT task,mode,lang FROM study_open_attempts WHERE uid=?", (uid,)).fetchone()
        if opened and opened != (key, mode, lang):
            raise ValueError("提交编号与练习内容不一致")
    card = mode in ("dictation", "recall")
    # Already committed grades above remain verifiable even after material deletion.
    history = key
    if card:
        lesson = next((row for row in lessons if row["mode"] == mode and _task_key(row) == key), None)
        if lesson is None:
            raise materials.Conflict("材料已变化或已移出练习，请刷新今日学习")
        history = _history_key(lesson)
    if card and uid:
        if outcome == "started":
            if not opened:
                db.execute("INSERT INTO study_open_attempts VALUES (?,?,?,?,?)",
                           (uid, key, mode, lang, today.isoformat()))
                # Adopt the legacy task marker when continuing an unnumbered card.
                db.execute("DELETE FROM study_pending WHERE task=? AND mode=? AND lang=?", (key, mode, lang))
            return {"saved": True}
        db.execute("DELETE FROM study_open_attempts WHERE uid=?", (uid,))
    elif card and outcome == "skip" and "attempt_id" not in body:
        # Old clients omit the ID. Do not guess which of several cards to skip.
        candidates = db.execute("""SELECT uid FROM study_open_attempts
            WHERE task=? AND mode=? AND lang=? LIMIT 2""", (key, mode, lang)).fetchall()
        if len(candidates) > 1:
            raise ValueError("有多次未完成的练习，请刷新并指定要跳过的练习")
        if candidates:
            db.execute("DELETE FROM study_open_attempts WHERE uid=?", candidates[0])
    if pending:
        db.execute("INSERT OR REPLACE INTO study_pending VALUES (?,?,?,?,?)",
                   (key, mode, lang, today.isoformat(), outcome))
        return {"saved": True}
    db.execute("INSERT INTO study_attempts VALUES (?,?,?,?,?,?)",
               (uid, today.isoformat(), mode, history, lang, outcome))
    if history != key:
        db.execute("INSERT INTO study_grade_keys VALUES (?,?)", (uid, key))
    if not opened:
        db.execute("DELETE FROM study_pending WHERE task=? AND mode=? AND lang=?", (key, mode, lang))
    return {"saved": True, "duplicate": False, "day": today.isoformat()}


def _today(db, lessons, lang, today):
    if lang not in LANGS:
        raise ValueError("无效的练习口音")
    day = today.isoformat()
    done = [row[0] for row in db.execute(
        "SELECT DISTINCT task FROM study_attempts WHERE day=? AND lang=? AND mode='shadow'", (day, lang))]
    pending = {(key, mode): state for key, mode, state in db.execute(
        "SELECT task,mode,status FROM study_pending WHERE lang=? AND (status='started' OR day=?)", (lang, day))}
    # One row per task in Today. Resume the newest open attempt first. Repeated
    # starts do not change insertion order or hide other unfinished attempts.
    opened = {(key, mode): uid for key, mode, uid in db.execute(
        "SELECT task,mode,uid FROM study_open_attempts WHERE lang=? ORDER BY rowid", (lang,))}
    tasks = []
    if lessons:
        for row in lessons:
            mode = row["mode"]
            key = _task_key(row)
            history = _history_key(row)
            state = pending.get((key, mode))
            last = db.execute("""SELECT day,outcome FROM study_attempts
                WHERE task=? AND mode=? AND lang=? ORDER BY day DESC,rowid DESC LIMIT 1""",
                              (history, mode, lang)).fetchone()
            due = None
            if last:
                streak = 0
                for result, in db.execute("""SELECT outcome FROM study_attempts a
                    WHERE task=? AND mode=? AND lang=? AND rowid=(SELECT max(rowid)
                    FROM study_attempts WHERE task=a.task AND mode=a.mode AND lang=a.lang AND day=a.day)
                    ORDER BY day DESC LIMIT 3""", (history, mode, lang)):
                    if result != "known":
                        break
                    streak += 1
                due = date.fromisoformat(last[0]) + timedelta(days=(1, 2, 4, 7)[streak])
            status = ("done" if last and last[0] == day else state or
                      ("later" if due and due > today else "due"))
            task = dict(row, task=key, status=status, due=due.isoformat() if due else day)
            task.pop("enrollment", None)
            if (key, mode) in opened:
                task.update(status="started", attempt_id=opened[key, mode])
            tasks.append(task)
    tasks.sort(key=lambda t: (("started", "due", "skip", "done", "later").index(t["status"]), t["due"]))
    return dict(day=day, lang=lang, completed=done, tasks=tasks,
                skipped=[k for (k, m), s in pending.items() if m == "shadow" and s == "skip"])


def exchange(store, body, *, write, today=None):
    today = today or date.today()
    path = speech_config.RATE_FILE.with_name("practice.sqlite3")
    path.parent.mkdir(parents=True, exist_ok=True)
    # Always acquire the materials lock first, then the ledger. A concurrent
    # revision, deletion or unenrollment cannot slip between validation and commit.
    needs_plan = not write or body.get("mode") in ("dictation", "recall")
    plan = store.study_lessons(writing=write) if needs_plan and store and store.db_path is not None else nullcontext(())
    with plan as lessons, closing(sqlite3.connect(path, timeout=2)) as db, db:
        init(db)
        if write:
            db.execute("BEGIN IMMEDIATE")
            return _write(db, body, today, lessons)
        db.execute("BEGIN")  # Keep open cards and completed results on one snapshot.
        return _today(db, lessons, body.get("lang"), today)


def counts(db):
    init(db)
    result = {}
    for day, mode, count, tries, tests, passed in db.execute("""
        WITH sessions AS (
            SELECT day,mode,task,lang,min(rowid) AS first,count(*) AS tries,
                   min(day) OVER (PARTITION BY task,mode,lang) AS introduced
            FROM study_attempts GROUP BY day,mode,task,lang)
        SELECT s.day,s.mode,count(*),sum(tries),sum(s.day>introduced),
               sum(s.day>introduced AND a.outcome='known')
        FROM sessions s JOIN study_attempts a ON a.rowid=s.first GROUP BY s.day,s.mode
    """):
        stats = result.setdefault(day, dict(attempts=0, first=0, passed=0, completed=0))
        stats[mode] = count
        stats["attempts"] += tries
        stats["completed"] += count
        if mode in ("dictation", "recall"):
            stats["first"] += tests
            stats["passed"] += passed
    return result
