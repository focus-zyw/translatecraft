"""Exact English headword and phrase lookup in the bundled ECDICT index."""

from contextlib import closing
from functools import lru_cache
from pathlib import Path
import re
import sqlite3

_DB = Path(__file__).with_name("data") / "ecdict.sqlite3"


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
