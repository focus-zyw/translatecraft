from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from tools.backup_database import snapshot
from translatecraft.storage import TranslationStore


class BackupTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "主库 #1.db"
        self.target = self.root / "backup.db"
        self.store = TranslationStore(self.source)
        self.addCleanup(self.store.close)

    def test_committed_snapshot_during_wal_writes(self):
        api = self.store.material_request
        for i in range(8):
            api(dict(action="save", kind="final", source_text=f"sample {i}", direction="en2zh",
                     generated="sample", model="fixture", gear=2, variant="test", content="文" * 40000, base=0))
        self.store._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        word = dict(action="save", kind="word", source_text="hello", content="你好")
        mid = api(dict(word, base=0))["material"]["id"]
        version = api(dict(word, id=mid, base=1, notes="第一条笔记"))["material"]["current_version"]
        self.assertEqual(version, 2)
        api(dict(action="rate", id=mid, base=2, attempts=0, rating="good"))
        api(dict(action="mastery", word="significant", known=True))
        counts = self.store.learning_counts()
        self.assertTrue(counts[0])
        self.assertGreater(Path(str(self.source) + "-wal").stat().st_size, 0)

        def write():
            api(dict(word, id=mid, base=2, notes="新笔记"))
            api(dict(action="mastery", word="significant", known=False))

        with ThreadPoolExecutor(1) as pool:
            writes = []

            def between_pages(status, remaining, total):
                if remaining and not writes:
                    writes.append(pool.submit(write))
                    writes[0].result(timeout=10)

            snapshot(self.source, self.target, progress=between_pages)
            self.assertEqual(len(writes), 1)
        get = dict(action="get", kind="word", id=mid)
        known = dict(action="wordbooks", state="known")
        self.assertEqual(api(get)["material"]["current_version"], 3)
        self.assertEqual(api(known)["count"], 0)
        self.assertFalse(Path(str(self.target) + "-wal").exists())
        restored = self.root / "restored.db"
        result = subprocess.run([sys.executable, "-m", "tools.backup_database", self.target, restored],
                                capture_output=True, text=True, check=True)
        self.assertIn("通过校验", result.stdout)
        with closing(TranslationStore(restored)) as store:
            versions = store.material_request(get)["material"]["versions"]
            self.assertEqual([v["version"] for v in versions], [2, 1])
            self.assertEqual(versions[0]["notes"], "第一条笔记")
            self.assertEqual(store.learning_counts(), counts)
            self.assertEqual(store.material_request(dict(action="daily"))["reviewed"], 1)
            self.assertEqual(store.material_request(known)["items"][0]["word"], "significant")

    def test_failure_never_publishes_or_replaces(self):
        def interrupt(*_):
            raise OSError("simulated interruption")

        with self.assertRaisesRegex(OSError, "interruption"):
            snapshot(self.source, self.target, progress=interrupt)
        self.assertFalse(self.target.exists())
        with self.assertRaises(FileExistsError):
            snapshot(self.source, self.source)
        sidecar = Path(str(self.target) + "-wal")
        with self.assertRaises(ValueError):
            snapshot(self.source, sidecar)
        sidecar.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            snapshot(self.source, self.target)
        self.assertEqual(sidecar.read_bytes(), b"existing")
        self.target.write_bytes(b"keep")
        result = subprocess.run([sys.executable, "-m", "tools.backup_database", self.source, self.target],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("已存在", result.stderr)
        self.assertEqual(self.target.read_bytes(), b"keep")

    def test_invalid_source_and_missing_revision(self):
        missing = self.root / "missing.db"
        with self.assertRaises(FileNotFoundError):
            snapshot(missing, self.target)
        self.assertFalse(missing.exists())
        with closing(sqlite3.connect(missing)) as db:
            db.execute("CREATE TABLE unrelated(x)")
        with self.assertRaises(ValueError):
            snapshot(missing, self.target)
        self.store.material_request(dict(action="save", kind="word", source_text="hello", content="你好", base=0))
        self.store.material_request(dict(action="save", kind="word", source_text="hello",
                                         content="您好", base=1, id=1))
        with self.store._conn as db:
            db.execute("DELETE FROM material_versions WHERE version=1")
        with self.assertRaisesRegex(ValueError, "版本不完整"):
            snapshot(self.source, self.target)
        self.assertFalse(self.target.exists())
