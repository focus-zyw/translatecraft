"""Local calendar scheduling for the current revisions of personal materials."""
from datetime import datetime, time, timedelta

from .materials import Conflict, _number

NEW_PER_DAY = 10


def intervals(days):
    """Zero denotes a ten-minute relearning step. Other intervals are calendar days."""
    return {"again": 0, "hard": min(365, max(1, round(days * 1.2))),
            "good": min(365, max(2, round(days * 2.5))),
            "easy": min(365, max(4, days * 4))}


def _midnight(today, days):
    return int(datetime.combine(today + timedelta(days=days), time.min).timestamp())


def _rate(db, data, now, today, room):
    mid = _number(data, "id")
    row = db.execute("""
        SELECT m.current_version, s.attempts, s.interval_days, s.due
        FROM personal_materials m LEFT JOIN material_schedule s ON s.material_id=m.id
        WHERE m.id=?""", (mid,)).fetchone()
    if (not row or row["current_version"] != _number(data, "base")
            or (row["attempts"] or 0) != _number(data, "attempts", 0)
            or (row["due"] is None and not room) or (row["due"] or 0) > now):
        raise Conflict("材料或复习进度已变化，请刷新复习队列。")
    rating = data.get("rating")
    choices = intervals(row["interval_days"] or 0)
    if not isinstance(rating, str) or rating not in choices:
        raise ValueError("请选择有效的记忆评分")
    days = choices[rating]
    due = _midnight(today, days) if days else now + 600
    db.execute("""
        INSERT INTO material_schedule(material_id,introduced,last_day,rating,attempts,interval_days,due)
        VALUES(?,?,?,?,1,?,?) ON CONFLICT(material_id) DO UPDATE SET
        last_day=excluded.last_day, rating=excluded.rating, attempts=attempts+1,
        interval_days=excluded.interval_days, due=excluded.due
    """, (mid, today.isoformat(), today.isoformat(), rating, days, due))
    known = int(rating in ("good", "easy"))
    db.execute("""INSERT INTO daily_reviews VALUES(?,?,?) ON CONFLICT(day) DO UPDATE SET
                  known=known+excluded.known, retry=retry+excluded.retry""",
               (today.isoformat(), known, 1-known))
    return due


def exchange(db, data):
    now = int(datetime.now().timestamp())
    today = datetime.fromtimestamp(now).date()
    day = today.isoformat()
    introduced = db.execute("""
        SELECT count(*) + coalesce((SELECT total FROM deleted_introductions WHERE day=?), 0)
        FROM material_schedule WHERE introduced=?
    """, (day, day)).fetchone()[0]
    scheduled = receipt = None
    if "request_id" in data:
        key = data["request_id"]
        if not isinstance(key, str) or len(key) != 32 or any(c not in "0123456789abcdef" for c in key):
            raise ValueError("无效的评分请求编号")
        if db.execute("SELECT 1 FROM temp.daily_grade_receipts WHERE request_id=?", (key,)).fetchone():
            receipt = key
    if data["action"] == "rate":
        if receipt:
            raise Conflict("此评分已提交，请刷新复习队列。")
        scheduled = _rate(db, data, now, today, introduced < NEW_PER_DAY)
        if "request_id" in data:
            # Commit the receipt with the grade. Keep only recent opaque IDs, never card text.
            receipt = data["request_id"]
            db.execute("INSERT INTO temp.daily_grade_receipts VALUES(?)", (receipt,))
            db.execute("""DELETE FROM temp.daily_grade_receipts WHERE rowid IN
                          (SELECT rowid FROM temp.daily_grade_receipts ORDER BY rowid DESC LIMIT -1 OFFSET 64)""")
        introduced += int(data["attempts"] == 0)
    due = db.execute("SELECT count(*) FROM material_schedule WHERE due<=?", (now,)).fetchone()[0]
    upcoming = db.execute("SELECT min(due) FROM material_schedule WHERE due>?", (now,)).fetchone()[0]
    reviewed = db.execute("""
        SELECT count(*) + coalesce((SELECT total FROM deleted_reviewed_cards WHERE day=?), 0)
        FROM material_schedule WHERE last_day=?
    """, (day, day)).fetchone()[0]
    unseen = db.execute("""SELECT count(*) FROM personal_materials m
                           WHERE NOT EXISTS (SELECT 1 FROM material_schedule WHERE material_id=m.id)""").fetchone()[0]
    new = min(unseen, max(0, NEW_PER_DAY - introduced))
    if unseen > new:
        tomorrow = _midnight(today, 1)
        upcoming = min(upcoming or tomorrow, tomorrow)
    card = None
    if due or new:
        order = "s.due, m.id" if due else "m.id"
        condition = "s.due<=?" if due else "s.due IS NULL"
        card = dict(db.execute(f"""
            SELECT m.id,m.kind,m.source_text,m.direction,m.topic,m.current_version,v.content,
                   CASE WHEN m.kind IN ('grammar','mistake') THEN v.generated END AS explanation,
                   d.us,d.uk,d.context,d.notes,coalesce(s.attempts,0) AS attempts,coalesce(s.interval_days,0) AS days
            FROM personal_materials m JOIN material_versions v ON v.material_id=m.id AND v.version=m.current_version
            LEFT JOIN material_details d ON d.material_id=m.id AND d.version=v.version
            LEFT JOIN material_schedule s ON s.material_id=m.id
            WHERE {condition} ORDER BY {order} LIMIT 1""", (now,) if due else ()).fetchone())
        card["intervals"] = intervals(card["days"])
    return dict(card=card, reviewed=reviewed, due=due, new=new, upcoming=upcoming, scheduled=scheduled,
                now=now, limit=NEW_PER_DAY, receipt=receipt)
