"""Automated offline tests for the structured contrast bank and validator."""
from copy import deepcopy
import unittest

from tools.validate_contrast_bank import ALIASES_PATH, BANK_PATH, load_json, validate_bank


class ContrastBankTests(unittest.TestCase):
    def setUp(self):
        self.aliases = load_json(ALIASES_PATH)
        self.bank = load_json(BANK_PATH)

    def test_production_bank_passes_full_cmu_validation(self):
        errors, stats = validate_bank(self.aliases, self.bank, check_cmu=True)
        self.assertEqual(errors, [])
        self.assertGreaterEqual(stats["groups"], 30)
        self.assertLessEqual(stats["groups"], 40)
        self.assertGreaterEqual(stats["verified_pairs"], 400)
        self.assertLessEqual(stats["verified_pairs"], 600)
        self.assertEqual(stats["draft_pairs"], 0)
        self.assertEqual(len(self.aliases["phonemes"]), 47)
        by_id = {g["id"]: g for g in self.bank["groups"]}
        for gid in ("cons-theta-f", "cons-eth-d", "cons-v-f", "cons-n-l"):
            self.assertIn(gid, by_id)
            self.assertGreaterEqual(len(by_id[gid]["pairs"]), 4)
            self.assertGreaterEqual(sum(len(p.get("frames") or []) for p in by_id[gid]["pairs"]), 4)
        for special_id in ("special-final-consonant", "special-clusters", "special-dark-l",
                           "special-epenthesis", "special-ed-ending", "special-s-ending", "special-word-stress"):
            self.assertIn(special_id, by_id)
            self.assertEqual(by_id[special_id]["category"], "special")
            self.assertGreaterEqual(len(by_id[special_id]["pairs"]), 10)

    def test_all_32_legacy_keys_preserved(self):
        legacy = {
            p["legacyKey"]
            for g in self.bank["groups"]
            for p in g["pairs"]
            if p.get("legacyKey")
        }
        self.assertEqual(len(legacy), 32)
        for expected in ("ship|sheep", "bed|bad", "full|fool", "sink|think", "light|right", "vine|wine", "sin|sing", "ship|chip"):
            self.assertIn(expected, legacy)

    def test_validator_catches_phonetic_and_structural_errors(self):
        bad_dup = deepcopy(self.bank)
        bad_dup["groups"][1]["id"] = bad_dup["groups"][0]["id"]
        errors, _ = validate_bank(self.aliases, bad_dup, check_cmu=False)
        self.assertTrue(any("Duplicate group id" in e for e in errors))

        bad_ref = deepcopy(self.bank)
        bad_ref["groups"][0]["contrast"][0] = "unknown_phoneme"
        errors, _ = validate_bank(self.aliases, bad_ref, check_cmu=False)
        self.assertTrue(any("unknown phoneme id" in e for e in errors))

        bad_minimal = deepcopy(self.bank)
        bad_minimal["groups"][0]["pairs"][0]["words"][1]["phones"] = ["k", "iː", "t"]
        errors, _ = validate_bank(self.aliases, bad_minimal, check_cmu=False)
        self.assertTrue(any("exactly 1 phoneme" in e for e in errors))

        bad_cmu = deepcopy(self.bank)
        bad_cmu["groups"][0]["pairs"][0]["words"][0]["cmu"] = "S IH1 P"
        errors, _ = validate_bank(self.aliases, bad_cmu, check_cmu=True)
        self.assertTrue(any("not in CMUdict" in e for e in errors))

        bad_reverse = deepcopy(self.bank)
        clone = deepcopy(bad_reverse["groups"][0]["pairs"][0])
        clone["id"] = "pair-reverse-dup"
        clone.pop("legacyKey", None)
        clone["words"] = [clone["words"][1], clone["words"][0]]
        bad_reverse["groups"][0]["pairs"].append(clone)
        errors, _ = validate_bank(self.aliases, bad_reverse, check_cmu=False)
        self.assertTrue(any("reverse-duplicate" in e for e in errors))

        bad_frame = deepcopy(self.bank)
        bad_frame["groups"][0]["pairs"][0]["frames"] = [
            {"id": "f1", "sentence": "Missing blank slot.", "meaningZh": ["a", "b"]}
        ]
        errors, _ = validate_bank(self.aliases, bad_frame, check_cmu=False)
        self.assertTrue(any("___" in e for e in errors))
