import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from translatecraft import flow, speech
from translatecraft.config import AppConfig
from translatecraft.engine import TranslationEngine
from translatecraft.web_server import WorkbenchServer


class FlowTests(unittest.TestCase):
    def test_connected_speech_drills(self):
        for sentence, kind, phrase in [
            ("Black coffee tastes good.", "失爆", "Black coffee"),
            ("Did you see the moon?", "同化", "Did you"),
            ("Ten bikes.", "同化", "Ten bikes"),
            ("We left last night.", "省音", "last night"),
            ("The water tastes better.", "美式闪音", "water"),
        ]:
            with self.subTest(sentence=sentence):
                cues = flow.analyze(sentence)["cues"]
                self.assertIn((kind, phrase), [(c["kind"], c["phrase"]) for c in cues])

    def test_no_rules_across_pauses_or_before_stress(self):
        cues = flow.analyze("Black, coffee. Did, you? Last, night. Attack.").get("cues")
        self.assertFalse(any(c["kind"] in ("失爆", "同化", "省音", "美式闪音") for c in cues))

    def test_examples(self):
        data = flow.analyze("I can meet you at the station.")
        self.assertEqual(data["words"][1]["ipa"], "kən")
        self.assertEqual([x["phrase"] for x in data["cues"][:3]], ["can", "you at", "station"])
        self.assertEqual(data["cues"][1]["count"], 2)
        self.assertEqual(data["words"][6]["offset"], 22)
        self.assertEqual([w["beat"] for w in data["words"]],
                         ["light", "weak", "strong", "light", "weak", "weak", "focus"])

    def test_no_cross_pause_or_final_reduction(self):
        data = flow.analyze("Yes, I can.")
        self.assertFalse(any(c["kind"] == "弱读" for c in data["cues"]))
        self.assertFalse(any(c["phrase"] == "Yes, I" for c in data["cues"]))
        self.assertEqual(data["words"][-1]["ipa"], "kæn")

    def test_unknown_and_utf16(self):
        data = flow.analyze("🌲 Qzxvb won't go.")
        self.assertEqual(data["words"][0]["offset"], 3)
        self.assertEqual(data["words"][0]["ipa"], "")
        self.assertEqual(data["words"][1]["text"], "won't")

    def test_limits(self):
        for text in [" ", "中文", "a " * 46, 4, None, "X" * 601]:
            with self.assertRaises(ValueError):
                flow.analyze(text)
        with self.assertRaises(ValueError):
            flow.analyze("Hello world.", lang="fr-FR")
        with self.assertRaises(ValueError):
            flow.analyze("Hello world.", focus=2)
        with self.assertRaises(ValueError):
            flow.analyze("Hello world.", focus=-1)

    def test_catalog_covers_six_categories_and_separates_teaching_only(self):
        cat = flow.catalog()
        self.assertEqual(len(cat["categories"]), 6)
        self.assertGreaterEqual(cat["summary"]["detectableCatalogCount"], 30)
        self.assertGreaterEqual(cat["summary"]["teachingOnlyCount"], 2)
        self.assertEqual(
            cat["summary"]["catalogTotal"],
            cat["summary"]["detectableCatalogCount"] + cat["summary"]["teachingOnlyCount"],
        )
        for rule in cat["rules"]:
            for field in ("id", "category", "categoryKey", "locales", "positiveExample", "counterExample", "exception"):
                self.assertTrue(rule.get(field), f"Rule {rule.get('id')} missing {field}")

    def test_all_36_detectable_rules_trigger_with_metadata(self):
        cases = [
            ("I can meet you at the station.", "en-US", None, "reduction.weak_modal_aux"),
            ("I can meet you at the station.", "en-US", None, "reduction.weak_prep"),
            ("I can meet you at the station.", "en-US", None, "reduction.weak_article_conj"),
            ("Please tell him now.", "en-US", None, "reduction.weak_pronoun"),
            ("I'm going to leave early.", "en-US", None, "reduction.going_to_verb"),
            ("I want to try again.", "en-US", None, "reduction.want_to_verb"),
            ("Every different camera works.", "en-US", None, "reduction.medial_syncope"),
            ("Pick it up now.", "en-US", None, "linking.cv_catenation"),
            ("The apple is ready.", "en-US", None, "linking.glide_j"),
            ("I can meet you at the station.", "en-US", None, "linking.glide_w"),
            ("We need some more time.", "en-US", None, "linking.geminate"),
            ("It is far away.", "en-US", None, "linking.r_link"),
            ("Try to open it.", "en-US", None, "linking.to_before_vowel"),
            ("The water tastes better.", "en-US", None, "consonant.flap_internal"),
            ("I'll see you at eight.", "en-US", None, "consonant.flap_cross_word"),
            ("Black coffee tastes good.", "en-US", None, "consonant.unreleased_stop"),
            ("Good night everyone.", "en-US", None, "consonant.nasal_plosion"),
            ("At least try this bottle.", "en-US", None, "consonant.lateral_plosion"),
            ("The table looks small.", "en-US", None, "consonant.dark_l_coda"),
            ("Did you see the moon?", "en-US", None, "assimilation.yod_coalescence"),
            ("Ten bikes passed by.", "en-US", None, "assimilation.bilabial_n"),
            ("We can go in case.", "en-US", None, "assimilation.velar_n"),
            ("We have to finish now.", "en-US", None, "assimilation.regressive_voicing"),
            ("We left last night.", "en-US", None, "elision.cluster_td"),
            ("We have a lot of time.", "en-US", None, "elision.of_v"),
            ("I can meet you at the station.", "en-US", None, "rhythm.default_focus"),
            ("I didn't say he stole the money.", "en-US", 3, "rhythm.contrastive_focus"),
            ("When the server restarts, clients retry automatically.", "en-US", None, "rhythm.thought_group"),
            ("I can meet you at the station.", "en-US", None, "rhythm.stress_timed"),
            ("Pick it up and put it on the table.", "en-US", None, "rhythm.phrasal_particle"),
            ("We spent fourteen years here.", "en-US", None, "rhythm.stress_shift"),
            ("I can meet you at the station.", "en-US", None, "intonation.statement_fall"),
            ("Did you see the moon?", "en-US", None, "intonation.yes_no_rise"),
            ("Where is the station?", "en-US", None, "intonation.wh_question_fall"),
            ("When the server restarts, clients retry automatically.", "en-US", None, "intonation.list_or_continuation"),
            ("Would you prefer coffee or tea?", "en-US", None, "intonation.choice_or_tag"),
        ]
        covered = set()
        for text, lang, focus, rule_id in cases:
            with self.subTest(rule=rule_id, text=text):
                res = flow.analyze(text, lang=lang, focus=focus)
                ids = {c["ruleId"] for c in res["cues"]}
                self.assertIn(rule_id, ids)
                cue = next(c for c in res["cues"] if c["ruleId"] == rule_id)
                self.assertEqual(cue["evidence"], "rule-inference")
                self.assertTrue(cue["reason"])
                self.assertTrue(cue["counterExample"])
                covered.add(rule_id)
        expected_detectable = {r["id"] for r in flow.RULE_CATALOG if r["detectable"]}
        self.assertEqual(covered, expected_detectable)

    def test_going_to_context_distinction(self):
        verb_res = flow.analyze("I'm going to leave.")
        noun_res = flow.analyze("I'm going to school.")
        station_res = flow.analyze("I'm going to the station.")
        self.assertIn("reduction.going_to_verb", {c["ruleId"] for c in verb_res["cues"]})
        self.assertNotIn("reduction.going_to_verb", {c["ruleId"] for c in noun_res["cues"]})
        self.assertNotIn("reduction.going_to_verb", {c["ruleId"] for c in station_res["cues"]})

    def test_locale_flapping_and_interactive_focus(self):
        us = flow.analyze("The water tastes better at eight.", lang="en-US")
        gb = flow.analyze("The water tastes better at eight.", lang="en-GB")
        self.assertIn("consonant.flap_internal", {c["ruleId"] for c in us["cues"]})
        self.assertIn("consonant.flap_cross_word", {c["ruleId"] for c in us["cues"]})
        self.assertNotIn("consonant.flap_internal", {c["ruleId"] for c in gb["cues"]})
        self.assertNotIn("consonant.flap_cross_word", {c["ruleId"] for c in gb["cues"]})

        # Interactive focus on "I didn't say he stole the money."
        base = flow.analyze("I didn't say he stole the money.")
        self.assertEqual(base["focusIndex"], 6)
        self.assertFalse(base["focusChanged"])
        for idx, keyword in [(0, "不是我"), (3, "不是他"), (4, "不是偷")]:
            shifted = flow.analyze("I didn't say he stole the money.", focus=idx)
            self.assertEqual(shifted["focusIndex"], idx)
            self.assertTrue(shifted["focusChanged"])
            self.assertIn(keyword, shifted["focusExplanation"])
            self.assertEqual(shifted["words"][idx]["beat"], "focus")

        # Focusing a function word restores its strong form and suppresses weak reduction on it
        focused_can = flow.analyze("I can meet you at the station.", focus=1)
        self.assertEqual(focused_can["words"][1]["ipa"], "kæn")
        self.assertEqual(focused_can["words"][1]["beat"], "focus")
        self.assertFalse(any(c["kind"] == "弱读" and c["index"] == 1 for c in focused_can["cues"]))

    def test_edge_cases_quotes_smart_apostrophes_repeated_numbers_proper_nouns(self):
        text = '“Don’t,” Alice said, “call 42 times in New York—and test test!”'
        res = flow.analyze(text)
        self.assertEqual(res["words"][0]["text"], "Don’t")
        self.assertGreaterEqual(len(res["thoughtGroups"]), 2)
        # Ensure UTF-16 offsets align back to original text cleanly
        for w in res["words"]:
            raw_utf16 = text.encode("utf-16-le")
            byte_start = w["offset"] * 2
            byte_end = byte_start + len(w["text"].encode("utf-16-le"))
            self.assertEqual(raw_utf16[byte_start:byte_end].decode("utf-16-le"), w["text"])

    def test_http_endpoint_backward_compat_and_new_fields(self):
        with TemporaryDirectory() as tmp:
            cfg = AppConfig(glossary_path=Path(tmp) / "g.json")
            engine = TranslationEngine(cfg)
            server = WorkbenchServer(cfg, engine, port=0, icon_path=Path(tmp) / "t.ico")
            url = server.start()
            try:
                # Legacy payload {text} still works
                req = Request(url + "/api/flow", json.dumps({"text": "I can meet you."}).encode(),
                              {"Content-Type": "application/json"})
                with urlopen(req, timeout=4) as resp:
                    old = json.load(resp)
                self.assertEqual(old["lang"], "en-US")
                self.assertIn("thoughtGroups", old)

                # New payload {text, lang, focus}
                req2 = Request(url + "/api/flow",
                               json.dumps({"text": "I didn't say he stole the money.", "lang": "en-GB", "focus": 3}).encode(),
                               {"Content-Type": "application/json"})
                with urlopen(req2, timeout=4) as resp:
                    new = json.load(resp)
                self.assertEqual(new["lang"], "en-GB")
                self.assertEqual(new["focusIndex"], 3)

                # Invalid focus returns 400
                bad = Request(url + "/api/flow", json.dumps({"text": "Hello.", "focus": 9}).encode(),
                              {"Content-Type": "application/json"})
                with self.assertRaises(HTTPError) as err:
                    urlopen(bad, timeout=4)
                self.assertEqual(err.exception.code, 400)

                # Catalog endpoint
                with urlopen(url + "/api/flow/catalog", timeout=4) as resp:
                    cat = json.load(resp)
                self.assertEqual(len(cat["categories"]), 6)
            finally:
                server.stop()
                engine.close()

    @patch("translatecraft.speech.subprocess.run")
    def test_word_times_order(self, run):
        run.return_value = SimpleNamespace(returncode=0, stdout=b"RIFF"+bytes(64),
                                           stderr=b"4:380\r\n0:90\r\ninvalid\r\n")
        marks = []
        speech.synthesize("The cat", "en-US", "local", wav=True, marks=marks)
        self.assertEqual(marks, [(0, 90), (4, 380)])
