"""Concurrent settings and glossary publishing with independent app instances."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from translatecraft.config import AppConfig, HotReloadGlossary


class ConfigWriteTests(unittest.TestCase):
    def test_concurrent_publishers_use_independent_temp_files(self):
        for name in ("config.json", "glossary.json"):
            with self.subTest(name=name), TemporaryDirectory() as tmp:
                path = Path(tmp) / name
                barrier = Barrier(2)
                replace = os.replace

                def publish(source, target):
                    barrier.wait(3)
                    replace(source, target)

                def save(value):
                    if name == "config.json":
                        return AppConfig(config_path=path).update_settings(gear1_model=value)["gear1_model"]
                    return HotReloadGlossary(path).update({"term": value}, []).terms["term"]

                with patch("translatecraft.config.os.replace", side_effect=publish), ThreadPoolExecutor(2) as pool:
                    self.assertEqual(list(pool.map(save, ("first", "second"))), ["first", "second"])
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertIn(data["gear1_model"] if name == "config.json" else data["terms"]["term"],
                              ("first", "second"))
                self.assertEqual(list(path.parent.iterdir()), [path])

    def test_failed_replace_preserves_file_and_cleans_temp(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "glossary.json"
            glossary = HotReloadGlossary(path)
            glossary.update({"term": "original"}, [])
            with patch("translatecraft.config.os.replace", side_effect=PermissionError):
                with self.assertRaises(PermissionError):
                    glossary.update({"term": "new"}, [])
            self.assertEqual(glossary.snapshot().terms, {"term": "original"})
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_failed_settings_write_preserves_runtime_and_reload(self):
        with TemporaryDirectory() as tmp, patch("translatecraft.config.Fallback.path", return_value=Path(tmp)/"fake.bin"):
            path = Path(tmp) / "config.json"
            cfg = AppConfig(config_path=path)
            cfg.update_settings(gear1_model="original")
            with patch("translatecraft.config.os.replace", side_effect=PermissionError):
                with self.assertRaises(PermissionError):
                    cfg.update_settings(gear1_model="new", auto_copy_gear1=True)
            self.assertEqual(cfg.gear1_model, "original")
            self.assertFalse(cfg.auto_copy_gear1)
            self.assertEqual(AppConfig.load(path, db_path=False).gear1_model, "original")
            for invalid in ("{", "[]"):
                path.write_text(invalid)
                with self.assertRaises(ValueError):
                    cfg.update_settings(gear1_model="new")
                self.assertEqual(path.read_text(), invalid)
                self.assertEqual(cfg.gear1_model, "original")
