"""Concurrent settings and glossary publishing with independent app instances."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from translatecraft.config import AppConfig, HotReloadGlossary, _publish_json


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
                    # Race the staging primitive directly. Glossary updates now
                    # serialize before either writer can reach os.replace.
                    _publish_json(path, {"terms": {"term": value}})
                    return value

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
            self.assertEqual(set(path.parent.iterdir()), {path, path.with_name("glossary.json.lock")})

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

    def test_invalid_config_blocks_startup_and_save_until_explicit_repair(self):
        from translatecraft.config import ConfigError
        with TemporaryDirectory() as tmp, patch("translatecraft.config.Fallback.load") as fallback:
            path = Path(tmp) / "config.json"
            running = AppConfig(config_path=path)
            for payload in (b'{"db_path":"fixture.db",', b'[]', b'null', b'\xff',
                            b'{"web_port":"private-marker"}', b'{"cache_size":null}',
                            b'{"auto_copy_gear1":"false"}', b'{"db_path":{}}'):
                with self.subTest(payload=payload):
                    path.write_bytes(payload)
                    with self.assertRaises(ConfigError) as error:
                        AppConfig.load(path)
                    self.assertNotIn("private-marker", str(error.exception))
                    self.assertIn("config.json", str(error.exception))
                    with self.assertRaises(ConfigError):
                        running.update_settings(auto_copy_gear1=True)
                    self.assertFalse(running.auto_copy_gear1)
                    self.assertEqual(path.read_bytes(), payload)
            fallback.assert_not_called()
            repaired = b'\xef\xbb\xbf{"web_port":"19001","db_path":"fixture.db","custom":1}'
            path.write_bytes(repaired)
            cfg = AppConfig.load(path)
            self.assertEqual(cfg.web_port, 19001)
            self.assertEqual(cfg.db_path, Path("fixture.db"))
            self.assertEqual(path.read_bytes(), repaired)
            cfg.update_settings(auto_copy_gear1=True)
            self.assertEqual(json.loads(path.read_bytes())["custom"], 1)

    def test_checkout_config_diagnostics_precede_web_start(self):
        from translatecraft import __main__ as cli
        from io import StringIO
        with (TemporaryDirectory() as tmp, patch("translatecraft.config.project_root", return_value=Path(tmp)),
              patch.object(cli, "_probe_running_workbench") as probe, patch.object(cli, "TranslationEngine") as engine,
              patch("translatecraft.config.Fallback.load") as fallback, patch("sys.stderr", new_callable=StringIO) as err,
              patch("sys.stdout", new_callable=StringIO) as out):
            path = Path(tmp) / "config.json"
            self.assertEqual(cli.main(["--check-config"]), 0)
            self.assertFalse(path.exists())
            path.write_text('{"db_path":"private-marker",')
            for flag in ("--web", "--check-config"):
                with self.assertRaises(SystemExit) as exit_status:
                    cli.main([flag])
                self.assertEqual(exit_status.exception.code, 2)
            self.assertIn("JSON", err.getvalue())
            self.assertNotIn("private-marker", err.getvalue() + out.getvalue())
            path.write_text("{}")
            self.assertEqual(cli.main(["--check-config"]), 0)
            probe.assert_not_called()
            engine.assert_not_called()
            fallback.assert_not_called()
