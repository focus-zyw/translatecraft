import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from translatecraft import ecdict, pronunciation
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine


class DictionaryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.engine = TranslationEngine(AppConfig(glossary_path=root / "glossary.json",
                                                  db_path=root / "history.db"))
        self.addCleanup(self.engine.close)

    def test_bundled_dictionary_and_history(self):
        with patch.object(self.engine, "_run_with_recovery", side_effect=AssertionError):
            deltas = []
            result = self.engine.translate("Take   OFF", on_delta=deltas.append)
            self.assertEqual(result.model, "ECDICT")
            self.assertIn("起飞", result.translation)
            self.assertEqual(deltas, [result.translation])
            self.assertEqual(self.engine.history()[0]["model"], "ECDICT")
            self.assertIn("苹果", self.engine.translate("Apple").translation)
            self.assertIn("苹果", pronunciation.lookup("apple")["meaning"])
            self.assertFalse(ecdict.lookup("take\noff"))

    def test_glossary_overrides_dictionary(self):
        self.engine.glossary.path.write_text(
            '{"terms":{"果品":"apple"},"do_not_translate":["Python"]}', encoding="utf-8")
        self.assertEqual(self.engine.translate("Apple").translation, "果品")
        self.assertEqual(self.engine.translate("Python").translation, "Python")

    def test_miss_bypass_and_direction(self):
        with patch.object(self.engine, "_run_with_recovery", return_value=("模型输出", {})) as run:
            for text in ("qzzxttword", "Please take off your shoes."):
                self.assertEqual(self.engine.translate(text).translation, "模型输出")
            self.engine.translate("apple", bypass_cache=True)
            self.engine.translate("apple", direction_override="zh2en")
            self.assertEqual(run.call_count, 4)
            self.assertEqual(self.engine.translate("apple").model, "ECDICT")

    def test_mixed_batch_only_sends_misses(self):
        items = [{"id": str(i), "text": t} for i, t in enumerate(
            ["ice cream", "qzzxttword", "ice cream"])]
        with patch.object(self.engine, "_run_pool_turn_with_recovery",
                          return_value=("模型输出", {})) as run:
            results = self.engine.translate_batch(items)
            run.assert_called_once()
            self.assertNotIn("ice cream", str(run.call_args))
            self.assertIn("qzzxttword", str(run.call_args))
            self.assertEqual([r["id"] for r in results], ["0", "1", "2"])
            self.assertIn("冰淇淋", results[0]["translation"])
            self.assertEqual(results[1]["translation"], "模型输出")
            self.assertEqual(results[2]["translation"], results[0]["translation"])
            self.assertEqual(self.engine.history(), [])
