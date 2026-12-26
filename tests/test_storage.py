"""Failure recovery for local translation storage."""
import sqlite3
import unittest

from translatecraft.cache import TranslationResult
from translatecraft.storage import TranslationStore


class StorageTests(unittest.TestCase):
    def test_failed_pruning_rolls_back_before_next_material_request(self):
        for table in ("translation_cache", "translation_records"):
            with self.subTest(table=table):
                store = TranslationStore(":memory:", max_cache_entries=32, max_unstarred_records=32)
                self.addCleanup(store.close)

                def insert(index):
                    result = TranslationResult(f"sample {index}", "en2zh", 1, "demo", "例", "例")
                    if table == "translation_cache":
                        store.put_cached("fixture", result)
                    else:
                        store.record(result)

                for index in range(32):
                    insert(index)
                store._conn.execute(f"""
                    CREATE TEMP TRIGGER fail_prune BEFORE DELETE ON {table}
                    BEGIN SELECT RAISE(ABORT, 'prune failed'); END
                """)
                with self.assertRaisesRegex(sqlite3.IntegrityError, "prune failed"):
                    insert(32)
                self.assertIsNone(store.material_request({"action": "daily"})["card"])
                self.assertEqual(store._conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 32)
                store._conn.execute("DROP TRIGGER fail_prune")
                insert(32)
                self.assertEqual(store._conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 32)
