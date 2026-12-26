"""Process exit and interleaving probes. See docs/settings-recovery.md."""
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
