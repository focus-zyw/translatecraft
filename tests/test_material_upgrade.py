"""Crash the production material initializer against disposable legacy databases."""
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from translatecraft import materials
from translatecraft.storage import TranslationStore


# Pre-topic layout from test_upgrade_legacy_books_and_distinct_topics and
# the relevant topic/schedule/origin columns shipped at e182d33 and ed8286d.
def seed(db, topic):
    db.executescript(f"""
        CREATE TABLE personal_materials (
            id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, source_text TEXT NOT NULL,
            direction TEXT NOT NULL, {"topic TEXT NOT NULL DEFAULT ''," if topic else ""}
            created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, current_version INTEGER NOT NULL,
            UNIQUE(kind,source_text,direction{",topic" if topic else ""}));
        INSERT INTO personal_materials VALUES(7,'sentence','Fixture','en2zh',{"''," if topic else ""}1,2,2);
        CREATE TABLE material_versions (
            material_id INTEGER REFERENCES personal_materials(id) ON DELETE CASCADE,
            version INTEGER, content TEXT, generated TEXT, model TEXT, gear INTEGER,
            variant TEXT, restored_from INTEGER, created_at INTEGER, PRIMARY KEY(material_id,version));
        INSERT INTO material_versions VALUES(7,1,'初稿','','',0,'',NULL,1),(7,2,'定稿','','',0,'',NULL,2);
    """)
    if topic:
        db.executescript("""
            CREATE TABLE material_schedule (
                material_id INTEGER PRIMARY KEY REFERENCES personal_materials(id) ON DELETE CASCADE,
                introduced TEXT, last_day TEXT, rating TEXT, attempts INTEGER, interval_days INTEGER, due INTEGER);
            INSERT INTO material_schedule VALUES(7,'2026-01-01','2026-01-04','good',3,7,123);
            CREATE TABLE material_origins (
                material_id INTEGER REFERENCES personal_materials(id) ON DELETE CASCADE,
                channel TEXT, PRIMARY KEY(material_id,channel));
            INSERT INTO material_origins VALUES(7,'extension');
        """)


CRASH = """
import os, sqlite3, sys
from translatecraft import materials
db = sqlite3.connect(sys.argv[1])
db.execute('PRAGMA journal_mode=WAL')
db.execute('PRAGMA foreign_keys=ON')
def interrupt(action, table, *args):
    if (action == sqlite3.SQLITE_ALTER_TABLE if sys.argv[2] == 'rename'
            else action == sqlite3.SQLITE_INSERT and table == 'material_origins'):
        os._exit(73)
    return sqlite3.SQLITE_OK
db.set_authorizer(interrupt)
materials.initialize(db)
"""


class UpgradeTests(unittest.TestCase):
    def test_failed_rename_restores_connection_and_allows_retry(self):
        with closing(sqlite3.connect(":memory:")) as db:
            seed(db, False)
            db.execute("PRAGMA foreign_keys=ON")
            original = list(db.iterdump())
            db.set_authorizer(lambda action, *_: sqlite3.SQLITE_DENY
                              if action == sqlite3.SQLITE_ALTER_TABLE else sqlite3.SQLITE_OK)
            with self.assertRaises(sqlite3.DatabaseError):
                materials.initialize(db)
            db.set_authorizer(None)
            self.assertFalse(db.in_transaction)
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(list(db.iterdump()), original)
            materials.initialize(db)
            self.assertEqual(db.execute("SELECT id,topic FROM personal_materials").fetchall(), [(7, "")])

    def test_interrupted_upgrade_and_two_restarts(self):
        for topic in (False, True):
            with self.subTest(topic=topic), TemporaryDirectory() as folder:
                path = Path(folder) / "fixture.db"
                with closing(sqlite3.connect(path)) as db:
                    seed(db, topic)
                    original = list(db.iterdump())
                result = subprocess.run([sys.executable, "-c", CRASH, str(path),
                                         "backfill" if topic else "rename"], timeout=15)
                self.assertEqual(result.returncode, 73)
                with closing(sqlite3.connect(path)) as db:
                    self.assertEqual(list(db.iterdump()), original)
                for _ in range(2):
                    with closing(TranslationStore(path)) as store:
                        request = store.material_request
                        item = request(dict(action="get", kind="sentence", id=7))["material"]
                        self.assertEqual(item["origins"], ["extension" if topic else "web"])
                        self.assertEqual([(v["version"], v["content"]) for v in item["versions"]],
                                         [(2, "定稿"), (1, "初稿")])
                        hits = request(dict(action="search", kind="sentence", query="初稿"))
                        self.assertEqual([r["id"] for r in hits["items"]], [7])
                        self.assertEqual(store._conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
                    with closing(sqlite3.connect(path)) as db:
                        self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
                        if topic:
                            self.assertEqual(db.execute("SELECT * FROM material_schedule").fetchall(),
                                             [(7, "2026-01-01", "2026-01-04", "good", 3, 7, 123)])
