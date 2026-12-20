"""Read-only ECDICT exam lists with per-user, cross-book mastery."""
from contextlib import closing
from functools import lru_cache
import sqlite3

from . import ecdict, materials

PAGE_SIZE = 20


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS vocabulary_mastery (
        word TEXT PRIMARY KEY, marked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    ) WITHOUT ROWID""")


@lru_cache(maxsize=1)
def _catalog(path):
    # Keep only directly tagged entries. Inflections inherited by lookup do not inflate totals.
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            rows = db.execute("""
                SELECT word,meaning,tags,frq,bnc
                FROM lexicon JOIN entries USING(word) WHERE tags<>''
                ORDER BY (frq=0 AND bnc=0),coalesce(nullif(frq,0),bnc),word
            """)
            catalog = {word: (meaning, tags.split(), frq or bnc, "FRQ" if frq else "BNC")
                       for word, meaning, tags, frq, bnc in rows}
    except (sqlite3.Error, OSError):
        raise ValueError("无法读取考试词书，请检查本机 ECDICT 索引。") from None
    if not catalog:
        raise ValueError("未找到考试词汇，请更新 ECDICT 索引。")
    return catalog


def exchange(db, data):
    exam = data.get("exam", "all")
    state = data.get("state", "all")
    order = data.get("order", "frequency")
    if exam not in ("all", *ecdict.EXAMS) or state not in ("all", "known", "unknown") or order not in ("frequency", "az"):
        raise ValueError("无效的词书或筛选条件")
    query = materials._text(data, "query", 150, optional=True).strip().lower().replace("’", "'")
    page = materials._number(data, "page") if "page" in data else 1
    catalog = _catalog(ecdict._DB)
    action = data["action"]
    if action in ("mastery", "book_save"):
        word = ecdict.normalize(materials._text(data, "word", 150))
        if word not in catalog or (exam != "all" and exam not in catalog[word][1]):
            raise ValueError("该词条不在所选词书中")
        if action == "mastery":
            if type(data.get("known")) is not bool:
                raise ValueError("无效的掌握状态")
            if data["known"]:
                db.execute("INSERT OR IGNORE INTO vocabulary_mastery(word) VALUES(?)", (word,))
            else:
                db.execute("DELETE FROM vocabulary_mastery WHERE word=?", (word,))
        else:
            kind = "expression" if " " in word else "word"
            payload = materials.capture_data(dict(kind=kind, english=word, chinese=catalog[word][0]))
            materials.capture(db, payload, "web")

    known = {r[0] for r in db.execute("SELECT word FROM vocabulary_mastery")}
    stats = {key: dict(total=0, known=0) for key in ("all", *ecdict.EXAMS)}
    matches = []
    for word, (meaning, tags, _, _) in catalog.items():
        mastered = word in known
        for key in ("all", *tags):
            stats[key]["total"] += 1
            stats[key]["known"] += mastered
        if exam != "all" and exam not in tags:
            continue
        if state != "all" and mastered != (state == "known"):
            continue
        if query and query not in word and query not in meaning.lower():
            continue
        matches.append(word)
    if order == "az":
        matches.sort()
    if query:
        matches.sort(key=lambda w: (w != query, not w.startswith(query)))
    pages = max(1, (len(matches) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages)
    items = []
    for word in matches[(page-1)*PAGE_SIZE:page*PAGE_SIZE]:
        meaning, tags, rank, source = catalog[word]
        kind = "expression" if " " in word else "word"
        saved = db.execute("SELECT 1 FROM personal_materials WHERE kind=? AND source_text=? LIMIT 1",
                           (kind, word)).fetchone()
        items.append(dict(word=word, meaning=meaning, tags=tags, rank=rank, source=source, known=word in known,
                          saved=bool(saved), kind=kind))
    return dict(stats=stats, items=items, page=page, pages=pages, count=len(matches))
