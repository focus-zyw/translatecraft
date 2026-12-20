"""Run python -m tools.build_ecdict PATH_TO_ECDICT_REPO from the project root."""

import csv
from pathlib import Path
import re
import shutil
import sqlite3
import sys

from translatecraft.ecdict import normalize


def build(source: Path) -> None:
    data = Path(__file__).resolve().parents[1] / "translatecraft" / "data"
    data.mkdir(exist_ok=True)
    entries = {}
    with (source / "ecdict.csv").open(encoding="utf-8-sig", newline="") as src:
        for row in csv.DictReader(src):
            key = normalize(row["word"])
            meaning = row["translation"].replace("\\n", "\n").strip()
            if key and re.search(r"[\u4e00-\u9fff]", meaning):
                entries.setdefault(key, meaning)
    if len(entries) < 100_000:
        raise ValueError("Incomplete ECDICT source")
    tmp = data / "ecdict.sqlite3.tmp"
    db = sqlite3.connect(tmp)
    try:
        db.execute("DROP TABLE IF EXISTS entries")
        db.execute("CREATE TABLE entries(word TEXT PRIMARY KEY, meaning TEXT NOT NULL) WITHOUT ROWID")
        db.executemany("INSERT INTO entries VALUES (?, ?)", sorted(entries.items()))
        db.commit()
        db.execute("VACUUM")
    finally:
        db.close()
    shutil.copyfile(source / "LICENSE", data / "ECDICT-LICENSE.txt")
    tmp.replace(data / "ecdict.sqlite3")
    print(f"Built {len(entries):,} entries")


if __name__ == "__main__":
    build(Path(sys.argv[1]))
