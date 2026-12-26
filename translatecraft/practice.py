"""Local training preferences and completed sides. No text, audio, URLs or keys."""

from contextlib import closing
from hashlib import sha256
import json
import re
import sqlite3
from uuid import uuid4

from . import learning, speech_config


OPTIONS = {"order": ("both", "reverse", "source", "target"),
           "rounds": (1, 2, 3, 5), "gap": ("auto", 0, 2, 4, 6)}


def material_id(lang, source, target):
    parts = [lang, *(s.strip().replace("\r\n", "\n") for s in (source, target))]
    return sha256(json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def total(order, rounds):
    return rounds * (2 if order in ("both", "reverse") else 1)


def _validate(values):
    if not isinstance(values, dict) or not values or not values.keys() <= OPTIONS.keys():
        raise ValueError("无效训练设置")
    for name, value in values.items():
        if type(value) not in (int, str) or value not in OPTIONS[name]:
            raise ValueError("无效训练参数")


class StaleProgress(ValueError):
    """A checkpoint arrived after another client advanced or restarted training."""


def exchange(body, *, require_resume=False):
    if not isinstance(body, dict) or not body.keys() <= {"key", "prefs", "progress", "session", "stage"}:
        raise ValueError("无效训练请求")
    key = body.get("key")
    if key is not None and (not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key)):
        raise ValueError("无效训练标识")
    if "session" in body:
        session = body["session"]
        if "progress" not in body or (session is not None and (
                not isinstance(session, str) or not re.fullmatch("[0-9a-f]{32}", session))):
            raise ValueError("无效训练会话")
    if "prefs" in body:
        _validate(body["prefs"])
    if "progress" in body:
        item = body["progress"]
        if not key or not isinstance(item, dict) or set(item) != {"order", "rounds", "done"}:
            raise ValueError("无效训练记录")
        _validate({"order": item["order"], "rounds": item["rounds"]})
        if type(item["done"]) is not int or not 0 <= item["done"] <= total(item["order"], item["rounds"]):
            raise ValueError("无效训练进度")

    stage = body.get("stage", False)
    if type(stage) is not bool or (stage and ("progress" not in body or item["done"] != 0 or "session" in body)):
        raise ValueError("无效训练起点")

    path = speech_config.RATE_FILE.with_name("practice.sqlite3")
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=0.5)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS progress (key TEXT PRIMARY KEY, data TEXT NOT NULL)")
        for name, value in body.get("prefs", {}).items():
            db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (name, json.dumps(value)))
        if "progress" in body:
            learning.init(db)
            if not db.in_transaction:
                db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT data FROM progress WHERE key=?", (key,)).fetchone()
            previous = json.loads(old[0]) if old else {}
            # A restart can fail before playing anything. Only its first
            # completed side replaces the previously resumable run.
            pending = previous.get("pending")
            if pending and body.get("session") == pending["session"]:
                if item["done"] != 1:
                    raise StaleProgress("请先完成新训练的第一项")
                previous = pending
            same = all(previous.get(k) == item[k] for k in ("order", "rounds"))
            # Zero is the explicit start command. Older clients omit session,
            # but their positive checkpoints must still never rewind a run.
            session = previous.get("session")
            if ("session" in body and (not old or body["session"] != session)
                    or item["done"] and old and (not same or item["done"] < previous["done"])):
                raise StaleProgress("训练进度已在其他窗口更新，请重新加载后继续")
            if not item["done"]:
                session = uuid4().hex
            if same and item["done"] == previous["done"] + 1:
                db.execute("""INSERT INTO daily_practice VALUES(date('now','localtime'),1)
                              ON CONFLICT(day) DO UPDATE SET count=count+1""")
            record = dict(item, session=session)
            if stage and previous.get("done"):
                # Rotate both identifiers. A late callback from either older
                # run cannot claim the retained progress or the new run.
                record = dict(previous, session=uuid4().hex, pending=record)
            db.execute("INSERT OR REPLACE INTO progress VALUES (?,?)", (key, json.dumps(record)))
            db.execute("DELETE FROM progress WHERE rowid IN (SELECT rowid FROM progress ORDER BY rowid DESC LIMIT -1 OFFSET 500)")
        prefs = {k: json.loads(v) for k, v in db.execute("SELECT name, value FROM settings")}
        row = db.execute("SELECT data FROM progress WHERE key=?", (key,)).fetchone() if key else None
        progress = json.loads(row[0]) if row else None
        if progress:
            pending = progress.pop("pending", None)
            if stage and pending:
                progress = pending
        session = progress.pop("session", None) if progress else None
        if require_resume:
            # Reject inside the transaction so a stale desktop dialog cannot
            # commit preferences for a run it failed to resume.
            options = body["prefs"]
            if (not progress or any(progress[k] != options[k] for k in ("order", "rounds"))
                    or not 0 < progress["done"] < total(options["order"], options["rounds"])):
                raise ValueError("本篇没有相同设置下的未完成训练")
        return {"prefs": prefs, "progress": progress, "session": session}


def desktop_checkpoint(key, options, offset, session, on_error):
    """Bind desktop playback to the run it started or resumed."""
    plan = {"order": options["order"], "rounds": options["rounds"]}
    blocked = False
    if offset == 0:
        try:
            session = exchange({"key": key, "progress": dict(plan, done=0), "stage": True})["session"]
        except (sqlite3.Error, OSError, ValueError):
            # Never send unbound callbacks after a failed start.
            blocked = True
            on_error()

    def checkpoint(done):
        nonlocal blocked
        if blocked or done <= offset:
            return not blocked
        try:
            exchange({"key": key, "session": session, "progress": dict(plan, done=done)})
        except (sqlite3.Error, OSError, ValueError):
            blocked = True
            on_error()
        return not blocked

    return checkpoint
