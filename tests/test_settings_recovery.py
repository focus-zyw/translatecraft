"""Process exit and interleaving probes. See docs/settings-recovery.md."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from translatecraft.config import AppConfig, Fallback


def writer(path, phase):
    # The first writer stays suspended inside save until the second exits.
    save = Fallback.save

    def publish(self, config_path):
        if phase == "between":
            os._exit(77)
        if phase == "overlap":
            run_writer(path, "second", 0)
        save(self, config_path)
        if phase == "after":
            os._exit(78)

    with patch.object(Fallback, "save", publish):
        if phase == "before":
            with patch("translatecraft.config._publish_json", side_effect=lambda *_: os._exit(76)):
                write_pair(path, phase)
        else:
            write_pair(path, phase)


def write_pair(path, label):
    AppConfig(config_path=path).update_settings(
        gear1_model=label, fallback=Fallback(model=label, key="fixture-" + label))


def run_writer(path, phase, expected):
    result = subprocess.run(
        [sys.executable, "-c", "from test_settings_recovery import child; child()",
         str(path), phase], cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent)}, timeout=15)
    if result.returncode != expected:
        raise RuntimeError(f"{phase}: unexpected exit {result.returncode}")


def child():
    path = Path(sys.argv[1])
    with patch.object(Fallback, "path", return_value=path.with_suffix(".fake")), \
            patch("translatecraft.fallback._protect", side_effect=lambda data, **kw: data):
        writer(path, sys.argv[2])


def probe(phase, expected):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "config.json"
        with patch.object(Fallback, "path", return_value=path.with_suffix(".fake")), \
                patch("translatecraft.fallback._protect", side_effect=lambda data, **kw: data):
            write_pair(path, "old")
            run_writer(path, phase, expected)
            cfg = AppConfig.load(path, db_path=False)
            if cfg.fallback.key != "fixture-" + cfg.fallback.model:
                raise RuntimeError("Fixture fallback failed to round-trip")
            return cfg.gear1_model, cfg.fallback.model


class SettingsPathTests(unittest.TestCase):
    def test_checkout_and_overrides_keep_their_paths(self):
        with TemporaryDirectory() as folder, patch.object(Path, "home", return_value=Path(folder)/"user"):
            checkout = Path(folder)/"source"
            with patch("translatecraft.config.project_root", return_value=checkout):
                cfg = AppConfig.load()
                self.assertEqual(cfg.config_path, checkout/"config.json")
                self.assertEqual(cfg.glossary_path, checkout/"glossary.json")
            site = Path(folder)/"site-packages"
            site.mkdir()
            (site/"config.json").write_text('{"auto_copy_gear1":true}', encoding="utf-8")
            with patch("translatecraft.config.project_root", return_value=site):
                installed = AppConfig.load()
                self.assertFalse(installed.auto_copy_gear1)
                self.assertFalse(installed.config_path.exists())
                explicit = AppConfig.load(checkout/"other.json")
                self.assertEqual(explicit.config_path, checkout/"other.json")
                self.assertEqual(explicit.glossary_path, checkout/"glossary.json")
                terms = checkout/"terms.json"
                self.assertEqual(AppConfig.load(glossary_path=terms).glossary_path, terms)


class SettingsRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Keep subprocess errors outside expectedFailure so broken fixtures fail CI.
        cls.between = probe("between", 77)
        cls.overlap = probe("overlap", 0)

    def test_before_publish(self):
        self.assertEqual(probe("before", 76), ("old", "old"))

    def test_after_publish(self):
        self.assertEqual(probe("after", 78), ("after", "after"))

    @unittest.expectedFailure
    def test_interrupted_pair(self):
        """JSON is visible before the pending fallback save can finish."""
        self.assertIn(self.between, (("old", "old"), ("between", "between")))

    @unittest.expectedFailure
    def test_overlapping_pairs(self):
        """The first writer can replace the second writer's fallback."""
        self.assertIn(self.overlap, (("overlap", "overlap"), ("second", "second")))


class SharedConfigTests(unittest.TestCase):
    """Emulate the fixed-path reader independently of future storage changes."""

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "shared.json"
        self.home = self.root / "a"
        for mocked in (patch.object(Path, "home", side_effect=lambda: self.home),
                       patch("translatecraft.fallback._protect", side_effect=lambda data, **kw: data)):
            mocked.start()
            self.addCleanup(mocked.stop)

    def legacy(self):
        scope = sha256(str(self.path.resolve()).lower().encode()).hexdigest()[:16]
        file = self.home / ".translatecraft" / f"fallback-{scope}.bin"
        return Fallback(**json.loads(file.read_bytes()))

    def load(self):
        return AppConfig.load(self.path, db_path=False)

    def test_shared_config_keeps_clear_local_to_one_user(self):
        write_pair(self.path, "first")
        self.home = self.root / "b"
        self.assertEqual(self.load().fallback, Fallback())
        write_pair(self.path, "second")
        self.home = self.root / "a"
        cfg = self.load()
        self.assertEqual(cfg.gear1_model, "second")
        self.assertEqual(cfg.fallback, self.legacy())
        self.assertTrue(cfg.fallback.key == "fixture-first")
        cfg.update_settings(fallback=cfg.fallback.updated({"fallback_clear_key": True}))
        self.assertFalse(self.legacy().key)
        self.assertFalse(self.load().fallback.key)
        self.home = self.root / "b"
        self.assertTrue(self.legacy().key == "fixture-second")
        self.assertEqual(self.load().fallback, self.legacy())
        self.assertNotIn(b"fixture-", self.path.read_bytes())

    def test_switching_endpoint_clears_legacy_key(self):
        write_pair(self.path, "first")
        cfg = self.load()
        cfg.update_settings(fallback=cfg.fallback.updated({"fallback_url": "https://example.invalid"}))
        self.assertFalse(self.legacy().key)
        self.assertFalse(self.load().fallback.key)

    @unittest.expectedFailure
    def test_stale_model_change_must_not_restore_cleared_key(self):
        """A cached fallback still carries the old key into a model-only update."""
        write_pair(self.path, "first")
        stale = self.load()
        current = self.load()
        current.update_settings(fallback=current.fallback.updated({"fallback_clear_key": True}))
        stale.update_settings(fallback=stale.fallback.updated({"fallback_model": "other"}))
        self.assertFalse(self.legacy().key)
