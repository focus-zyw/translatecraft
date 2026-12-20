"""Exact English headword and phrase lookup in the bundled ECDICT index."""

from contextlib import closing
from functools import lru_cache
from pathlib import Path
import re
import sqlite3

_DB = Path(__file__).with_name("data") / "ecdict.sqlite3"
EXAMS = ("cet4", "cet6", "ky", "ielts", "toefl")


@lru_cache(maxsize=8192)
def _profile(key):
    with closing(sqlite3.connect(_DB.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        row = db.execute("""
            SELECT w.tags,w.frq,w.bnc,w.lemma,b.tags,b.frq,b.bnc
            FROM lexicon w LEFT JOIN lexicon b ON b.word=w.lemma WHERE w.word=?
        """, (key,)).fetchone()
    if not row:
        return {}
    own, frq, bnc, lemma, base, base_frq, base_bnc = row
    own = own.split()
    inherited = (base or "").split()
    ranked_word = key
    if base_frq or base_bnc:
        ranked_word, frq, bnc = lemma, base_frq, base_bnc
    rank = frq or bnc
    result = {"lemma": lemma, "tags": [t for t in EXAMS if t in own or t in inherited],
              "inherited": [t for t in inherited if t not in own]}
    if rank:
        result["frequency"] = {
            "word": ranked_word,
            "source": "FRQ" if frq else "BNC",
            "rank": rank,
            "level": "高频" if rank <= 3000 else "中频" if rank <= 10000 else "低频",
        }
    return result


def profile(text):
    key = normalize(text)
    if not key:
        return {}
    try:
        return _profile(key)
    except (sqlite3.Error, OSError):
        # Older indexes still support exact translations.
        return {}


def study_word(text):
    info = profile(text)
    lemma = info.get("lemma")
    return {**info, "lemma_meaning": lookup(lemma) if lemma else ""}


def normalize(text: str) -> str:
    if len(text) > 150 or "\n" in text or "\r" in text:
        return ""
    key = " ".join(text.replace("’", "'").lower().split())
    return key if re.fullmatch(r"[a-z]+(?:[ '-][a-z]+)*", key) else ""


@lru_cache(maxsize=4096)
def _read(key: str) -> str:
    with closing(sqlite3.connect(_DB.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        row = db.execute("SELECT meaning FROM entries WHERE word = ?", (key,)).fetchone()
        return row[0] if row else ""


def lookup(text: str) -> str:
    key = normalize(text)
    if not key:
        return ""
    try:
        return _read(key)
    except (sqlite3.Error, OSError):
        # A missing or damaged optional index must not disable translation.
        return ""
