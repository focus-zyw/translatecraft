"""Run python -m tools.build_ecdict PATH_TO_ECDICT_REPO from the project root."""

import csv
from pathlib import Path
import re
import shutil
import sqlite3
import sys

from translatecraft.ecdict import EXAMS, normalize


def build_lexicon(db, rows):
    # Prefer explicit base forms. Only infer missing entries from unambiguous reverse links.
    reverse = {}
    metadata = {}
    auxiliaries = {"am": "be", "are": "be", "was": "be", "were": "be", "does": "do"}
    for word, (_, exchange, tag, frq, bnc) in rows.items():
        forms = dict(item.split(":", 1) for item in exchange.split("/") if ":" in item)
        lemma = normalize(forms.get("0", ""))
        if lemma == word or lemma not in rows:
            lemma = ""
        lemma = auxiliaries.get(word, lemma)
        tags = " ".join(t for t in tag.split() if t in EXAMS)
        frq, bnc = int(frq or 0), int(bnc or 0)
        if tags or frq or bnc or lemma:
            metadata[word] = (tags, frq, bnc, lemma)
        for code in ("p", "d", "i", "3", "s", "r", "t"):
            if code in forms:
                form = normalize(forms[code])
                if form and form not in rows:
                    if reverse.setdefault(form, word) != word:
                        reverse[form] = ""
    for form, word in reverse.items():
        if word:
            metadata[form] = ("", 0, 0, word)
    db.execute("DROP TABLE IF EXISTS lexicon")
    db.execute("""CREATE TABLE lexicon(word TEXT PRIMARY KEY, tags TEXT, frq INTEGER,
                  bnc INTEGER, lemma TEXT) WITHOUT ROWID""")
    db.executemany("INSERT INTO lexicon VALUES (?,?,?,?,?)",
                   ((word, *metadata[word]) for word in sorted(metadata)))


def build(source: Path) -> None:
    data = Path(__file__).resolve().parents[1] / "translatecraft" / "data"
    data.mkdir(exist_ok=True)
    entries = {}
    with (source / "ecdict.csv").open(encoding="utf-8-sig", newline="") as src:
        for row in csv.DictReader(src):
            key = normalize(row["word"])
            meaning = row["translation"].replace("\\n", "\n").strip()
            if key and re.search(r"[\u4e00-\u9fff]", meaning):
                entries.setdefault(key, (meaning, row["exchange"], row["tag"], row["frq"], row["bnc"]))
    if len(entries) < 100_000:
        raise ValueError("Incomplete ECDICT source")
    tmp = data / "ecdict.sqlite3.tmp"
    db = sqlite3.connect(tmp)
    try:
        db.execute("DROP TABLE IF EXISTS entries")
        db.execute("CREATE TABLE entries(word TEXT PRIMARY KEY, meaning TEXT NOT NULL) WITHOUT ROWID")
        db.executemany("INSERT INTO entries VALUES (?, ?)", ((k, entries[k][0]) for k in sorted(entries)))
        build_lexicon(db, entries)
        db.commit()
        db.execute("VACUUM")
    finally:
        db.close()
    shutil.copyfile(source / "LICENSE", data / "ECDICT-LICENSE.txt")
    tmp.replace(data / "ecdict.sqlite3")
    print(f"Built {len(entries):,} entries")


if __name__ == "__main__":
    build(Path(sys.argv[1]))
