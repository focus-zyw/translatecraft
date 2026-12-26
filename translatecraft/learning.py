"""Aggregate dated practice and review activity without retaining lesson text."""

from contextlib import closing
from datetime import date, timedelta
import sqlite3

from . import speech_config, study


def init(db):
    db.execute("CREATE TABLE IF NOT EXISTS daily_practice(day TEXT PRIMARY KEY, count INTEGER NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS daily_goal(id INTEGER PRIMARY KEY, target INTEGER NOT NULL)")


def summary(store, goal=None):
    if goal is not None and (type(goal) is not int or not 1 <= goal <= 500):
        raise ValueError("每日目标须为 1 到 500 的整数")
    path = speech_config.RATE_FILE.with_name("practice.sqlite3")
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=1)) as db, db:
        init(db)
        if goal is not None:
            db.execute("INSERT OR REPLACE INTO daily_goal VALUES (1, ?)", (goal,))
        row = db.execute("SELECT target FROM daily_goal WHERE id=1").fetchone()
        target = row[0] if row else 10
        practice = dict(db.execute("SELECT day,count FROM daily_practice"))
        sessions = study.counts(db)
    reviews, favorites, pending = store.learning_counts() if store else ({}, 0, 0)
    today = date.today()
    active = set(practice) | set(reviews) | set(sessions)
    cursor = today if today.isoformat() in active else today - timedelta(days=1)
    streak = 0
    while cursor.isoformat() in active:
        streak += 1
        cursor -= timedelta(days=1)
    days = []
    for offset in reversed(range(7)):
        key = (today - timedelta(days=offset)).isoformat()
        known, retry = reviews.get(key, (0, 0))
        trained = practice.get(key, 0)
        stats = dict(attempts=0, first=0, passed=0, completed=0, shadow=0, listening=0, dictation=0, recall=0)
        stats.update(sessions.get(key, {}))
        days.append(dict(day=key, practice=trained, known=known, retry=retry,
                         total=trained+known+retry+stats["completed"], **stats))
    return dict(days=days, goal=target, streak=streak, favorites=favorites, pending=pending,
                lifetime=sum(practice.values()) + sum(sum(pair) for pair in reviews.values())
                + sum(s["completed"] for s in sessions.values()))
